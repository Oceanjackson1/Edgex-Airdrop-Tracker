"""Edgex 数据分析与可视化

用法:
    python analyzer.py                    # 分析所有数据
    python analyzer.py --contract 10000001 # 分析指定合约
    python analyzer.py --type depth        # 只分析深度数据
"""

import argparse
import glob
import json
import os
from datetime import datetime

import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import pandas as pd

from config import DATA_DIR

plt.rcParams["font.sans-serif"] = ["Arial Unicode MS", "PingFang SC", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False


def load_depth_data(contract_id=None):
    """加载深度快照数据"""
    pattern = os.path.join(DATA_DIR, "depth", f"{contract_id}_*.json" if contract_id else "*.json")
    files = sorted(glob.glob(pattern))
    records = []
    for f in files:
        basename = os.path.basename(f)
        parts = basename.replace(".json", "").split("_", 1)
        cid = parts[0]
        ts_str = parts[1] if len(parts) > 1 else ""
        try:
            ts = datetime.strptime(ts_str, "%Y%m%d_%H%M%S")
        except ValueError:
            continue
        with open(f) as fh:
            data = json.load(fh)
        asks = data.get("asks", [])
        bids = data.get("bids", [])
        total_ask = sum(float(a["size"]) for a in asks) if asks else 0
        total_bid = sum(float(b["size"]) for b in bids) if bids else 0
        best_ask = float(asks[0]["price"]) if asks else 0
        best_bid = float(bids[0]["price"]) if bids else 0
        spread = best_ask - best_bid
        total = total_bid + total_ask
        imbalance = (total_bid - total_ask) / total if total else 0

        records.append({
            "ts": ts,
            "contract_id": cid,
            "total_bid": total_bid,
            "total_ask": total_ask,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "spread": spread,
            "spread_pct": spread / best_ask * 100 if best_ask else 0,
            "imbalance": imbalance,
        })
    return pd.DataFrame(records)


def load_ticker_data():
    """加载 Ticker 快照数据"""
    pattern = os.path.join(DATA_DIR, "ticker", "all_*.json")
    files = sorted(glob.glob(pattern))
    records = []
    for f in files:
        basename = os.path.basename(f)
        ts_str = basename.replace("all_", "").replace(".json", "")
        try:
            ts = datetime.strptime(ts_str, "%Y%m%d_%H%M%S")
        except ValueError:
            continue
        with open(f) as fh:
            data = json.load(fh)
        if isinstance(data, list):
            for t in data:
                records.append({
                    "ts": ts,
                    "contract_id": str(t.get("contractId", "")),
                    "last_price": float(t.get("lastPrice", 0) or 0),
                    "open_interest": float(t.get("openInterest", 0) or 0),
                    "volume_24h": float(t.get("value", 0) or 0),
                    "funding_rate": float(t.get("fundingRate", 0) or 0),
                    "price_change_24h": float(t.get("priceChangePercent", 0) or 0),
                })
    return pd.DataFrame(records)


def load_funding_data(contract_id=None):
    """加载资金费率数据"""
    pattern = os.path.join(DATA_DIR, "funding", f"{contract_id}_*.json" if contract_id else "*.json")
    files = sorted(glob.glob(pattern))
    records = []
    for f in files:
        basename = os.path.basename(f)
        parts = basename.replace(".json", "").split("_", 1)
        cid = parts[0]
        ts_str = parts[1] if len(parts) > 1 else ""
        try:
            ts = datetime.strptime(ts_str, "%Y%m%d_%H%M%S")
        except ValueError:
            continue
        with open(f) as fh:
            data = json.load(fh)
        if isinstance(data, list):
            for item in data:
                records.append({
                    "ts": ts,
                    "contract_id": cid,
                    "funding_rate": float(item.get("fundingRate", 0) or 0),
                    "oracle_price": float(item.get("oraclePrice", 0) or 0),
                    "index_price": float(item.get("indexPrice", 0) or 0),
                })
        elif isinstance(data, dict):
            records.append({
                "ts": ts,
                "contract_id": cid,
                "funding_rate": float(data.get("fundingRate", 0) or 0),
                "oracle_price": float(data.get("oraclePrice", 0) or 0),
                "index_price": float(data.get("indexPrice", 0) or 0),
            })
    return pd.DataFrame(records)


def load_large_trades(contract_id=None):
    """加载大单记录"""
    pattern = os.path.join(DATA_DIR, "trades",
                           f"large_trades_{contract_id}.jsonl" if contract_id else "large_trades_*.jsonl")
    files = glob.glob(pattern)
    records = []
    for f in files:
        with open(f) as fh:
            for line in fh:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
    return pd.DataFrame(records)


# ── 可视化函数 ────────────────────────────────────────────

def plot_depth_imbalance(df, contract_id=None):
    """订单簿买卖不平衡度随时间变化"""
    if contract_id:
        df = df[df["contract_id"] == contract_id]
    if df.empty:
        print("无深度数据")
        return

    for cid, group in df.groupby("contract_id"):
        fig, axes = plt.subplots(3, 1, figsize=(14, 10), sharex=True)
        fig.suptitle(f"订单簿分析 - {cid}", fontsize=14)

        # 不平衡度
        ax = axes[0]
        ax.plot(group["ts"], group["imbalance"], color="steelblue", linewidth=1)
        ax.axhline(y=0, color="gray", linestyle="--", alpha=0.5)
        ax.axhline(y=0.05, color="green", linestyle=":", alpha=0.3)
        ax.axhline(y=-0.05, color="red", linestyle=":", alpha=0.3)
        ax.fill_between(group["ts"], group["imbalance"], 0,
                        where=group["imbalance"] > 0, alpha=0.3, color="green")
        ax.fill_between(group["ts"], group["imbalance"], 0,
                        where=group["imbalance"] < 0, alpha=0.3, color="red")
        ax.set_ylabel("不平衡度")
        ax.set_title("买卖不平衡度 (>0 偏多, <0 偏空)")

        # 买卖深度
        ax = axes[1]
        ax.plot(group["ts"], group["total_bid"], label="买单总量", color="green", alpha=0.7)
        ax.plot(group["ts"], group["total_ask"], label="卖单总量", color="red", alpha=0.7)
        ax.legend()
        ax.set_ylabel("数量")
        ax.set_title("买卖深度对比")

        # Spread
        ax = axes[2]
        ax.plot(group["ts"], group["spread_pct"], color="orange", linewidth=1)
        ax.set_ylabel("Spread (%)")
        ax.set_title("价差百分比")
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))

        plt.tight_layout()
        plt.savefig(f"depth_analysis_{cid}.png", dpi=150, bbox_inches="tight")
        print(f"  已保存: depth_analysis_{cid}.png")
        plt.close()


