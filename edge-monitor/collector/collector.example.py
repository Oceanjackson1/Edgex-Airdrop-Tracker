"""EDGE Monitor Collector — 定时采集链上/市场/手续费数据写入 PostgreSQL"""

import itertools
import logging
import os
import threading
import time
import concurrent.futures
from collections import defaultdict
from datetime import datetime, timezone

import psycopg2
import psycopg2.extras
import requests
import schedule

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("collector")

# ── 配置 ──────────────────────────────────────────────────
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://edge_monitor:YOUR_DB_PASSWORD@edge-db:5432/edge_monitor")
ETHERSCAN_BASE = "https://api.etherscan.io/v2/api"
COINGECKO_BASE = os.environ.get("COINGECKO_BASE", "https://pro-api.coingecko.com/api/v3")
COINGECKO_KEY = os.environ.get("COINGECKO_KEY", "YOUR_COINGECKO_PRO_KEY")
COINGECKO_HEADERS = {"x-cg-pro-api-key": COINGECKO_KEY}
EDGE_CG_ID = "edgex"
EDGE_TOKEN = "0xb0076de78dc50581770bba1d211ddc0ad4f2a241"
EDGE_DECIMALS = 18
DISTRIBUTOR = "0x12f2375dc85aaf8b76e8c9411855915ca25dffad"

# 多 key 轮换提升 Etherscan 速率, 从环境变量或直接填入
ETHERSCAN_KEYS = os.environ.get("ETHERSCAN_KEYS", "").split(",") if os.environ.get("ETHERSCAN_KEYS") else [
    "YOUR_ETHERSCAN_KEY_1",
    "YOUR_ETHERSCAN_KEY_2",
]

CEX_ADDRESSES = {
    "0x28c6c06298d514db089934071355e5743bf21d60": "Binance",
    "0x21a31ee1afc51d94c2efccaa2092ad1028285549": "Binance",
    "0xdfd5293d8e347dfe59e90efd55b2956a1343963d": "Binance",
    "0xf977814e90da44bfa03b6295a0616a897441acec": "Binance",
    "0x5a52e96bacdabb82fd05763e25335261b270efcb": "Binance",
    "0x6cc5f688a315f3dc28a7781717a9a798a59fda7b": "OKX",
    "0x98ec059dc3adfbdd63429227d09cb12b17819ff4": "OKX",
    "0xf89d7b9c864f589bbf53a82105107622b35eaa40": "Bybit",
    "0x1db92e2eebc8e0c075a02bea49a2935bcd2dfcf4": "Bybit",
    "0x75e89d5979e4f6fba9f97c104c2f0afb3f1dcb88": "MEXC",
    "0xf16e9b0d03470827a95cdfd0cb8a8a3b46969b91": "KuCoin",
    "0xd6216fc19db775df9774a6e33526131da7d19a2c": "KuCoin",
    "0x0d0707963952f2fba59dd06f2b425ace40b492fe": "Gate.io",
    "0x6262998ced04146fa42253a5c0af90ca02dfd2a3": "Crypto.com",
    "0x46340b20830761efd32832a74d7169b29feb9758": "HTX",
}

_key_cycle = itertools.cycle(ETHERSCAN_KEYS)
_lock = threading.Lock()


def get_key():
    with _lock:
        return next(_key_cycle)


def get_db():
    return psycopg2.connect(DATABASE_URL)


def to_edge(v):
    return int(v) / (10 ** EDGE_DECIMALS)


def etherscan_get(params, retries=3):
    params["chainid"] = "1"
    for _ in range(retries):
        params["apikey"] = get_key()
        try:
            r = requests.get(ETHERSCAN_BASE, params=params, timeout=20)
            d = r.json()
            if d.get("status") == "1":
                return d.get("result", [])
            if "rate limit" in str(d.get("result", "")).lower():
                time.sleep(0.5)
                continue
            return []
        except Exception as e:
            log.warning(f"Etherscan error: {e}")
            time.sleep(1)
    return []


