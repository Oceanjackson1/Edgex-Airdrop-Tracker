"""EDGE 代币链上追踪分析

功能:
  1. Top holder 分析 & 持仓分布
  2. CEX 流入/流出量追踪 (抛压核心指标)
  3. 空投 claim 合约识别
  4. 大额 transfer 监控

用法:
    python onchain_tracker.py                # 完整分析
    python onchain_tracker.py --holders      # 只看 holders
    python onchain_tracker.py --cex-flow     # 只看 CEX 流入流出
    python onchain_tracker.py --transfers 50 # 最近 N 笔大额转账
"""

import argparse
import itertools
import json
import os
import time
from collections import defaultdict
from datetime import datetime, timezone

import requests

from config import (
    CEX_ADDRESSES,
    DATA_DIR,
    EDGE_DECIMALS,
    EDGE_TOKEN_ADDRESS,
    EDGE_TOTAL_SUPPLY,
    ETHERSCAN_API_KEYS,
    ETHERSCAN_BASE_URL,
)

# key 轮换器
_key_cycle = itertools.cycle(ETHERSCAN_API_KEYS)


def etherscan_get(params, retries=3):
    """调用 Etherscan V2 API，自动轮换 key"""
    params["chainid"] = "1"
    for attempt in range(retries):
        params["apikey"] = next(_key_cycle)
        try:
            resp = requests.get(ETHERSCAN_BASE_URL, params=params, timeout=15)
            data = resp.json()
            if data.get("status") == "1":
                return data.get("result", [])
            msg = data.get("message", "")
            if "rate limit" in msg.lower():
                time.sleep(0.5)
                continue
            if data.get("result") and isinstance(data["result"], str):
                print(f"  [Etherscan] {data['result']}")
            return data.get("result", [])
        except Exception as e:
            print(f"  [Etherscan error] {e}")
            time.sleep(1)
    return []


def to_edge(raw_value):
    """将 raw token value 转为 EDGE 数量"""
    return int(raw_value) / (10 ** EDGE_DECIMALS)


# ══════════════════════════════════════════════════════════
# 1. Top Holders 分析
# ══════════════════════════════════════════════════════════

def get_top_holders(limit=100):
    """获取 EDGE 代币 top holders"""
    print(f"\n{'='*70}")
    print(f"  EDGE Top Holders 分析")
    print(f"{'='*70}")

    result = etherscan_get({
        "module": "token",
        "action": "tokenholderlist",
        "contractaddress": EDGE_TOKEN_ADDRESS,
        "page": "1",
        "offset": str(limit),
    })

    if not result or not isinstance(result, list):
        print("  无法获取 holder 数据，尝试通过 transfer 重建...")
        return rebuild_holders_from_transfers()

    holders = []
    for h in result:
        addr = h.get("TokenHolderAddress", "").lower()
        qty = to_edge(h.get("TokenHolderQuantity", "0"))
        holders.append({"address": addr, "balance": qty})

    holders.sort(key=lambda x: -x["balance"])
    return analyze_holders(holders)


def rebuild_holders_from_transfers():
    """如果 holderlist 不可用，通过 transfer 事件重建 balance"""
    print("  通过 transfer 记录重建持仓分布...")
    balances = defaultdict(float)
    page = 1

    while page <= 50:  # 最多拉 50 页 (5000 笔)
        txs = etherscan_get({
            "module": "account",
            "action": "tokentx",
            "contractaddress": EDGE_TOKEN_ADDRESS,
            "page": str(page),
            "offset": "100",
            "sort": "asc",
        })
        if not txs or not isinstance(txs, list):
            break

        for tx in txs:
            from_addr = tx.get("from", "").lower()
            to_addr = tx.get("to", "").lower()
            value = to_edge(tx.get("value", "0"))
            balances[from_addr] -= value
            balances[to_addr] += value

        if len(txs) < 100:
            break
        page += 1
        time.sleep(0.25)

    # 排序，过滤掉余额为 0 的
    holders = [
        {"address": addr, "balance": bal}
        for addr, bal in balances.items()
        if bal > 100  # 过滤小余额和 0x0
    ]
    holders.sort(key=lambda x: -x["balance"])
    print(f"  重建完成: {len(holders)} 个地址有余额")
    return analyze_holders(holders[:100])