def plot_oi_and_volume(ticker_df, contract_id=None):
    """持仓量和成交量变化"""
    if contract_id:
        ticker_df = ticker_df[ticker_df["contract_id"] == contract_id]
    if ticker_df.empty:
        print("无 Ticker 数据")
        return

    for cid, group in ticker_df.groupby("contract_id"):
        fig, axes = plt.subplots(3, 1, figsize=(14, 10), sharex=True)
        fig.suptitle(f"行情分析 - {cid}", fontsize=14)

        # 价格
        ax = axes[0]
        ax.plot(group["ts"], group["last_price"], color="steelblue")
        ax.set_ylabel("价格")
        ax.set_title("最新价格")

        # OI
        ax = axes[1]
        ax.plot(group["ts"], group["open_interest"], color="purple")
        ax.set_ylabel("持仓量")
        ax.set_title("持仓量 (Open Interest)")

        # 资金费率
        ax = axes[2]
        ax.bar(group["ts"], group["funding_rate"], color="teal", alpha=0.7, width=0.001)
        ax.axhline(y=0, color="gray", linestyle="--", alpha=0.5)
        ax.set_ylabel("资金费率")
        ax.set_title("资金费率")
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))

        plt.tight_layout()
        plt.savefig(f"ticker_analysis_{cid}.png", dpi=150, bbox_inches="tight")
        print(f"  已保存: ticker_analysis_{cid}.png")
        plt.close()