def classify_transfer(from_addr, to_addr, value):
    """给 transfer 打标签和分类"""
    from_label = CEX_ADDRESSES.get(from_addr, None)
    to_label = CEX_ADDRESSES.get(to_addr, None)

    if from_addr == DISTRIBUTOR:
        return "claim", None, None
    if to_addr in CEX_ADDRESSES:
        return "sell_cex", None, f"cex:{CEX_ADDRESSES[to_addr]}"
    if from_addr in CEX_ADDRESSES:
        return "buy_cex", f"cex:{CEX_ADDRESSES[from_addr]}", None
    if from_addr.startswith("0x000000"):
        return "mint", "mint", None

    return "transfer", from_label, to_label


# ══════════════════════════════════════════════════════════
# 1. 采集 EDGE Transfers (增量)
# ══════════════════════════════════════════════════════════

def collect_transfers():
    log.info("=== 采集 EDGE Transfers ===")
    conn = get_db()
    cur = conn.cursor()

    # 获取上次同步的最大 block
    cur.execute("SELECT COALESCE(MAX(block_number), 0) FROM edge_transfers")
    last_block = cur.fetchone()[0]
    log.info(f"上次同步到 block: {last_block}")

    new_count = 0
    page = 1

    while page <= 200:
        txs = etherscan_get({
            "module": "account",
            "action": "tokentx",
            "contractaddress": EDGE_TOKEN,
            "startblock": str(last_block),
            "page": str(page),
            "offset": "100",
            "sort": "asc",
        })
        if not txs or not isinstance(txs, list):
            break

        rows = []
        for tx in txs:
            from_addr = tx.get("from", "").lower()
            to_addr = tx.get("to", "").lower()
            value = to_edge(tx.get("value", "0"))
            ts = int(tx.get("timeStamp", "0"))
            block = int(tx.get("blockNumber", "0"))
            tx_hash = tx.get("hash", "")
            log_idx = int(tx.get("logIndex", "0"))

            transfer_type, from_label, to_label = classify_transfer(from_addr, to_addr, value)

            rows.append((
                tx_hash, log_idx, block,
                datetime.fromtimestamp(ts, tz=timezone.utc),
                from_addr, to_addr, value,
                from_label, to_label, transfer_type,
            ))

        if rows:
            psycopg2.extras.execute_values(
                cur,
                """INSERT INTO edge_transfers
                   (tx_hash, log_index, block_number, timestamp, from_address, to_address,
                    value_edge, from_label, to_label, transfer_type)
                   VALUES %s
                   ON CONFLICT (tx_hash, log_index) DO NOTHING""",
                rows,
            )
            conn.commit()
            new_count += len(rows)

        if len(txs) < 100:
            break
        page += 1
        time.sleep(0.15)

    cur.close()
    conn.close()
    log.info(f"新增 {new_count} 笔 transfer")


# ══════════════════════════════════════════════════════════
# 2. 采集市场数据 (CoinGecko)
# ══════════════════════════════════════════════════════════

def collect_market_data():
    log.info("=== 采集市场数据 (CoinGecko Pro) ===")
    try:
        r = requests.get(
            f"{COINGECKO_BASE}/coins/{EDGE_CG_ID}",
            headers=COINGECKO_HEADERS,
            params={"localization": "false", "tickers": "false", "market_data": "true"},
            timeout=15,
        )
        if r.status_code != 200:
            log.warning(f"CoinGecko status {r.status_code}")
            return

        d = r.json()
        md = d.get("market_data", {})

        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO market_data
               (timestamp, price_usd, market_cap_usd, volume_24h_usd, circulating_supply, fdv_usd,
                high_24h_usd, low_24h_usd, price_change_24h_pct, price_change_7d_pct, ath_usd, atl_usd)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                datetime.now(timezone.utc),
                md.get("current_price", {}).get("usd"),
                md.get("market_cap", {}).get("usd"),
                md.get("total_volume", {}).get("usd"),
                md.get("circulating_supply"),
                md.get("fully_diluted_valuation", {}).get("usd"),
                md.get("high_24h", {}).get("usd"),
                md.get("low_24h", {}).get("usd"),
                md.get("price_change_percentage_24h"),
                md.get("price_change_percentage_7d"),
                md.get("ath", {}).get("usd"),
                md.get("atl", {}).get("usd"),
            ),
        )
        conn.commit()
        cur.close()
        conn.close()
        price = md.get("current_price", {}).get("usd", 0)
        chg = md.get("price_change_percentage_24h", 0) or 0
        log.info(f"市场数据: ${price:.4f} ({chg:+.2f}%)")
    except Exception as e:
        log.error(f"Market data error: {e}")


