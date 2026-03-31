"""Edgex WebSocket 实时监控

用法:
    python realtime_monitor.py
    python realtime_monitor.py --contracts 10000001,10000002
"""

import argparse
import asyncio
import json
import os
from datetime import datetime, timezone

from config import DATA_DIR, LARGE_ORDER_THRESHOLD_USD, WATCH_CONTRACTS
from ws_client import EdgexWSClient


class RealtimeMonitor:
    def __init__(self, contracts):
        self.contracts = contracts  # {id: name}
        self.depth_state = {}      # contract_id -> latest depth snapshot
        self.trade_count = {}      # contract_id -> count since last report
        self.trade_volume = {}     # contract_id -> volume since last report
        self.large_trades = []     # 大单记录
        self.log_dir = os.path.join(DATA_DIR, "trades")
        os.makedirs(self.log_dir, exist_ok=True)

    async def on_message(self, msg):
        msg_type = msg.get("type")
        channel = msg.get("channel", "")
        ts = datetime.now(timezone.utc).isoformat()

        if msg_type == "snapshot" or msg_type == "update":
            if channel.startswith("depth."):
                await self._handle_depth(channel, msg, ts)
            elif channel.startswith("trades."):
                await self._handle_trades(channel, msg, ts)
            elif channel.startswith("ticker."):
                await self._handle_ticker(channel, msg, ts)

    async def _handle_depth(self, channel, msg, ts):
        parts = channel.split(".")
        contract_id = parts[1] if len(parts) > 1 else "unknown"
        cname = self.contracts.get(contract_id, contract_id)

        data = msg.get("data", {})
        asks = data.get("asks", [])
        bids = data.get("bids", [])

        total_ask = sum(float(a[1]) for a in asks) if asks else 0
        total_bid = sum(float(b[1]) for b in bids) if bids else 0
        total = total_bid + total_ask

        imbalance = (total_bid - total_ask) / total if total else 0
        best_bid = float(bids[0][0]) if bids else 0
        best_ask = float(asks[0][0]) if asks else 0
        spread = best_ask - best_bid if (best_ask and best_bid) else 0

        prev = self.depth_state.get(contract_id, {})
        prev_imb = prev.get("imbalance", 0)
        imb_delta = imbalance - prev_imb

        self.depth_state[contract_id] = {
            "imbalance": imbalance,
            "total_bid": total_bid,
            "total_ask": total_ask,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "spread": spread,
            "ts": ts,
        }

        # 只在不平衡度显著变化时打印
        if abs(imb_delta) > 0.02 or contract_id not in prev:
            direction = "偏多" if imbalance > 0.05 else ("偏空" if imbalance < -0.05 else "均衡")
            print(f"[{ts[:19]}] {cname} 深度 | "
                  f"Bid:{total_bid:.1f} Ask:{total_ask:.1f} | "
                  f"不平衡:{imbalance:+.3f}({direction}) Δ{imb_delta:+.3f} | "
                  f"Spread:{spread:.4f}")

    async def _handle_trades(self, channel, msg, ts):
        parts = channel.split(".")
        contract_id = parts[1] if len(parts) > 1 else "unknown"
        cname = self.contracts.get(contract_id, contract_id)

        trades = msg.get("data", [])
        if not isinstance(trades, list):
            trades = [trades]

        for trade in trades:
            price = float(trade.get("price", 0))
            size = float(trade.get("size", 0))
            side = trade.get("side", "?")
            usd_value = price * size

            # 累计统计
            self.trade_count[contract_id] = self.trade_count.get(contract_id, 0) + 1
            self.trade_volume[contract_id] = self.trade_volume.get(contract_id, 0) + usd_value

            # 大单检测
            if usd_value >= LARGE_ORDER_THRESHOLD_USD:
                record = {
                    "ts": ts,
                    "contract": cname,
                    "side": side,
                    "price": price,
                    "size": size,
                    "usd": usd_value,
                }
                self.large_trades.append(record)
                side_label = "买入" if side.lower() in ("buy", "bid") else "卖出"
                print(f"[{ts[:19]}] *** 大单 *** {cname} {side_label} "
                      f"${usd_value:,.0f} @ {price} x {size}")

                # 写入文件
                filepath = os.path.join(self.log_dir, f"large_trades_{contract_id}.jsonl")
                with open(filepath, "a") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")

    async def _handle_ticker(self, channel, msg, ts):
        data = msg.get("data", {})
        if isinstance(data, list):
            # ticker.all 返回列表
            for t in data:
                cid = str(t.get("contractId", ""))
                if cid in self.contracts:
                    oi = t.get("openInterest", "")
                    fr = t.get("fundingRate", "")
                    lp = t.get("lastPrice", "")
                    print(f"[{ts[:19]}] {self.contracts[cid]} Ticker | "
                          f"Price:{lp} OI:{oi} FR:{fr}")

    def print_summary(self):
        """打印当前汇总"""
        print("\n" + "=" * 60)
        print(f"[汇总] {datetime.now().strftime('%H:%M:%S')}")
        for cid, cname in self.contracts.items():
            state = self.depth_state.get(cid, {})
            count = self.trade_count.get(cid, 0)
            vol = self.trade_volume.get(cid, 0)
            imb = state.get("imbalance", 0)
            print(f"  {cname}: 成交{count}笔 ${vol:,.0f} | 不平衡度:{imb:+.3f}")
        large_count = len(self.large_trades)
        if large_count:
            print(f"  大单总数: {large_count}")
        print("=" * 60 + "\n")


async def periodic_summary(monitor, interval=60):
    """定时打印汇总"""
    while True:
        await asyncio.sleep(interval)
        monitor.print_summary()


async def main(contracts):
    monitor = RealtimeMonitor(contracts)
    client = EdgexWSClient(on_message=monitor.on_message)

    for cid in contracts:
        client.subscribe_depth(cid, level=15)
        client.subscribe_trades(cid)
    client.subscribe_ticker()  # ticker.all

    print(f"[启动] Edgex WebSocket 实时监控")
    print(f"  监控合约: {contracts}")
    print()

    # 并发运行 WS 连接和定时汇总
    await asyncio.gather(
        client.connect(),
        periodic_summary(monitor, interval=60),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Edgex WebSocket 实时监控")
    parser.add_argument("--contracts", type=str, default=None, help="合约ID列表(逗号分隔)")
    args = parser.parse_args()

    contracts = dict(WATCH_CONTRACTS)
    if args.contracts:
        ids = [x.strip() for x in args.contracts.split(",")]
        contracts = {cid: cid for cid in ids}

    try:
        asyncio.run(main(contracts))
    except KeyboardInterrupt:
        print("\n[停止] 实时监控已终止")
