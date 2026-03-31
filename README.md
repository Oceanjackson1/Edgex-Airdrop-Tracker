# EDGE TGE 链上追踪系统

针对 [edgeX](https://pro.edgex.exchange) 永续合约 DEX 的 EDGE 代币 TGE (Token Generation Event) 构建的全栈链上监控系统。实时追踪空投分发、CEX 抛压、鲸鱼动态和市场数据。

## 系统架构

```
┌──────────────────────────────────┐
│         Metabase 看板             │  ← http://your-server:3000
│  4 模块 / 26 图表 / 18 SQL 视图  │
└────────────┬─────────────────────┘
             │
┌────────────▼─────────────────────┐
│        PostgreSQL 16              │  ← 7 张表 + 18 个分析视图
│      (Docker on GCP)             │
└────────────┬─────────────────────┘
             │
┌────────────▼─────────────────────┐
│       Collector (Python)          │  ← 定时采集
│  ┌─────────┬──────────┬────────┐ │
│  │Etherscan│CoinGecko │ Edgex  │ │
│  │  链上    │  Pro API  │ API   │ │
│  └─────────┴──────────┴────────┘ │
└──────────────────────────────────┘
```

## 看板模块

### 1. 空投 Claim 追踪
- Claim 进度 / 已 claim 人数 / 未 claim 量 (KPI)
- 累计 claim 曲线 (折线图)
- Claim 金额分布 (柱状图)
- Claim 后行为分析 — 含多跳 CEX 追踪 (饼图)
- Top 20 Claimers (表格)

### 2. 抛压监控
- CEX 总流入量 / 抛压转化率 (KPI)
- CEX 流入按小时 (柱状图)
- CEX 流入 Top 发送者 (表格)
- 大额转账 >50K EDGE (表格)

### 3. 市场 & 流动性
- 价格 / 24h 涨跌 / 市值 / FDV / 波动率 / P/F Ratio (6 个 KPI)
- EDGE 价格走势 (折线图)
- DEX 各池交易量 & Spread 趋势

### 4. 鲸鱼 & 持仓
- 持仓集中度 Top10/20/50 (表格)
- 持仓分布 协议/CEX/散户/大户 (饼图)
- 鲸鱼大额转账 & 标签列表

## 链上发现

### 空投分发机制
EDGE 空投通过智能合约 `0x12f2375dc8...` 分发。用户在 edgex 平台点击 "领取空投" 后，调用合约的 claim 函数，合约验证资格后执行 ERC-20 transfer。

```
资金链路:
  Mint → 主金库 0x25e3ee → 中转 0x4c11a1 → 分发合约 0x12f237 → 用户钱包
```

### 空投数据 (TGE 当天)
| 指标 | 值 |
|------|-----|
| 代币合约 | `0xb0076de78dc50581770bba1d211ddc0ad4f2a241` |
| 分发合约 | `0x12f2375dc85aaf8b76e8c9411855915ca25dffad` |
| 空投池 | 292,000,000 EDGE (29.2%) |
| 已 Claim | ~211M EDGE / 32,000+ 地址 |
| Claim 后持有 | ~50% |
| CEX 卖出 | 主要流入 Bybit 和 Gate.io |

## 项目结构

```
├── 本地分析脚本
│   ├── config.example.py         # 配置模板 (需复制为 config.py)
│   ├── api_client.py             # Edgex REST API 封装
│   ├── ws_client.py              # Edgex WebSocket 客户端
│   ├── monitor.py                # 订单簿 REST 定时轮询
│   ├── realtime_monitor.py       # WebSocket 实时监控
│   ├── onchain_tracker.py        # 链上追踪 (Etherscan)
│   ├── fee_revenue_analyzer.py   # DefiLlama 手续费分析
│   ├── health_report.py          # 综合健康度报告
│   └── analyzer.py               # 数据可视化
│
├── 云端部署 (Docker)
│   └── edge-monitor/
│       ├── docker-compose.yml    # PostgreSQL + Collector + Metabase
│       ├── schema.sql            # 数据库 schema (7 表 + 18 视图)
│       └── collector/
│           ├── Dockerfile
│           ├── collector.example.py  # 采集脚本模板
│           └── requirements.txt
│
└── requirements.txt              # 本地脚本依赖
```

## 快速开始

### 本地分析 (无需 Docker)

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置
cp config.example.py config.py
# 编辑 config.py 填入 Etherscan API key

# 3. 运行链上分析
python onchain_tracker.py              # 完整链上分析
python onchain_tracker.py --holders    # 持仓分布
python onchain_tracker.py --cex-flow   # CEX 流入流出

# 4. 运行健康度报告
python health_report.py

# 5. 订单簿监控
python monitor.py                      # REST 轮询
python realtime_monitor.py             # WebSocket 实时
```

### 云端部署 (Docker + Metabase)

```bash
# 1. 配置
cd edge-monitor/collector
cp collector.example.py collector.py
# 编辑 collector.py 填入 API keys

# 2. 启动
cd edge-monitor
docker compose up -d

# 3. 访问 Metabase
open http://localhost:3000
# 添加数据源: PostgreSQL, host=edge-db, port=5432, db=edge_monitor
```

## 数据采集频率

| 数据 | 来源 | 频率 |
|------|------|------|
| 链上 Transfers | Etherscan API | 每 5 分钟 |
| CEX 流入流出 | 链上聚合 | 每 5 分钟 (跟随 Transfers) |
| 市场数据 | CoinGecko Pro | 每 5 分钟 |
| DEX Tickers | CoinGecko Pro | 每 10 分钟 |
| 鲸鱼标签 | 链上计算 | 每 30 分钟 |
| 价格历史 | CoinGecko Pro | 每 1 小时 |

## 数据库 Schema

### 核心表
- `edge_transfers` — 所有 EDGE 代币链上转账 (含分类标签)
- `market_data` — 5 分钟粒度市场数据 (价格/市值/FDV/涨跌)
- `market_tickers` — 各 DEX 交易对的量和 spread
- `price_history` — 价格时间序列
- `cex_flows` — CEX 小时级流入流出
- `whale_labels` — 自动标注的鲸鱼/协议/CEX 地址

### Transfer 分类逻辑
| 类型 | 规则 | 含义 |
|------|------|------|
| `claim` | from = 分发合约 | 用户领取空投 |
| `sell_cex` | to = CEX 热钱包 | 转入交易所 (潜在卖出) |
| `buy_cex` | from = CEX 热钱包 | 从交易所转出 (潜在买入) |
| `mint` | from = 0x000... | 代币铸造 |
| `transfer` | 其他 | 普通转账 |

### 关键视图 (Metabase 直接查询)
- `v_airdrop_progress` — 空投 claim 进度
- `v_claim_behavior_deep` — claim 后行为 (含多跳 CEX 追踪)
- `v_claim_distribution` — claim 金额分布
- `v_sell_pressure_hourly` — 每小时抛压
- `v_holder_concentration` — 持仓集中度
- `v_whale_movements` — 鲸鱼大额转账
- `v_pf_ratio` — P/F 估值指标
- 共 18 个视图

## 依赖

- Python 3.10+
- Docker & Docker Compose (云端部署)
- Etherscan API Key (免费)
- CoinGecko Pro API Key (可选, 增强市场数据)

## 相关链接

- [edgeX 官网](https://pro.edgex.exchange)
- [EDGE 代币合约](https://etherscan.io/token/0xb0076de78dc50581770bba1d211ddc0ad4f2a241)
- [空投分发合约](https://etherscan.io/address/0x12f2375dc85aaf8b76e8c9411855915ca25dffad)
- [edgeX API 文档](https://edgex-1.gitbook.io/edgeX-documentation/api)