def collect_tickers():
    """采集各交易对的流动性数据 (spread, volume)"""
    log.info("=== 采集 Tickers ===")
    try:
        r = requests.get(
            f"{COINGECKO_BASE}/coins/{EDGE_CG_ID}/tickers",
            headers=COINGECKO_HEADERS,
            timeout=15,
        )
        if r.status_code != 200:
            log.warning(f"CoinGecko tickers status {r.status_code}")
            return

        tickers = r.json().get("tickers", [])
        if not tickers:
            return

        now = datetime.now(timezone.utc)
        conn = get_db()
        cur = conn.cursor()

        rows = []
        for t in tickers:
            rows.append((
                now,
                t.get("market", {}).get("name", ""),
                (t.get("base", "") or "")[:50],
                (t.get("target", "") or "")[:50],
                t.get("last", 0),
                t.get("converted_volume", {}).get("usd", 0),
                t.get("bid_ask_spread_percentage", 0),
                t.get("trust_score", ""),
            ))

        psycopg2.extras.execute_values(
            cur,
            """INSERT INTO market_tickers
               (timestamp, exchange, base, target, last_price, volume_usd, spread_pct, trust_score)
               VALUES %s""",
            rows,
        )
        conn.commit()
        cur.close()
        conn.close()
        total_vol = sum(r[5] for r in rows)
        log.info(f"Tickers: {len(rows)} 对, 总量 ${total_vol:,.0f}")
    except Exception as e:
        log.error(f"Tickers error: {e}")


def collect_price_history():
    """拉取 CoinGecko market_chart 补充价格历史"""
    log.info("=== 采集价格历史 ===")
    try:
        r = requests.get(
            f"{COINGECKO_BASE}/coins/{EDGE_CG_ID}/market_chart",
            headers=COINGECKO_HEADERS,
            params={"vs_currency": "usd", "days": "max"},
            timeout=15,
        )
        if r.status_code != 200:
            log.warning(f"CoinGecko market_chart status {r.status_code}")
            return

        data = r.json()
        prices = data.get("prices", [])
        volumes = data.get("total_volumes", [])
        mcaps = data.get("market_caps", [])

        if not prices:
            return

        # 合并 prices, volumes, mcaps by timestamp
        vol_map = {v[0]: v[1] for v in volumes} if volumes else {}
        mcap_map = {m[0]: m[1] for m in mcaps} if mcaps else {}

        conn = get_db()
        cur = conn.cursor()

        # B5 fix: 检查已有的最新时间戳, 只插入新数据
        cur.execute("SELECT EXTRACT(EPOCH FROM MAX(timestamp)) * 1000 FROM price_history")
        last_ts_ms = cur.fetchone()[0] or 0

        rows = []
        for ts_ms, price in prices:
            if ts_ms <= last_ts_ms:
                continue
            ts = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
            vol = vol_map.get(ts_ms, 0)
            mcap = mcap_map.get(ts_ms, 0)
            rows.append((ts, price, vol, mcap))

        if not rows:
            log.info("价格历史: 无新数据")
            cur.close()
            conn.close()
            return

        psycopg2.extras.execute_values(
            cur,
            """INSERT INTO price_history (timestamp, price_usd, volume_usd, market_cap_usd)
               VALUES %s
               ON CONFLICT (timestamp) DO NOTHING""",
            rows,
        )
        conn.commit()
        cur.close()
        conn.close()
        log.info(f"价格历史: +{len(rows)} 新数据点")
    except Exception as e:
        log.error(f"Price history error: {e}")


# ══════════════════════════════════════════════════════════
# 3. CEX 流入流出汇总
# ══════════════════════════════════════════════════════════

