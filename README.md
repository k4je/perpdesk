# Perp Desk

**A self-hosted Hyperliquid control panel, quantitative TA & L2 liquidity engine, trade journal, and Streamable HTTP MCP server built to pair a home server with Grok Bot.**

Perp Desk turns a lightweight home server (such as a Raspberry Pi 4 running Docker) into the deterministic brain and live control plane for perpetual futures trading—while letting **Grok Bot** focus exclusively on what it does best: scanning X/social signals, performing AI technical analysis on clean structured briefs, and surfacing high-conviction trade ideas in chat.

**Zero external Python dependencies · Zero paid market-data APIs · Zero private keys · Read-only execution boundary** (you always approve and place every order yourself).

---

## Why Pair a Self-Hosted Home Server with Grok Bot?

Running an AI trading assistant purely inside a cloud chat bot quickly runs into four walls: **high token/usage burn**, **hallucinated chart math**, **stale markdown rule files**, and **useless raw-JSON trade journals**.

Splitting the workload between a **self-hosted home server** and **Grok Bot** over **MCP (Model Context Protocol)** solves all four:

### 1. Play to Each System's Actual Superpower
- **Grok Bot** is great at reading real-time X posts, interpreting nuanced or casual trader calls (*"going long BTC here"*), and synthesizing human theses with technical chart structure.
- **Your Home Server (Raspberry Pi + Python + SQLite)** is great at running 24/7 deterministic math, polling free exchange APIs every 15 minutes, maintaining clean persistent state, and serving an instant browser dashboard—for **$0/month and 0 LLM tokens**.

### 2. Slash Grok Usage by ~80% While Upgrading Trade Quality
- Instead of paying an LLM to parse 200 raw OHLCV JSON candles, crawl 4 Hyperliquid wallets every hour, or re-read a growing 60-trade journal file on every run, your home server pre-computes everything in milliseconds.
- When Grok spots a real directional lead on X, it calls one MCP tool (`get_chart_and_liquidity`) and receives a compact **Chart & Liquidity Brief** (1D/4H/1H trend, EMAs, RSI, ATR, swing highs/lows, BTC regime, live L2 order book depth/walls, Open Interest deltas, cross-venue funding, and `maxLeverage`).
- Grok spends its intelligence strictly on **evaluating the thesis + chart structure**, then calls `calculate_trade_ticket` so Python computes exact `1R` position sizing, slippage, funding drag, and open-risk checks deterministically.

### 3. Live Editable Control Panel (No More Prompt/Markdown Churn)
- Tweaking an AI bot by rewriting long markdown prompts every week is slow and error-prone.
- With Perp Desk hosted on your LAN/Tailnet, you open a clean browser dashboard to:
  - **Add, remove, mute, or drag-reorder X accounts** and assign each to **`Market`**, **`Technical Setups`**, or **`Macro Analysis`**.
  - **Add/remove tracked Hyperliquid wallets** (confirmed vs. unconfirmed).
  - **Maintain a directional Token Tier List** (*Top Favorites / Long Bias*, *Neutral*, *Least Favorite / Short Candidates*) without artificially locking yourself out of any ticker.
  - **Adjust Risk, Liquidity Gate, and Tilt Guardrails live** (`%` risk per trade, max open positions, scaled starter + add-lower tranches, max spread bps, min ±1% depth).
- Because Grok pulls `get_scan_config` at the start of every scan, **every change in the UI takes effect immediately on the next scan**—zero prompt editing required.

### 4. Free Pro-Grade Liquidity & Open Interest Microstructure ($0/Month)
- Hyperliquid's public Info API (`https://api.hyperliquid.xyz/info`) is free and unauthenticated across main crypto perps and HIP-3 dexes (`xyz:`, `io:`).
- Perp Desk pulls live **L2 order books (`l2Book`)** to measure spread (bps), ±1%/±2% depth, bid/ask imbalance, estimated slippage for your actual order size, and major resting bid/ask walls.
- Because your Raspberry Pi runs 24/7, a built-in background scheduler snapshots **Open Interest every 15 minutes** into SQLite—building your own **free 4h & 24h OI delta history** (the crowding/flush signal paid terminals charge monthly subscriptions for) plus cross-venue funding comparisons (`predictedFundings`).