def plot_large_trades(trades_df):
    """大单分布图"""
    if trades_df.empty:
        print("无大单数据")
        return

    fig, ax = plt.subplots(figsize=(14, 6))
    if "ts" in trades_df.columns:
        trades_df["ts_parsed"] = pd.to_datetime(trades_df["ts"])

    for contract in trades_df["contract"].unique():
        sub = trades_df[trades_df["contract"] == contract]
        buys = sub[sub["side"].str.lower().isin(["buy", "bid"])]
        sells = sub[~sub["side"].str.lower().isin(["buy", "bid"])]

        if not buys.empty:
            ax.scatter(buys["ts_parsed"], buys["usd"], color="green", alpha=0.6,
                       s=buys["usd"] / 5000, label=f"{contract} 买入")
        if not sells.empty:
            ax.scatter(sells["ts_parsed"], sells["usd"], color="red", alpha=0.6,
                       s=sells["usd"] / 5000, label=f"{contract} 卖出")

    ax.set_ylabel("USD 金额")
    ax.set_title("大单分布")
    ax.legend()
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    plt.tight_layout()
    plt.savefig("large_trades.png", dpi=150, bbox_inches="tight")
    print("  已保存: large_trades.png")
    plt.close()


def print_statistics(depth_df, ticker_df):
    """打印统计摘要"""
    print("\n" + "=" * 60)
    print("数据统计摘要")
    print("=" * 60)

    if not depth_df.empty:
        print(f"\n深度快照总数: {len(depth_df)}")
        for cid, group in depth_df.groupby("contract_id"):
            print(f"\n  {cid}:")
            print(f"    时间范围: {group['ts'].min()} ~ {group['ts'].max()}")
            print(f"    平均不平衡度: {group['imbalance'].mean():.4f}")
            print(f"    不平衡度范围: [{group['imbalance'].min():.4f}, {group['imbalance'].max():.4f}]")
            print(f"    平均Spread: {group['spread_pct'].mean():.4f}%")
            print(f"    平均买单深度: {group['total_bid'].mean():.2f}")
            print(f"    平均卖单深度: {group['total_ask'].mean():.2f}")

    if not ticker_df.empty:
        print(f"\nTicker 快照总数: {len(ticker_df)}")
        for cid, group in ticker_df.groupby("contract_id"):
            if group["open_interest"].sum() > 0:
                print(f"\n  {cid}:")
                print(f"    OI 范围: {group['open_interest'].min():.2f} ~ {group['open_interest'].max():.2f}")
                oi_change = group["open_interest"].iloc[-1] - group["open_interest"].iloc[0]
                print(f"    OI 变化: {oi_change:+.2f}")


def main():
    parser = argparse.ArgumentParser(description="Edgex 数据分析")
    parser.add_argument("--contract", type=str, default=None, help="指定合约ID")
    parser.add_argument("--type", type=str, default="all",
                        choices=["all", "depth", "ticker", "trades"],
                        help="分析类型")
    args = parser.parse_args()

    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    print("[分析] 加载数据中...\n")

    if args.type in ("all", "depth"):
        depth_df = load_depth_data(args.contract)
        print(f"  深度数据: {len(depth_df)} 条")
        if not depth_df.empty:
            plot_depth_imbalance(depth_df, args.contract)

    if args.type in ("all", "ticker"):
        ticker_df = load_ticker_data()
        print(f"  Ticker 数据: {len(ticker_df)} 条")
        if not ticker_df.empty:
            plot_oi_and_volume(ticker_df, args.contract)

    if args.type in ("all", "trades"):
        trades_df = load_large_trades(args.contract)
        print(f"  大单数据: {len(trades_df)} 条")
        if not trades_df.empty:
            plot_large_trades(trades_df)

    if args.type == "all":
        depth_df = load_depth_data(args.contract) if "depth_df" not in dir() else depth_df
        ticker_df = load_ticker_data() if "ticker_df" not in dir() else ticker_df
        print_statistics(depth_df, ticker_df)

    print("\n[完成] 分析结束")


if __name__ == "__main__":
    main()
