"""Edgex 订单簿 REST 定时轮询监控

用法:
    python monitor.py                  # 使用默认配置
    python monitor.py --interval 10    # 10 秒轮询
    python monitor.py --contracts 10000001,10000002  # 指定合约
"""

import argparse
import json
import os
import time
from datetime import datetime, timezone

from api_client import EdgexClient
from config import (
    DATA_DIR,
    DEPTH_LEVEL,
    POLL_INTERVAL,
    PRICE_IMPACT_LEVELS,
    WATCH_CONTRACTS,
)


def parse_depth(depth_data):
    """解析订单簿深度数据，返回汇总统计"""
    asks = depth_data.get("asks", [])
    bids = depth_data.get("bids", [])

    # asks/bids 格式: [{"price": "xxx", "size": "yyy"}, ...]
    total_ask_size = sum(float(a["size"]) for a in asks) if asks else 0
    total_bid_size = sum(float(b["size"]) for b in bids) if bids else 0

    best_ask = float(asks[0]["price"]) if asks else 0
    best_bid = float(bids[0]["price"]) if bids else 0
    spread = best_ask - best_bid if (best_ask and best_bid) else 0
    spread_pct = (spread / best_ask * 100) if best_ask else 0

    # 买卖不平衡度
    total = total_bid_size + total_ask_size
    imbalance = (total_bid_size - total_ask_size) / total if total else 0

    return {
        "best_ask": best_ask,
        "best_bid": best_bid,
        "spread": spread,
        "spread_pct": spread_pct,
        "total_ask_size": total_ask_size,
        "total_bid_size": total_bid_size,
        "imbalance": imbalance,
        "ask_levels": len(asks),
        "bid_levels": len(bids),
        "top5_asks": asks[:5],
        "top5_bids": bids[:5],
    }


def calc_price_impact(depth_data, side, usd_amounts):
    """估算吃掉一定 USD 金额所需的价格滑点"""
    if side == "buy":
        levels = depth_data.get("asks", [])
    else:
        levels = depth_data.get("bids", [])

    if not levels:
        return {}

    results = {}
    for target_usd in usd_amounts:
        consumed_usd = 0
        last_price = float(levels[0]["price"])
        for level in levels:
            price = float(level["price"])
            size = float(level["size"])
            level_usd = price * size
            consumed_usd += level_usd
            last_price = price
            if consumed_usd >= target_usd:
                break
        start_price = float(levels[0]["price"])
        slippage = abs(last_price - start_price) / start_price * 100 if start_price else 0
        results[target_usd] = {
            "end_price": last_price,
            "slippage_pct": round(slippage, 4),
            "filled": consumed_usd >= target_usd,
        }
    return results


def save_snapshot(subdir, contract_id, data, ts):
    """保存数据快照到 JSON 文件"""
    dir_path = os.path.join(DATA_DIR, subdir)
    os.makedirs(dir_path, exist_ok=True)
    filename = f"{contract_id}_{ts}.json"
    filepath = os.path.join(dir_path, filename)
    with open(filepath, "w") as f:
        json.dump(data, f, ensure_ascii=False)


def print_separator():
    print("=" * 80)


