"""Edgex EDGE TGE 综合健康度报告

汇总链上数据 + 手续费收入，生成一份量化评估报告。

用法:
    python health_report.py
"""

import os
import sys
from datetime import datetime, timezone

import requests

from config import (
    DEFILLAMA_BASE_URL,
    EDGE_TOKEN_ADDRESS,
    EDGE_TOTAL_SUPPLY,
)


def get_coingecko_data():
    """从 CoinGecko 获取当前 EDGE 市场数据"""
    try:
        r = requests.get("https://api.coingecko.com/api/v3/coins/edgex", timeout=15)
        if r.status_code == 200:
            d = r.json()
            md = d.get("market_data", {})
            return {
                "price": md.get("current_price", {}).get("usd", 0),
                "market_cap": md.get("market_cap", {}).get("usd", 0),
                "circulating_supply": md.get("circulating_supply", 0),
                "total_volume_24h": md.get("total_volume", {}).get("usd", 0),
                "ath": md.get("ath", {}).get("usd", 0),
                "ath_date": md.get("ath_date", {}).get("usd", ""),
                "fdv": md.get("fully_diluted_valuation", {}).get("usd", 0),
            }
    except Exception as e:
        print(f"  [CoinGecko error] {e}")
    return {}


def get_defillama_fees():
    """从 DefiLlama 获取手续费摘要"""
    try:
        r = requests.get(f"{DEFILLAMA_BASE_URL}/summary/fees/edgex", timeout=15)
        if r.status_code == 200:
            d = r.json()
            total_chart = d.get("totalDataChart", [])
            daily_fees = [item[1] for item in total_chart[-30:]] if total_chart else []
            return {
                "total_24h": d.get("total24h", 0),
                "total_all_time": d.get("totalAllTime", 0),
                "avg_30d": sum(daily_fees) / len(daily_fees) if daily_fees else 0,
                "avg_7d": sum(daily_fees[-7:]) / len(daily_fees[-7:]) if len(daily_fees) >= 7 else 0,
                "peak_daily": max(item[1] for item in total_chart) if total_chart else 0,
            }
    except Exception as e:
        print(f"  [DefiLlama error] {e}")
    return {}


def get_defillama_tvl():
    """从 DefiLlama 获取 TVL"""
    try:
        r = requests.get(f"{DEFILLAMA_BASE_URL}/protocol/edgex", timeout=15)
        if r.status_code == 200:
            d = r.json()
            tvl_data = d.get("tvl", [])
            current = tvl_data[-1].get("totalLiquidityUSD", 0) if tvl_data else 0
            peak = max(item.get("totalLiquidityUSD", 0) for item in tvl_data) if tvl_data else 0
            return {"current": current, "peak": peak}
    except Exception as e:
        print(f"  [DefiLlama TVL error] {e}")
    return {}


def rating(value, thresholds, labels=None):
    """根据阈值给出评级"""
    if labels is None:
        labels = ["健康", "中等", "高风险"]
    for i, t in enumerate(thresholds):
        if value <= t:
            return labels[i]
    return labels[-1]


