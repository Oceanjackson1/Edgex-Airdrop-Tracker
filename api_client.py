"""Edgex Public API 客户端"""

import requests
from config import BASE_URL


class EdgexClient:
    def __init__(self, base_url=BASE_URL):
        self.base_url = base_url
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    def _get(self, path, params=None):
        url = f"{self.base_url}{path}"
        resp = self.session.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != "SUCCESS":
            raise RuntimeError(f"API error: {data}")
        return data.get("data")

    # ── Meta ──────────────────────────────────────────────
    def get_metadata(self):
        """获取全部合约和币种元数据"""
        return self._get("/api/v1/public/meta/getMetaData")

    def get_server_time(self):
        return self._get("/api/v1/public/meta/getServerTime")

    # ── Quote / 行情 ─────────────────────────────────────
    def get_depth(self, contract_id, level=200):
        """获取订单簿深度 (level: 15 或 200)

        API 返回 list，取第一个元素。
        asks/bids 格式: [{"price": "xxx", "size": "yyy"}, ...]
        """
        data = self._get("/api/v1/public/quote/getDepth", {
            "contractId": contract_id,
            "level": level,
        })
        if isinstance(data, list) and data:
            return data[0]
        return data

    def get_ticker(self, contract_id=None):
        """获取 24h Ticker，不传 contract_id 返回全部"""
        params = {}
        if contract_id:
            params["contractId"] = contract_id
        return self._get("/api/v1/public/quote/getTicker", params or None)

    def get_kline(self, contract_id, kline_type="1m", size=100):
        return self._get("/api/v1/public/quote/getKline", {
            "contractId": contract_id,
            "klineType": kline_type,
            "size": size,
        })

    def get_ticket_summary(self, period=None):
        """全平台成交汇总"""
        params = {}
        if period:
            params["period"] = period
        return self._get("/api/v1/public/quote/getTicketSummary", params or None)

    def get_long_short_ratio(self, contract_ids=None):
        """多空比"""
        params = {}
        if contract_ids:
            params["filterContractIdList"] = ",".join(contract_ids)
        return self._get("/api/v1/public/quote/getExchangeLongShortRatio", params or None)

    # ── Funding / 资金费率 ────────────────────────────────
    def get_latest_funding_rate(self, contract_id=None):
        params = {}
        if contract_id:
            params["contractId"] = contract_id
        return self._get("/api/v1/public/funding/getLatestFundingRate", params or None)

    def get_funding_rate_page(self, contract_id, size=100):
        return self._get("/api/v1/public/funding/getFundingRatePage", {
            "contractId": contract_id,
            "size": size,
        })

    # ── 辅助方法 ──────────────────────────────────────────
    def find_contract_by_name(self, name_fragment):
        """在元数据中查找包含指定名称片段的合约"""
        meta = self.get_metadata()
        contracts = meta.get("contractList", [])
        return [c for c in contracts if name_fragment.upper() in c.get("contractName", "").upper()]


if __name__ == "__main__":
    client = EdgexClient()

    # 快速测试
    print("=== Server Time ===")
    print(client.get_server_time())

    print("\n=== BTCUSD Depth (15 levels) ===")
    depth = client.get_depth("10000001", level=15)
    if depth:
        asks = depth.get("asks", [])[:3]
        bids = depth.get("bids", [])[:3]
        print(f"  Top 3 asks: {[(a['price'], a['size']) for a in asks]}")
        print(f"  Top 3 bids: {[(b['price'], b['size']) for b in bids]}")

    print("\n=== Search EDGE contracts ===")
    edge_contracts = client.find_contract_by_name("EDGE")
    if edge_contracts:
        for c in edge_contracts:
            print(f"  Found: {c.get('contractName')} (ID: {c.get('contractId')})")
    else:
        print("  No EDGE contract found yet")
