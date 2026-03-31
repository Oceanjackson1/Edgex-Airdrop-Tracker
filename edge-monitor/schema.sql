-- EDGE Monitor Schema
-- 独立数据库: edge_monitor

-- Metabase 需要自己的 app DB
CREATE DATABASE metabase_appdb OWNER edge_monitor;

-- 1. EDGE Token Transfers (核心表)
CREATE TABLE edge_transfers (
    id SERIAL PRIMARY KEY,
    tx_hash VARCHAR(66) NOT NULL,
    log_index INT DEFAULT 0,
    block_number BIGINT,
    timestamp TIMESTAMPTZ NOT NULL,
    from_address VARCHAR(42) NOT NULL,
    to_address VARCHAR(42) NOT NULL,
    value_edge NUMERIC(28,8) NOT NULL,
    from_label VARCHAR(50),
    to_label VARCHAR(50),
    transfer_type VARCHAR(20),
    UNIQUE(tx_hash, log_index)
);

CREATE INDEX idx_transfers_ts ON edge_transfers(timestamp);
CREATE INDEX idx_transfers_from ON edge_transfers(from_address);
CREATE INDEX idx_transfers_to ON edge_transfers(to_address);
CREATE INDEX idx_transfers_type ON edge_transfers(transfer_type);

-- 2. Holder 快照
CREATE TABLE edge_holder_snapshots (
    id SERIAL PRIMARY KEY,
    snapshot_time TIMESTAMPTZ NOT NULL,
    address VARCHAR(42) NOT NULL,
    balance_edge NUMERIC(28,8),
    label VARCHAR(50),
    category VARCHAR(20),
    UNIQUE(snapshot_time, address)
);

CREATE INDEX idx_holders_time ON edge_holder_snapshots(snapshot_time);
CREATE INDEX idx_holders_cat ON edge_holder_snapshots(category);

-- 3. CEX 流入流出 (小时级)
CREATE TABLE cex_flows (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMPTZ NOT NULL,
    cex_name VARCHAR(30) NOT NULL,
    inflow_edge NUMERIC(28,8) DEFAULT 0,
    outflow_edge NUMERIC(28,8) DEFAULT 0,
    net_flow_edge NUMERIC(28,8) DEFAULT 0,
    inflow_count INT DEFAULT 0,
    outflow_count INT DEFAULT 0,
    UNIQUE(timestamp, cex_name)
);

-- 4. 手续费日数据 (DefiLlama)
CREATE TABLE fees_daily (
    id SERIAL PRIMARY KEY,
    date DATE NOT NULL UNIQUE,
    daily_fee_usd NUMERIC(18,2),
    cumulative_fee_usd NUMERIC(18,2)
);

-- 5. TVL 日数据
CREATE TABLE tvl_daily (
    id SERIAL PRIMARY KEY,
    date DATE NOT NULL UNIQUE,
    tvl_usd NUMERIC(18,2)
);

-- 6. 市场数据 (5min 采集)
CREATE TABLE market_data (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMPTZ NOT NULL,
    price_usd NUMERIC(18,8),
    market_cap_usd NUMERIC(18,2),
    volume_24h_usd NUMERIC(18,2),
    circulating_supply NUMERIC(28,2),
    fdv_usd NUMERIC(18,2)
);

CREATE INDEX idx_market_ts ON market_data(timestamp);