def analyze_holders(holders):
    """分析 holder 数据"""
    if not holders:
        print("  无 holder 数据")
        return {}

    total_held = sum(h["balance"] for h in holders)

    print(f"\n  总计 {len(holders)} 个地址, 持有 {total_held:,.0f} EDGE")
    print(f"  占总供应量: {total_held / EDGE_TOTAL_SUPPLY * 100:.2f}%\n")

    # 分类统计
    cex_total = 0
    contract_total = 0
    whale_total = 0
    other_total = 0

    print(f"  {'#':<4} {'地址':<18} {'余额':>15} {'占比':>8} {'标签'}")
    print(f"  {'-'*70}")

    for i, h in enumerate(holders[:30]):
        addr = h["address"]
        bal = h["balance"]
        pct = bal / EDGE_TOTAL_SUPPLY * 100

        # 标签
        label = CEX_ADDRESSES.get(addr, "")
        if not label and addr.startswith("0x000000"):
            label = "Null/Burn"
        if not label and bal > 10_000_000:
            label = "Whale/合约"

        if addr in CEX_ADDRESSES:
            cex_total += bal
        elif bal > 10_000_000:
            whale_total += bal
        else:
            other_total += bal

        addr_short = f"{addr[:8]}...{addr[-4:]}"
        print(f"  {i+1:<4} {addr_short:<18} {bal:>15,.0f} {pct:>7.2f}% {label}")

    print(f"\n  ── 持仓分类汇总 ──")
    print(f"  CEX 地址持有:    {cex_total:>15,.0f} EDGE ({cex_total/EDGE_TOTAL_SUPPLY*100:.2f}%)")
    print(f"  大户/合约持有:   {whale_total:>15,.0f} EDGE ({whale_total/EDGE_TOTAL_SUPPLY*100:.2f}%)")
    print(f"  其他地址持有:    {other_total:>15,.0f} EDGE ({other_total/EDGE_TOTAL_SUPPLY*100:.2f}%)")

    top10 = sum(h["balance"] for h in holders[:10])
    top50 = sum(h["balance"] for h in holders[:50])
    print(f"\n  Top 10 集中度:   {top10/EDGE_TOTAL_SUPPLY*100:.2f}%")
    print(f"  Top 50 集中度:   {top50/EDGE_TOTAL_SUPPLY*100:.2f}%")

    return {
        "holders": holders,
        "cex_total": cex_total,
        "whale_total": whale_total,
        "top10_pct": top10 / EDGE_TOTAL_SUPPLY * 100,
        "top50_pct": top50 / EDGE_TOTAL_SUPPLY * 100,
    }


# ══════════════════════════════════════════════════════════
# 2. CEX 流入/流出追踪
# ══════════════════════════════════════════════════════════

