"""Edgex 手续费收入分析 (数据源: DefiLlama)

分析:
  1. 日手续费时间序列 & 趋势
  2. TVL 历史 & 资本效率
  3. 年化收入 & P/F 估值对比
  4. 可视化图表

用法:
    python fee_revenue_analyzer.py
"""

import json
import os
from datetime import datetime, timezone

import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import pandas as pd
import requests

from config import DATA_DIR, DEFILLAMA_BASE_URL

plt.rcParams["font.sans-serif"] = ["Arial Unicode MS", "PingFang SC", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False


def fetch_protocol_data():
    """获取 edgex TVL 历史"""
    print("  拉取 TVL 数据...")
    r = requests.get(f"{DEFILLAMA_BASE_URL}/protocol/edgex", timeout=15)
    r.raise_for_status()
    return r.json()


def fetch_fees_data():
    """获取 edgex 手续费历史"""
    print("  拉取手续费数据...")
    r = requests.get(f"{DEFILLAMA_BASE_URL}/summary/fees/edgex", timeout=15)
    r.raise_for_status()
    return r.json()


def analyze_fees(fees_data):
    """分析手续费数据"""
    print(f"\n{'='*70}")
    print(f"  Edgex 手续费收入分析")
    print(f"{'='*70}")

    # 提取日手续费
    total_data = fees_data.get("totalDataChart", [])
    if not total_data:
        print("  无手续费历史数据")
        return None

    records = []
    for item in total_data:
        ts = item[0]
        fee = item[1]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        records.append({"date": dt, "daily_fee": fee})

    df = pd.DataFrame(records)
    df = df.sort_values("date")

    # 基本统计
    total_fees = fees_data.get("total24h", 0)
    total_all_time = fees_data.get("totalAllTime", 0)

    print(f"\n  历史数据点: {len(df)}")
    print(f"  时间范围: {df['date'].min().strftime('%Y-%m-%d')} → {df['date'].max().strftime('%Y-%m-%d')}")
    print(f"  累计手续费: ${total_all_time:,.0f}")
    print(f"  最近 24h: ${total_fees:,.0f}")

    # 分窗口统计
    now = df["date"].max()
    for window, label in [(7, "7天"), (30, "30天"), (90, "90天")]:
        mask = df["date"] >= (now - pd.Timedelta(days=window))
        subset = df[mask]
        if not subset.empty:
            avg = subset["daily_fee"].mean()
            total = subset["daily_fee"].sum()
            annualized = avg * 365
            print(f"\n  近 {label}:")
            print(f"    日均手续费: ${avg:,.0f}")
            print(f"    合计: ${total:,.0f}")
            print(f"    年化: ${annualized:,.0f}")

    # 趋势: 近 30 天 vs 前 30 天
    mask_recent = (df["date"] >= (now - pd.Timedelta(days=30)))
    mask_prev = (df["date"] >= (now - pd.Timedelta(days=60))) & (df["date"] < (now - pd.Timedelta(days=30)))
    recent_avg = df[mask_recent]["daily_fee"].mean() if df[mask_recent].shape[0] > 0 else 0
    prev_avg = df[mask_prev]["daily_fee"].mean() if df[mask_prev].shape[0] > 0 else 0

    if prev_avg > 0:
        trend_pct = (recent_avg - prev_avg) / prev_avg * 100
        trend_label = "上升" if trend_pct > 0 else "下降"
        print(f"\n  趋势: 近30天均 ${recent_avg:,.0f} vs 前30天均 ${prev_avg:,.0f} → {trend_label} {abs(trend_pct):.1f}%")

    # 峰值
    peak_row = df.loc[df["daily_fee"].idxmax()]
    print(f"\n  历史峰值: ${peak_row['daily_fee']:,.0f} ({peak_row['date'].strftime('%Y-%m-%d')})")
    print(f"  当前 vs 峰值: {recent_avg / peak_row['daily_fee'] * 100:.1f}%")

    return df


def analyze_tvl(protocol_data):
    """分析 TVL 数据"""
    print(f"\n{'='*70}")
    print(f"  Edgex TVL 分析")
    print(f"{'='*70}")

    tvl_data = protocol_data.get("tvl", [])
    if not tvl_data:
        print("  无 TVL 数据")
        return None

    records = []
    for item in tvl_data:
        ts = item.get("date", 0)
        val = item.get("totalLiquidityUSD", 0)
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        records.append({"date": dt, "tvl": val})

    df = pd.DataFrame(records)
    df = df.sort_values("date")

    current_tvl = df["tvl"].iloc[-1] if not df.empty else 0
    peak_tvl = df["tvl"].max()
    peak_date = df.loc[df["tvl"].idxmax(), "date"]

    print(f"\n  当前 TVL: ${current_tvl:,.0f}")
    print(f"  峰值 TVL: ${peak_tvl:,.0f} ({peak_date.strftime('%Y-%m-%d')})")
    print(f"  当前/峰值: {current_tvl / peak_tvl * 100:.1f}%")

    return df


def compute_valuation_metrics(fee_df, current_mcap=110_000_000):
    """计算估值指标"""
    print(f"\n{'='*70}")
    print(f"  估值对比分析")
    print(f"{'='*70}")

    if fee_df is None or fee_df.empty:
        return

    now = fee_df["date"].max()
    mask_30d = fee_df["date"] >= (now - pd.Timedelta(days=30))
    avg_30d = fee_df[mask_30d]["daily_fee"].mean()
    annualized = avg_30d * 365

    pf_ratio = current_mcap / annualized if annualized > 0 else float("inf")

    print(f"\n  EDGE 当前市值: ${current_mcap:,.0f}")
    print(f"  年化手续费 (30天): ${annualized:,.0f}")
    print(f"  P/F ratio: {pf_ratio:.2f}x")

    # 对比
    print(f"\n  ── 同行 P/F 对比 ──")
    comps = [
        ("edgex (当前)", pf_ratio),
        ("Hyperliquid", 15.0),
        ("dYdX", 10.0),
        ("GMX", 8.0),
    ]
    for name, pf in comps:
        implied_mcap = annualized * pf
        print(f"    {name:<20} P/F={pf:<6.1f}x → 隐含市值 ${implied_mcap:,.0f}")

    if pf_ratio < 3:
        print(f"\n  >> P/F {pf_ratio:.1f}x 极低，可能原因:")
        print(f"     1. 市场认为手续费不可持续 (激励驱动)")
        print(f"     2. 代币刚上线，价格发现不充分")
        print(f"     3. 流动性太薄，市值被低估")


def plot_fee_and_tvl(fee_df, tvl_df):
    """生成手续费 + TVL 可视化"""
    if fee_df is None:
        return

    fig, axes = plt.subplots(2, 1, figsize=(14, 10), sharex=False)
    fig.suptitle("Edgex 手续费 & TVL 分析", fontsize=14)

    # 手续费趋势
    ax = axes[0]
    ax.bar(fee_df["date"], fee_df["daily_fee"], color="steelblue", alpha=0.6, width=0.8)
    # 7 天移动平均
    fee_df = fee_df.copy()
    fee_df["ma7"] = fee_df["daily_fee"].rolling(7).mean()
    ax.plot(fee_df["date"], fee_df["ma7"], color="red", linewidth=2, label="7日均线")
    ax.set_ylabel("日手续费 (USD)")
    ax.set_title("日手续费收入")
    ax.legend()
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f"${x/1e6:.1f}M" if x >= 1e6 else f"${x/1e3:.0f}K"))

    # TVL
    if tvl_df is not None and not tvl_df.empty:
        ax = axes[1]
        ax.fill_between(tvl_df["date"], tvl_df["tvl"], alpha=0.3, color="green")
        ax.plot(tvl_df["date"], tvl_df["tvl"], color="green", linewidth=1.5)
        ax.set_ylabel("TVL (USD)")
        ax.set_title("Total Value Locked")
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f"${x/1e6:.0f}M"))

    plt.tight_layout()
    plt.savefig("fee_tvl_analysis.png", dpi=150, bbox_inches="tight")
    print(f"\n  已保存: fee_tvl_analysis.png")
    plt.close()


def main():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    print("[Edgex 手续费收入分析]\n")

    # 拉取数据
    protocol_data = fetch_protocol_data()
    fees_data = fetch_fees_data()

    # 缓存到本地
    save_dir = os.path.join(DATA_DIR, "defi_llama")
    os.makedirs(save_dir, exist_ok=True)
    ts_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    with open(os.path.join(save_dir, f"protocol_{ts_str}.json"), "w") as f:
        json.dump(protocol_data, f)
    with open(os.path.join(save_dir, f"fees_{ts_str}.json"), "w") as f:
        json.dump(fees_data, f)

    # 分析
    fee_df = analyze_fees(fees_data)
    tvl_df = analyze_tvl(protocol_data)
    compute_valuation_metrics(fee_df)
    plot_fee_and_tvl(fee_df, tvl_df)

    print(f"\n[完成]")


if __name__ == "__main__":
    main()