-- 7. 采集状态 (记录上次同步位置)
CREATE TABLE sync_state (
    key VARCHAR(50) PRIMARY KEY,
    value TEXT,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

INSERT INTO sync_state (key, value) VALUES
    ('last_block', '0'),
    ('last_transfer_page', '1'),
    ('last_fee_date', '2025-01-01');

-- ═══════════════════════════════════════════
-- 视图 (Metabase 直接用)
-- ═══════════════════════════════════════════

-- 空投 claim 进度
CREATE VIEW v_airdrop_progress AS
SELECT
    COUNT(DISTINCT to_address) AS total_claimers,
    SUM(value_edge) AS total_claimed,
    292000000 AS airdrop_pool,
    ROUND(SUM(value_edge) / 292000000 * 100, 4) AS claim_pct
FROM edge_transfers
WHERE transfer_type = 'claim';

-- 每小时 claim 量
CREATE VIEW v_hourly_claims AS
SELECT
    date_trunc('hour', timestamp) AS hour,
    COUNT(*) AS tx_count,
    COUNT(DISTINCT to_address) AS unique_claimers,
    SUM(value_edge) AS claimed_edge
FROM edge_transfers
WHERE transfer_type = 'claim'
GROUP BY 1 ORDER BY 1;

-- claim 金额分布
CREATE VIEW v_claim_distribution AS
SELECT
    CASE
        WHEN value_edge < 10 THEN '<10'
        WHEN value_edge < 100 THEN '10-100'
        WHEN value_edge < 1000 THEN '100-1K'
        WHEN value_edge < 10000 THEN '1K-10K'
        WHEN value_edge < 100000 THEN '10K-100K'
        ELSE '>100K'
    END AS bracket,
    COUNT(*) AS claimers,
    SUM(value_edge) AS total_edge,
    ROUND(AVG(value_edge), 2) AS avg_edge
FROM edge_transfers
WHERE transfer_type = 'claim'
GROUP BY 1
ORDER BY MIN(value_edge);

-- CEX 净流入 (按小时)
CREATE VIEW v_cex_hourly_flow AS
SELECT
    date_trunc('hour', timestamp) AS hour,
    SUM(CASE WHEN transfer_type = 'sell_cex' THEN value_edge ELSE 0 END) AS cex_inflow,
    SUM(CASE WHEN from_label LIKE 'cex:%' THEN value_edge ELSE 0 END) AS cex_outflow,
    SUM(CASE WHEN transfer_type = 'sell_cex' THEN value_edge ELSE 0 END)
    - SUM(CASE WHEN from_label LIKE 'cex:%' THEN value_edge ELSE 0 END) AS net_inflow
FROM edge_transfers
GROUP BY 1 ORDER BY 1;

-- claim 后行为
CREATE VIEW v_claim_behavior AS
WITH claimers AS (
    SELECT DISTINCT to_address AS addr, SUM(value_edge) AS claimed
    FROM edge_transfers WHERE transfer_type = 'claim'
    GROUP BY to_address
),
claimer_sells AS (
    SELECT t.from_address AS addr,
           SUM(t.value_edge) AS sold,
           SUM(CASE WHEN t.transfer_type = 'sell_cex' THEN t.value_edge ELSE 0 END) AS sold_cex,
           SUM(CASE WHEN t.transfer_type = 'sell_dex' THEN t.value_edge ELSE 0 END) AS sold_dex
    FROM edge_transfers t
    JOIN claimers c ON t.from_address = c.addr
    WHERE t.transfer_type IN ('sell_cex', 'sell_dex', 'transfer')
    GROUP BY t.from_address
)
SELECT
    CASE
        WHEN s.sold IS NULL OR s.sold < c.claimed * 0.01 THEN 'HOLD'
        WHEN s.sold_cex > 0 THEN 'SELL_CEX'
        ELSE 'SELL_DEX'
    END AS behavior,
    COUNT(*) AS count,
    SUM(c.claimed) AS total_claimed
FROM claimers c
LEFT JOIN claimer_sells s ON c.addr = s.addr
GROUP BY 1;

-- 最新市场快照
CREATE VIEW v_latest_market AS
SELECT * FROM market_data ORDER BY timestamp DESC LIMIT 1;

-- P/F ratio
CREATE VIEW v_pf_ratio AS
SELECT
    m.market_cap_usd,
    m.fdv_usd,
    f.avg_fee_30d,
    f.avg_fee_30d * 365 AS annualized_fee,
    CASE WHEN f.avg_fee_30d > 0
        THEN ROUND(m.market_cap_usd / (f.avg_fee_30d * 365), 2)
        ELSE NULL END AS pf_mcap,
    CASE WHEN f.avg_fee_30d > 0
        THEN ROUND(m.fdv_usd / (f.avg_fee_30d * 365), 2)
        ELSE NULL END AS pf_fdv
FROM (SELECT market_cap_usd, fdv_usd FROM market_data ORDER BY timestamp DESC LIMIT 1) m,
     (SELECT AVG(daily_fee_usd) AS avg_fee_30d FROM fees_daily WHERE date >= CURRENT_DATE - 30) f;
