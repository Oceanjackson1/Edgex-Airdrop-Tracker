"""Edgex WebSocket 客户端"""

import asyncio
import json
import time

import websockets

from config import WS_URL


class EdgexWSClient:
    def __init__(self, url=WS_URL, on_message=None):
        self.url = url
        self.on_message = on_message
        self._ws = None
        self._subscriptions = []
        self._running = False

    def subscribe_depth(self, contract_id, level=15):
        self._subscriptions.append(f"depth.{contract_id}.{level}")

    def subscribe_trades(self, contract_id):
        self._subscriptions.append(f"trades.{contract_id}")

    def subscribe_ticker(self, contract_id=None):
        if contract_id:
            self._subscriptions.append(f"ticker.{contract_id}")
        else:
            self._subscriptions.append("ticker.all")

    def subscribe_metadata(self):
        self._subscriptions.append("metadata")

    async def _handle_ping(self, msg):
        pong = {"type": "pong", "time": msg.get("time", str(int(time.time() * 1000)))}
        await self._ws.send(json.dumps(pong))

    async def _send_subscriptions(self):
        for channel in self._subscriptions:
            msg = {"type": "subscribe", "channel": channel}
            await self._ws.send(json.dumps(msg))
            print(f"  [订阅] {channel}")

    async def connect(self):
        """连接并持续接收消息"""
        self._running = True
        retry_delay = 1

        while self._running:
            try:
                print(f"[WS] 连接 {self.url}")
                async with websockets.connect(self.url, ping_interval=None) as ws:
                    self._ws = ws
                    retry_delay = 1
                    print("[WS] 已连接")
                    await self._send_subscriptions()

                    async for raw in ws:
                        try:
                            msg = json.loads(raw)
                        except json.JSONDecodeError:
                            continue

                        msg_type = msg.get("type")

                        if msg_type == "ping":
                            await self._handle_ping(msg)
                            continue

                        if self.on_message:
                            await self.on_message(msg)

            except websockets.ConnectionClosed as e:
                print(f"[WS] 连接关闭: {e}")
            except Exception as e:
                print(f"[WS] 错误: {e}")

            if self._running:
                print(f"[WS] {retry_delay}s 后重连...")
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 30)

    def stop(self):
        self._running = False