def generate_report():
    """生成综合健康度报告"""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    print(f"\n{'='*70}")
    print(f"  EDGE (edgex) TGE 健康度评估报告")
    print(f"  生成时间: {now}")
    print(f"{'='*70}")

    # ── 拉取数据 ──
    print("\n  拉取数据中...")
    cg = get_coingecko_data()
    fees = get_defillama_fees()
    tvl = get_defillama_tvl()

    price = cg.get("price", 0)
    mcap = cg.get("market_cap", 0)
    circ = cg.get("circulating_supply", 0)
    vol_24h = cg.get("total_volume_24h", 0)
    fdv = cg.get("fdv", 0) or (price * EDGE_TOTAL_SUPPLY)

    fee_30d_avg = fees.get("avg_30d", 0)
    fee_7d_avg = fees.get("avg_7d", 0)
    fee_annualized = fee_30d_avg * 365
    fee_total = fees.get("total_all_time", 0)
    fee_peak = fees.get("peak_daily", 0)

    tvl_current = tvl.get("current", 0)
    tvl_peak = tvl.get("peak", 0)

    # 计算指标
    claim_pct = circ / (EDGE_TOTAL_SUPPLY * 0.30) * 100 if circ else 0  # 占空投总量的比例
    pf_ratio = mcap / fee_annualized if fee_annualized > 0 else float("inf")
    pf_fdv = fdv / fee_annualized if fee_annualized > 0 else float("inf")
    tvl_efficiency = fee_30d_avg / tvl_current * 100 if tvl_current > 0 else 0
    vol_mcap_ratio = vol_24h / mcap * 100 if mcap > 0 else 0
    tvl_retention = tvl_current / tvl_peak * 100 if tvl_peak > 0 else 0
    fee_vs_peak = fee_7d_avg / fee_peak * 100 if fee_peak > 0 else 0

    # ── 报告输出 ──
    print(f"\n  ╔{'═'*66}╗")
    print(f"  ║  A. 市场数据                                                     ║")
    print(f"  ╠{'═'*66}╣")
    print(f"  ║  价格:          ${price:<10.4f}                                    ║")
    print(f"  ║  市值:          ${mcap:>14,.0f}                                ║")
    print(f"  ║  FDV:           ${fdv:>14,.0f}                                ║")
    print(f"  ║  流通量:        {circ:>14,.0f} EDGE ({circ/EDGE_TOTAL_SUPPLY*100:.1f}%)          ║")
    print(f"  ║  24h 交易量:    ${vol_24h:>14,.0f}                                ║")
    print(f"  ║  量/市值比:     {vol_mcap_ratio:>10.2f}%                                  ║")
    print(f"  ╠{'═'*66}╣")
    print(f"  ║  B. 协议收入                                                     ║")
    print(f"  ╠{'═'*66}╣")
    print(f"  ║  累计手续费:    ${fee_total:>14,.0f}                                ║")
    print(f"  ║  近7天日均:     ${fee_7d_avg:>14,.0f}                                ║")
    print(f"  ║  近30天日均:    ${fee_30d_avg:>14,.0f}                                ║")
    print(f"  ║  年化 (30天):   ${fee_annualized:>14,.0f}                                ║")
    print(f"  ║  日手续费峰值:  ${fee_peak:>14,.0f}                                ║")
    print(f"  ║  当前/峰值:     {fee_vs_peak:>10.1f}%                                  ║")
    print(f"  ╠{'═'*66}╣")
    print(f"  ║  C. TVL                                                          ║")
    print(f"  ╠{'═'*66}╣")
    print(f"  ║  当前 TVL:      ${tvl_current:>14,.0f}                                ║")
    print(f"  ║  峰值 TVL:      ${tvl_peak:>14,.0f}                                ║")
    print(f"  ║  TVL 留存率:    {tvl_retention:>10.1f}%                                  ║")
    print(f"  ║  资本效率:      {tvl_efficiency:>10.4f}% (日手续费/TVL)              ║")
    print(f"  ╚{'═'*66}╝")

    # ── 估值评估 ──
    print(f"\n  ── 估值指标 ──")
    print(f"  P/F (市值/年化费):   {pf_ratio:.2f}x")
    print(f"  P/F (FDV/年化费):    {pf_fdv:.2f}x")
    print(f"  对比: Hyperliquid ~15x | dYdX ~10x | GMX ~8x")

    if pf_ratio < 3:
        print(f"  >> 极低 P/F — 市场怀疑收入可持续性 OR 价格发现不充分")
    elif pf_ratio < 8:
        print(f"  >> 合理偏低 P/F — 如果收入可持续则被低估")
    else:
        print(f"  >> P/F 在行业正常范围")

    # ── 空投抛压评估 ──
    print(f"\n  ── 空投抛压评估 ──")
    airdrop_total = EDGE_TOTAL_SUPPLY * 0.30
    unclaimed = airdrop_total - circ
    airdrop_usd = circ * price

    print(f"  空投总量:     {airdrop_total:,.0f} EDGE (30%)")
    print(f"  已流通:       {circ:,.0f} EDGE ({claim_pct:.1f}% 已 claim)")
    print(f"  未 claim:     {unclaimed:,.0f} EDGE")
    print(f"  已流通 USD:   ${airdrop_usd:,.0f}")
    print(f"  日交易量:     ${vol_24h:,.0f}")

    if vol_24h > 0:
        days_to_absorb = airdrop_usd / vol_24h
        print(f"  全量抛压吸收: 需 {days_to_absorb:.0f} 天 (按当前日量)")

    # ── 综合评级 ──
    print(f"\n  {'='*50}")
    print(f"  综合健康度评级")
    print(f"  {'='*50}")

    scores = []

    # 收入可持续性
    r1 = rating(fee_vs_peak, [30, 60], ["下降严重", "下降中", "相对稳定"])
    scores.append(("收入趋势 (当前/峰值)", f"{fee_vs_peak:.0f}%", r1))

    # TVL 留存
    r2 = rating(100 - tvl_retention, [30, 60], ["健康", "中等流失", "大量流失"])
    scores.append(("TVL 留存率", f"{tvl_retention:.0f}%", r2))

    # P/F 估值
    r3 = rating(pf_ratio, [3, 8], ["极低(怀疑可持续)", "合理偏低", "正常"])
    scores.append(("P/F 估值", f"{pf_ratio:.1f}x", r3))

    # 解锁比例
    unlock_pct = 30  # 30% at TGE
    r4 = rating(unlock_pct, [15, 25], ["低抛压", "中等抛压", "高抛压"])
    scores.append(("TGE 解锁比例", f"{unlock_pct}%", r4))

    # 流动性
    r5 = rating(vol_mcap_ratio, [1, 5], ["流动性极薄", "流动性一般", "流动性充足"])
    scores.append(("流动性 (量/市值)", f"{vol_mcap_ratio:.1f}%", r5))

    # 团队锁仓
    scores.append(("团队锁仓", "24m cliff + 24m vest", "健康"))

    print(f"\n  {'指标':<25} {'值':>15} {'评级':>12}")
    print(f"  {'-'*55}")
    for name, val, grade in scores:
        print(f"  {name:<25} {val:>15} {grade:>12}")

    # ── 关键结论 ──
    print(f"\n  ── 关键结论 ──")
    print(f"  1. 手续费收入: 年化 ${fee_annualized/1e6:.0f}M，但从峰值下降 {100-fee_vs_peak:.0f}%")
    print(f"  2. TVL 从峰值下降 {100-tvl_retention:.0f}%，资金在流出")
    print(f"  3. 30% 空投全量解锁，{claim_pct:.0f}% 已 claim，抛压持续中")
    print(f"  4. 日交易量仅 ${vol_24h/1e6:.1f}M，流动性非常薄")
    if pf_ratio < 5:
        print(f"  5. P/F {pf_ratio:.1f}x 远低于同行 — 市场在定价收入下降风险")

    print(f"\n{'='*70}")
    print(f"  报告结束 | {now}")
    print(f"{'='*70}\n")


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    generate_report()
