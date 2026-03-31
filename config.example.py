"""Edgex 订单簿监测 - 配置文件模板

使用方法: 复制此文件为 config.py, 填入你自己的 API key
    cp config.example.py config.py
"""

# ── Edgex API ─────────────────────────────────────────────
BASE_URL = "https://pro.edgex.exchange"
WS_URL = "wss://quote.edgex.exchange/api/v1/public/ws"

# ── EDGE 代币 (Ethereum ERC-20) ───────────────────────────
EDGE_TOKEN_ADDRESS = "0xb0076de78dc50581770bba1d211ddc0ad4f2a241"
EDGE_TOTAL_SUPPLY = 1_000_000_000
EDGE_DECIMALS = 18

# ── Etherscan API (V2, 多 key 轮换提升速率) ──────────────
# 免费注册: https://etherscan.io/myapikey
ETHERSCAN_API_KEYS = [
    "YOUR_ETHERSCAN_KEY_1",
    "YOUR_ETHERSCAN_KEY_2",
    # 添加更多 key 可提升并发速率 (每个 key 5 req/s)
]
ETHERSCAN_BASE_URL = "https://api.etherscan.io/v2/api"

# ── DefiLlama API (公开, 无需 key) ───────────────────────
DEFILLAMA_BASE_URL = "https://api.llama.fi"

# ── 已知 CEX 热钱包地址 (Ethereum) ────────────────────────
CEX_ADDRESSES = {
    # Binance
    "0x28c6c06298d514db089934071355e5743bf21d60": "Binance 14",
    "0x21a31ee1afc51d94c2efccaa2092ad1028285549": "Binance 36",
    "0xdfd5293d8e347dfe59e90efd55b2956a1343963d": "Binance 16",
    "0xf977814e90da44bfa03b6295a0616a897441acec": "Binance 8",
    "0x5a52e96bacdabb82fd05763e25335261b270efcb": "Binance 28",
    # OKX
    "0x6cc5f688a315f3dc28a7781717a9a798a59fda7b": "OKX",
    "0x98ec059dc3adfbdd63429227d09cb12b17819ff4": "OKX 2",
    # Bybit
    "0xf89d7b9c864f589bbf53a82105107622b35eaa40": "Bybit",
    "0x1db92e2eebc8e0c075a02bea49a2935bcd2dfcf4": "Bybit 2",
    # MEXC
    "0x75e89d5979e4f6fba9f97c104c2f0afb3f1dcb88": "MEXC",
    # KuCoin
    "0xf16e9b0d03470827a95cdfd0cb8a8a3b46969b91": "KuCoin",
    "0xd6216fc19db775df9774a6e33526131da7d19a2c": "KuCoin 2",
    # Gate.io
    "0x0d0707963952f2fba59dd06f2b425ace40b492fe": "Gate.io",
    # Crypto.com
    "0x6262998ced04146fa42253a5c0af90ca02dfd2a3": "Crypto.com",
    # Bitget
    "0x97b9d2e4a0d8e2fc318d1a30b261c187243b1c1a": "Bitget",
    # HTX (Huobi)
    "0x46340b20830761efd32832a74d7169b29feb9758": "HTX",
}

# ── Uniswap 相关 ──────────────────────────────────────────
USDT_ADDRESS = "0xdac17f958d2ee523a2206206994597c13d831ec7"
USDC_ADDRESS = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH_ADDRESS = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"

# ── Edgex 订单簿监控 ──────────────────────────────────────
WATCH_CONTRACTS = {
    "10000001": "BTCUSD",
    "10000002": "ETHUSD",
    "10000003": "SOLUSD",
}

POLL_INTERVAL = 15
DEPTH_LEVEL = 200
DATA_DIR = "data"
LARGE_ORDER_THRESHOLD_USD = 50000
PRICE_IMPACT_LEVELS = [10000, 50000, 100000, 500000]