def collect_cex_flows():
    log.info("=== 汇总 CEX 流入流出 ===")
    try:
        conn = get_db()
        cur = conn.cursor()

        cur.execute("""
            INSERT INTO cex_flows (timestamp, cex_name, inflow_edge, outflow_edge, net_flow_edge, inflow_count, outflow_count)
            SELECT
                date_trunc('hour', timestamp) AS ts,
                COALESCE(to_label, from_label) AS cex,
                SUM(CASE WHEN transfer_type = 'sell_cex' THEN value_edge ELSE 0 END),
                SUM(CASE WHEN transfer_type = 'buy_cex' THEN value_edge ELSE 0 END),
                SUM(CASE WHEN transfer_type = 'sell_cex' THEN value_edge ELSE 0 END)
                - SUM(CASE WHEN transfer_type = 'buy_cex' THEN value_edge ELSE 0 END),
                SUM(CASE WHEN transfer_type = 'sell_cex' THEN 1 ELSE 0 END)::int,
                SUM(CASE WHEN transfer_type = 'buy_cex' THEN 1 ELSE 0 END)::int
            FROM edge_transfers
            WHERE transfer_type IN ('sell_cex', 'buy_cex')
              AND (to_label IS NOT NULL OR from_label IS NOT NULL)
            GROUP BY 1, 2
            ON CONFLICT (timestamp, cex_name) DO UPDATE SET
                inflow_edge = EXCLUDED.inflow_edge,
                outflow_edge = EXCLUDED.outflow_edge,
                net_flow_edge = EXCLUDED.net_flow_edge,
                inflow_count = EXCLUDED.inflow_count,
                outflow_count = EXCLUDED.outflow_count
        """)
        conn.commit()
        cur.close()
        conn.close()
        log.info("CEX flows 汇总完成")
    except Exception as e:
        log.error(f"CEX flows error: {e}")


# ══════════════════════════════════════════════════════════
# 4. 鲸鱼标签自动更新
# ══════════════════════════════════════════════════════════

def update_whale_labels():
    """从 transfers 重建持仓, 更新 whale_labels 表中余额 >100K 的地址"""
    log.info("=== 更新鲸鱼标签 ===")
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            WITH balances AS (
                SELECT addr, SUM(amount) AS balance FROM (
                    SELECT to_address AS addr, value_edge AS amount FROM edge_transfers
                    UNION ALL
                    SELECT from_address AS addr, -value_edge AS amount FROM edge_transfers
                ) t
                GROUP BY addr
                HAVING SUM(amount) > 100000
            )
            INSERT INTO whale_labels (address, label, category, balance_edge, updated_at)
            SELECT b.addr, 'Whale (auto)', 'whale', b.balance, NOW()
            FROM balances b
            WHERE b.addr != '0x0000000000000000000000000000000000000000'
            ON CONFLICT (address) DO UPDATE SET
                balance_edge = EXCLUDED.balance_edge,
                updated_at = NOW()
        """)
        conn.commit()

        cur.execute("SELECT COUNT(*) FROM whale_labels")
        count = cur.fetchone()[0]
        cur.close()
        conn.close()
        log.info(f"鲸鱼标签: {count} 个地址")
    except Exception as e:
        log.error(f"Whale labels error: {e}")


# ══════════════════════════════════════════════════════════
# 主循环
# ══════════════════════════════════════════════════════════

def initial_load():
    """首次启动: 全量加载"""
    log.info("========== 初始全量加载 ==========")
    collect_market_data()
    collect_tickers()
    collect_price_history()
    collect_transfers()
    collect_cex_flows()
    update_whale_labels()
    log.info("========== 初始加载完成 ==========")


def main():
    log.info("EDGE Monitor Collector 启动")

    # 等 DB ready
    for i in range(30):
        try:
            conn = get_db()
            conn.close()
            break
        except Exception:
            log.info(f"等待数据库... ({i+1}/30)")
            time.sleep(2)

    # 首次全量加载
    initial_load()

    # 定时任务
    def collect_transfers_then_flows():
        """B1 fix: cex_flows 必须在 transfers 之后运行, 保证数据一致"""
        collect_transfers()
        collect_cex_flows()

    schedule.every(5).minutes.do(collect_transfers_then_flows)
    schedule.every(5).minutes.do(collect_market_data)
    schedule.every(10).minutes.do(collect_tickers)
    schedule.every(30).minutes.do(update_whale_labels)
    schedule.every(1).hours.do(collect_price_history)

    log.info("定时任务已启动: transfers+cex_flows/market 5min, tickers 10min, whales 30min, price_history 1h")

    while True:
        schedule.run_pending()
        time.sleep(10)


if __name__ == "__main__":
    main()