def track_cex_flow(pages=20):
    """追踪 EDGE 流入/流出 CEX 的量"""
    print(f"\n{'='*70}")
    print(f"  EDGE → CEX 流入/流出分析 (抛压核心指标)")
    print(f"{'='*70}")

    cex_set = set(CEX_ADDRESSES.keys())
    inflow = defaultdict(float)   # CEX <- 用户 (卖出信号)
    outflow = defaultdict(float)  # CEX -> 用户 (买入信号)
    inflow_count = defaultdict(int)
    outflow_count = defaultdict(int)
    all_transfers = []

    for page in range(1, pages + 1):
        txs = etherscan_get({
            "module": "account",
            "action": "tokentx",
            "contractaddress": EDGE_TOKEN_ADDRESS,
            "page": str(page),
            "offset": "100",
            "sort": "desc",
        })
        if not txs or not isinstance(txs, list):
            break

        for tx in txs:
            from_addr = tx.get("from", "").lower()
            to_addr = tx.get("to", "").lower()
            value = to_edge(tx.get("value", "0"))
            ts = int(tx.get("timeStamp", "0"))

            if to_addr in cex_set:
                cex_name = CEX_ADDRESSES[to_addr]
                inflow[cex_name] += value
                inflow_count[cex_name] += 1
                all_transfers.append({
                    "direction": "IN",
                    "cex": cex_name,
                    "from": from_addr,
                    "value": value,
                    "ts": ts,
                })

            if from_addr in cex_set:
                cex_name = CEX_ADDRESSES[from_addr]
                outflow[cex_name] += value
                outflow_count[cex_name] += 1
                all_transfers.append({
                    "direction": "OUT",
                    "cex": cex_name,
                    "to": to_addr,
                    "value": value,
                    "ts": ts,
                })

        if len(txs) < 100:
            break
        time.sleep(0.25)

    total_inflow = sum(inflow.values())
    total_outflow = sum(outflow.values())
    net_flow = total_inflow - total_outflow

    print(f"\n  ── CEX 流入 (用户 → CEX = 潜在卖出) ──")
    for cex, amount in sorted(inflow.items(), key=lambda x: -x[1]):
        print(f"    {cex:<15} {amount:>12,.0f} EDGE  ({inflow_count[cex]} 笔)")

    print(f"\n  ── CEX 流出 (CEX → 用户 = 潜在买入) ──")
    for cex, amount in sorted(outflow.items(), key=lambda x: -x[1]):
        print(f"    {cex:<15} {amount:>12,.0f} EDGE  ({outflow_count[cex]} 笔)")

    print(f"\n  ── 汇总 ──")
    print(f"  总流入 CEX:  {total_inflow:>12,.0f} EDGE")
    print(f"  总流出 CEX:  {total_outflow:>12,.0f} EDGE")
    direction = "净流入(抛压)" if net_flow > 0 else "净流出(买压)"
    print(f"  净流向:      {abs(net_flow):>12,.0f} EDGE  ← {direction}")

    # 保存数据
    save_dir = os.path.join(DATA_DIR, "onchain")
    os.makedirs(save_dir, exist_ok=True)
    ts_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filepath = os.path.join(save_dir, f"cex_flow_{ts_str}.json")
    with open(filepath, "w") as f:
        json.dump({
            "timestamp": ts_str,
            "inflow": dict(inflow),
            "outflow": dict(outflow),
            "net_flow": net_flow,
            "total_inflow": total_inflow,
            "total_outflow": total_outflow,
            "transfers": all_transfers[-100:],  # 保留最近 100 笔
        }, f, indent=2, ensure_ascii=False)
    print(f"\n  已保存: {filepath}")

    return {
        "total_inflow": total_inflow,
        "total_outflow": total_outflow,
        "net_flow": net_flow,
        "inflow_by_cex": dict(inflow),
        "outflow_by_cex": dict(outflow),
    }


# ══════════════════════════════════════════════════════════
# 3. 识别空投分发合约
# ══════════════════════════════════════════════════════════