def run_monitor(client, contracts, interval, depth_level):
    """主监控循环"""
    print(f"[启动] Edgex 订单簿监控")
    print(f"  轮询间隔: {interval}s | 深度档位: {depth_level}")
    print(f"  监控合约: {contracts}")
    print()

    # 启动时检查 EDGE 合约
    print("[检查] 搜索 EDGE 相关合约...")
    edge_results = client.find_contract_by_name("EDGE")
    if edge_results:
        for c in edge_results:
            cid = c.get("contractId")
            cname = c.get("contractName")
            print(f"  >> 发现 EDGE 合约: {cname} (ID: {cid})")
            if cid not in contracts:
                contracts[cid] = cname
                print(f"  >> 已自动添加到监控列表")
    else:
        print("  未发现 EDGE 合约，TGE 后请重新检查")
    print()

    prev_tickers = {}

    while True:
        try:
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print_separator()
            print(f"[{now_str}] 采集中...")

            # ── 获取全部 Ticker ──
            all_tickers = client.get_ticker()
            if all_tickers:
                save_snapshot("ticker", "all", all_tickers, ts)

            # ── 逐合约采集 ──
            for cid, cname in contracts.items():
                print(f"\n  ── {cname} ({cid}) ──")

                # 订单簿深度
                try:
                    depth = client.get_depth(cid, level=depth_level)
                    if depth:
                        save_snapshot("depth", cid, depth, ts)
                        stats = parse_depth(depth)

                        direction = "偏多 🟢" if stats["imbalance"] > 0.05 else (
                            "偏空 🔴" if stats["imbalance"] < -0.05 else "均衡 ⚪")

                        print(f"    最优买: {stats['best_bid']}  |  最优卖: {stats['best_ask']}")
                        print(f"    价差: {stats['spread']:.4f} ({stats['spread_pct']:.4f}%)")
                        print(f"    买单总量: {stats['total_bid_size']:.2f}  |  卖单总量: {stats['total_ask_size']:.2f}")
                        print(f"    不平衡度: {stats['imbalance']:.4f} ({direction})")
                        print(f"    档位: 买{stats['bid_levels']} / 卖{stats['ask_levels']}")

                        # 价格冲击
                        buy_impact = calc_price_impact(depth, "buy", PRICE_IMPACT_LEVELS)
                        sell_impact = calc_price_impact(depth, "sell", PRICE_IMPACT_LEVELS)
                        print(f"    价格冲击 (买入):")
                        for usd, info in buy_impact.items():
                            filled_mark = "✓" if info["filled"] else "✗(深度不足)"
                            print(f"      ${usd:>8,}: 滑点 {info['slippage_pct']:.4f}% {filled_mark}")
                except Exception as e:
                    print(f"    [深度获取失败] {e}")

                # Ticker 信息
                if all_tickers:
                    ticker_list = all_tickers if isinstance(all_tickers, list) else [all_tickers]
                    ticker = next((t for t in ticker_list if str(t.get("contractId")) == str(cid)), None)
                    if ticker:
                        oi = ticker.get("openInterest", "N/A")
                        vol_24h = ticker.get("value", "N/A")
                        funding = ticker.get("fundingRate", "N/A")
                        last_price = ticker.get("lastPrice", "N/A")
                        price_change = ticker.get("priceChangePercent", "N/A")

                        # OI 变化
                        prev = prev_tickers.get(cid, {})
                        prev_oi = prev.get("openInterest")
                        oi_change_str = ""
                        if prev_oi and oi and oi != "N/A":
                            try:
                                oi_diff = float(oi) - float(prev_oi)
                                oi_pct = oi_diff / float(prev_oi) * 100
                                oi_change_str = f" (Δ{oi_pct:+.2f}%)"
                            except (ValueError, ZeroDivisionError):
                                pass

                        print(f"    最新价: {last_price}  |  24h涨跌: {price_change}")
                        print(f"    24h成交量: {vol_24h}  |  持仓量: {oi}{oi_change_str}")
                        print(f"    资金费率: {funding}")
                        prev_tickers[cid] = ticker

                # 资金费率
                try:
                    fr = client.get_latest_funding_rate(cid)
                    if fr:
                        save_snapshot("funding", cid, fr, ts)
                except Exception:
                    pass

            # ── 定期重新检查 EDGE 合约 ──
            edge_results = client.find_contract_by_name("EDGE")
            if edge_results:
                for c in edge_results:
                    cid = c.get("contractId")
                    if cid and cid not in contracts:
                        cname = c.get("contractName")
                        contracts[cid] = cname
                        print(f"\n  >> [新发现] EDGE 合约上线: {cname} (ID: {cid})")

            print(f"\n[下次采集] {interval}s 后...")
            time.sleep(interval)

        except KeyboardInterrupt:
            print("\n[停止] 监控已终止")
            break
        except Exception as e:
            print(f"\n[错误] {e}")
            time.sleep(5)


def main():
    parser = argparse.ArgumentParser(description="Edgex 订单簿 REST 监控")
    parser.add_argument("--interval", type=int, default=POLL_INTERVAL, help="轮询间隔(秒)")
    parser.add_argument("--contracts", type=str, default=None, help="合约ID列表(逗号分隔)")
    parser.add_argument("--depth", type=int, default=DEPTH_LEVEL, choices=[15, 200], help="深度档位")
    args = parser.parse_args()

    contracts = dict(WATCH_CONTRACTS)
    if args.contracts:
        ids = [x.strip() for x in args.contracts.split(",")]
        contracts = {cid: cid for cid in ids}

    client = EdgexClient()
    run_monitor(client, contracts, args.interval, args.depth)


if __name__ == "__main__":
    main()