### 5. Real Trade Journal & Source Accountability
- Your home server automatically rolls raw Hyperliquid fills into **whole trades** (first open to fully flat, splitting flips, net P&L after fees, funding separated, and auto-flagging trades where you averaged down into a loss).
- Every X account is scored on the **actual P&L of trades taken**, alongside **P&L by Coin** and **P&L by Execution Tag** (`Followed Plan`, `Scaled Plan`, `Chased Loss`, `Oversized`, `Added Unplanned`, `Early Exit`, `Bad Call`)—so you can separate *signal quality* from *execution mistakes*.
- Because everything lives in a local SQLite database (`perpdesk.db`) you own, you can inspect it anytime from the Web UI, back it up encrypted to a NAS, or analyze it with any local AI coding agent.

### 6. Read-Only, Hardened, Zero-Key Security Model
- **No trading keys:** Perp Desk uses read-only Hyperliquid Info endpoints only. It can never place, modify, or cancel orders.
- **Hardened container:** Runs as non-root UID `1000`, `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, `pids_limit: 128`, ~35 MB RAM.
- **Zero open router ports:** **Tailscale Funnel** exposes *only* the Bearer-authenticated `/mcp` and `/api/*` endpoints to Grok Bot. Any request arriving via public Funnel to `/` or `/ui/api/*` receives **`403 Forbidden`** (`Tailscale-Funnel-Request` middleware), keeping the interactive Control Panel strictly private to your home LAN and personal Tailnet.

---

## Architecture

```mermaid
flowchart LR
  subgraph local ["Private Home LAN / Tailnet"]
    User["Trader (Browser)"]
    UI["Perp Desk Web UI (5 Tabs)\n403 Forbidden on Public Funnel"]
  end

  subgraph grok ["Grok Bot (Phone / Desktop Chat)"]
    Grok["Grok AI\nX Scanner + AI Technical Analyst"]
  end

  subgraph pi ["Self-Hosted Home Server (Raspberry Pi / Docker)"]
    Funnel["Tailscale Funnel\n/mcp & /api/* + Bearer Token"]
    MCP["Streamable HTTP MCP Server (9 Tools)"]
    Engine["TA, L2 Liquidity, OI & 1R Sizing Engine"]
    Sched["Background Scheduler\n15m OI · 30m Sync · Live UI Push Webhooks · 3 AM Backup"]
    DB["SQLite WAL (/data/perpdesk.db)"]
    Funnel <--> MCP
    MCP <--> Engine
    Engine <--> DB
    Sched <--> DB
    UI <--> DB
  end

  HL["Hyperliquid Free Info API\n(main, xyz, io · candles, l2Book, OI, fills)"]

  User <--> UI
  User <--> Grok
  Grok <-->|"Native Remote MCP (Bearer)"| Funnel
  Sched -->|"Signed Push Webhooks (Scan & Journal)"| Grok
  Engine <--> HL
  Sched <--> HL
```

---

## Features

### 5-Tab Self-Hosted Web Dashboard
1. **Journal & Scoreboard:** Live whole-account valuation (`spot USDC + spot HYPE at mid`, excluding `MAX`), live open positions & stops/funding, X Account Scoreboard (sortable by personal priority rank or credited P&L), P&L by Coin, P&L by Execution Tag, and editable Closed Trades table.
2. **Signals & Live TA:** Surfaced signal log, natively polled tracked-wallet deltas, and an interactive **Live Candlestick Chart & L2 Order Book Scanner** (zero-CDN inline SVG chart with 1H/4H/1D switcher, EMA 20/50, Swing S/R levels, toggleable L2 Bid/Ask walls, and hover OHLC readouts) for any main/`xyz:`/`io:` ticker.
3. **X Accounts & Wallets:** Add, edit, mute, delete, and reorder X accounts across **`Market`**, **`Technical Setups`**, and **`Macro Analysis`**, plus manage tracked Hyperliquid wallets (`perp` and `stake`).
4. **Token Tier List:** Organize tokens into **Top Favorites (Long Bias)**, **Neutral**, and **Least Favorite (Short Candidates)**.
5. **Rules & Risk:** Live controls for `%` account risk sizing, optional max leverage cap (`0` = full Hyperliquid `maxLeverage` per coin), max open positions, **2-tranche scaled averaging** (`60/40` starter + add-lower staying inside total `1R` risk), chart-anchored TP1/TP2 defaults, 1h ATR stop floor, **Liquidity & Spread Gate**, off-hours `xyz:` warnings, tilt/cooldown notices, and **7-day dashboard-driven Push Schedule** (with **Push Scan Now** / **Push Journal Now** triggers — never talk to Grok about schedules again).

### 9 Native Streamable HTTP MCP Tools
| Tool | Purpose |
| :--- | :--- |
| `get_scan_config` | Live X accounts by category, Token Tier List, tracked wallets, rules, open risk, and halt/tilt status |
| `get_chart_and_liquidity` | Compact 1D/4H/1H TA brief + BTC regime + live L2 spread/depth/walls + OI 4h/24h delta + cross-venue funding + `maxLeverage` |
| `calculate_trade_ticket` | Verified `1R` position sizing (single or 2-tranche scaled), effective leverage vs HL `maxLeverage`, L2 slippage gate, funding drag, open-risk & tilt checks |
| `log_signal` | Record a surfaced or passed signal note to the dashboard |
| `get_wallet_alerts` | Retrieve opens/closes/flips/size changes detected natively on tracked Hyperliquid wallets |
| `get_live_book` | Whole account value, open positions across `main`/`xyz`/`io`, stops/TPs, daily funding, and resting entries |
| `sync_journal` | Roll newly closed Hyperliquid fills into whole trades (net P&L after fees, separate funding) |
| `tag_trade` | Assign source credit (single or multi-source `a + b`), category, execution tag, and takeaway from Grok chat |
| `get_scoreboard` | Totals, P&L by X account (trades taken), P&L by coin, and P&L by execution tag |

---

## Quick Start

Requires **Python 3.12+ (zero external runtime packages)** or **Docker**.

### 1. Configure Environment

```bash
cp .env.example .env

# Generate a strong Bearer token for /mcp and /api/*:
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Edit `.env` to set `PERPDESK_API_TOKEN` and (optionally) `PERPDESK_WALLET_ADDRESS` / `PERPDESK_WALLET_LABEL` (you can also set your wallet inside the **Rules & Risk** tab). Lock permissions:

```bash
chmod 600 .env
```

### 2. Run with Docker Compose (Recommended on Raspberry Pi)

> Note: `docker-compose.yml` attaches to an optional external `webproxy` network (for Nginx Proxy Manager). If you don't use an external `webproxy` network, remove the `networks:` block or create it once with `docker network create webproxy`.

```bash
mkdir -p data/backups
docker compose up -d --build
```

Or run bare-metal Python locally:

```bash
python3 -m perpdesk serve
```

Verify health:

```bash
curl http://127.0.0.1:8097/healthz
```

Open the private Control Panel on your LAN: `http://<your-server-ip>:8097`

### 3. Connect Tailscale Funnel & Grok Bot

See [docs/grok-bot-setup.md](docs/grok-bot-setup.md) for the full Tailscale Funnel setup (`:8443` or `:443`), security verification checks (`403` on public UI, `401` on unauthenticated `/mcp`), Connected App header setup, and the ready-to-paste Grok Bot cutover prompt.

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

CLI helpers (inside or outside Docker):

```bash
python3 -m perpdesk chart BTC --side long   # Live TA & L2 order book brief
python3 -m perpdesk oi                      # One-shot OI snapshot
python3 -m perpdesk sync                    # One-shot wallet & journal sync
python3 -m perpdesk backup                  # Online compressed SQLite backup
```

---

## Security Notes

- Never commit `.env` or anything inside `./data/`.
- `PERPDESK_BLOCK_UI_ON_FUNNEL=true` (default) enforces `403 Forbidden` on `/` and `/ui/api/*` whenever `Tailscale-Funnel-Request` is present.
- All `/mcp` and `/api/*` requests require `Authorization: Bearer <PERPDESK_API_TOKEN>` validated with constant-time `hmac.compare_digest`.
- Perp Desk is strictly read-only on Hyperliquid and never stores private keys or API trading secrets.

## License

[MIT](LICENSE)