def find_distributor():
    """通过最早的 transfer 找到分发合约"""
    print(f"\n{'='*70}")
    print(f"  识别 EDGE 空投分发合约")
    print(f"{'='*70}")

    txs = etherscan_get({
        "module": "account",
        "action": "tokentx",
        "contractaddress": EDGE_TOKEN_ADDRESS,
        "page": "1",
        "offset": "50",
        "sort": "asc",
    })

    if not txs or not isinstance(txs, list):
        print("  无法获取早期 transfer 数据")
        return None

    # 统计最早的发送方
    senders = defaultdict(lambda: {"count": 0, "total": 0, "first_ts": float("inf")})
    for tx in txs:
        from_addr = tx.get("from", "").lower()
        value = to_edge(tx.get("value", "0"))
        ts = int(tx.get("timeStamp", "0"))
        senders[from_addr]["count"] += 1
        senders[from_addr]["total"] += value
        senders[from_addr]["first_ts"] = min(senders[from_addr]["first_ts"], ts)

    print(f"\n  最早的 {len(txs)} 笔 transfer 中的发送方:")
    print(f"  {'地址':<18} {'笔数':>6} {'总量':>15} {'首次时间'}")
    print(f"  {'-'*65}")

    distributor = None
    max_total = 0
    for addr, info in sorted(senders.items(), key=lambda x: -x[1]["total"]):
        addr_short = f"{addr[:8]}...{addr[-4:]}"
        ts_str = datetime.fromtimestamp(info["first_ts"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        print(f"  {addr_short:<18} {info['count']:>6} {info['total']:>15,.0f} {ts_str}")
        if info["total"] > max_total:
            max_total = info["total"]
            distributor = addr

    if distributor:
        print(f"\n  >> 推测分发合约: {distributor}")
        print(f"  >> 累计分发: {max_total:,.0f} EDGE")

    return distributor


# ══════════════════════════════════════════════════════════
# 4. 最近大额转账
# ══════════════════════════════════════════════════════════

def recent_large_transfers(min_amount=10000, pages=10):
    """获取最近的大额 EDGE 转账"""
    print(f"\n{'='*70}")
    print(f"  最近大额 EDGE 转账 (>= {min_amount:,.0f} EDGE)")
    print(f"{'='*70}")

    cex_set = set(CEX_ADDRESSES.keys())
    large_txs = []

    for page in range(1, pages + 1):
        txs = etherscan_get({
            "module": "account",
            "action": "tokentx",
            "contractaddress": EDGE_TOKEN_ADDRESS,
            "page": str(page),
            "offset": "100",
            "sort": "desc",
        })
        if not txs or not isinstance(txs, list):
            break
        for tx in txs:
            value = to_edge(tx.get("value", "0"))
            if value >= min_amount:
                large_txs.append(tx)
        if len(txs) < 100:
            break
        time.sleep(0.25)

    print(f"\n  找到 {len(large_txs)} 笔大额转账:\n")
    print(f"  {'时间':<20} {'数量':>12} {'从':>14} {'→':>14} {'标签'}")
    print(f"  {'-'*75}")

    for tx in large_txs[:50]:
        from_addr = tx.get("from", "").lower()
        to_addr = tx.get("to", "").lower()
        value = to_edge(tx.get("value", "0"))
        ts = int(tx.get("timeStamp", "0"))
        ts_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%m-%d %H:%M:%S")

        from_label = CEX_ADDRESSES.get(from_addr, f"{from_addr[:6]}..{from_addr[-4:]}")
        to_label = CEX_ADDRESSES.get(to_addr, f"{to_addr[:6]}..{to_addr[-4:]}")

        tag = ""
        if to_addr in cex_set:
            tag = "-> CEX (卖出)"
        elif from_addr in cex_set:
            tag = "<- CEX (买入)"

        print(f"  {ts_str:<20} {value:>12,.0f} {from_label:>14} {to_label:>14} {tag}")

    return large_txs


# ══════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="EDGE 链上追踪分析")
    parser.add_argument("--holders", action="store_true", help="只分析 holders")
    parser.add_argument("--cex-flow", action="store_true", help="只看 CEX 流入流出")
    parser.add_argument("--distributor", action="store_true", help="识别分发合约")
    parser.add_argument("--transfers", type=int, default=0, help="查看最近 N 笔大额转账")
    args = parser.parse_args()

    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    run_all = not (args.holders or args.cex_flow or args.distributor or args.transfers)

    print(f"[EDGE 链上分析] 代币: {EDGE_TOKEN_ADDRESS}")
    print(f"  总供应: {EDGE_TOTAL_SUPPLY:,} | 监控 CEX: {len(CEX_ADDRESSES)} 个地址\n")

    if run_all or args.distributor:
        find_distributor()

    if run_all or args.holders:
        get_top_holders()

    if run_all or args.cex_flow:
        track_cex_flow()

    if run_all or args.transfers:
        n = args.transfers if args.transfers > 0 else 10000
        recent_large_transfers(min_amount=n if args.transfers else 10000)


if __name__ == "__main__":
    main()
