# Bollinger Upper-Band Alert Bot (Coinglass-only)

A continuously-running Python bot that scans the **top 100 futures coins by
USD open interest** every **2 minutes** and sends a Telegram alert when
**current price > current 1H Bollinger upper band(20, 2)**. After alerting
on a coin, that coin is silenced for **1 hour**.

```
🚨 Bollinger Upper Band Breakout
Symbol: BTC
Timeframe: 1H
Current Price: 104250
Upper Band: 103980
Open Interest Rank: #1

Signal: Current price is above the 1H Bollinger upper band.
```

## Why Coinglass-only

This is a refactor of an earlier Binance-direct version. Binance Futures
endpoints return **HTTP 451** from Railway infrastructure, which broke the
old bot in production. Coinglass aggregates the same exchange data behind a
different domain (`open-api-v4.coinglass.com`) that Railway can reach.

There are **no direct calls** to Binance, Bybit, OKX or any other exchange
API anywhere in this codebase — `coinglass_client.py` is the only outbound
data-fetcher.

## How it works

1. **Universe** — `GET /api/futures/coins-markets` returns aggregated
   metrics per coin including `open_interest_usd`. The bot sorts descending
   and keeps the top 100.
2. **Price data** — for each coin in the universe, `GET /api/futures/price/history`
   is called with `exchange=Binance`, `symbol=<COIN>USDT`, `interval=1h`,
   `limit=100`. (Exchange names here are *Coinglass query parameters*,
   not direct exchange API calls.)
3. **Bollinger Bands** — middle = SMA(20) of closes, upper = SMA + 2·STD
   (population std, TradingView-compatible).
4. **Trigger** — `current_price > upper_band[-1]`. No close confirmation.
   No previous-candle check.
5. **Cooldown** — after alerting on a coin, that coin is suppressed for
   3600 seconds (in-memory dict).

## Project layout

```
bollinger_bot/
├── main.py              # Entry point, scan loop, signal handling
├── config.py            # Env loading + tunables
├── coinglass_client.py  # Coinglass v4 REST client (only network I/O)
├── telegram_client.py   # Telegram Bot API wrapper
├── indicators.py        # Bollinger Bands + breakout check
├── scanner.py           # Universe selection + per-coin scan
├── alert_cache.py       # 1-hour per-symbol cooldown
├── requirements.txt
├── Procfile             # Railway: worker: python main.py
├── .python-version      # 3.11
├── .env.example
└── README.md
```

## Local development

```bash
cd bollinger_bot
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                  # then fill in the three keys
python main.py
```

You should see the startup banner in Telegram:
`✅ Bollinger Alert Bot started (Coinglass).`

## Deploying to Railway

The bot is a long-running worker (no HTTP server, no port). Railway will
auto-detect it via `requirements.txt` (nixpacks) and run the command in
`Procfile`.

### 1. Push the project to a Git repo

```bash
git init
git add .
git commit -m "Coinglass-only Bollinger alert bot"
git remote add origin git@github.com:<you>/bollinger-bot.git
git push -u origin main
```

### 2. Create the Railway service

1. In the [Railway dashboard](https://railway.app/), click **New Project →
   Deploy from GitHub repo** and pick your repo.
2. Railway will detect Python from `requirements.txt` and build with
   nixpacks. `Procfile` tells it to run `python main.py` as a worker.

### 3. Set service variables

In your service → **Variables**, add:

| Variable | Value |
|---|---|
| `COINGLASS_API_KEY` | your Coinglass API key |
| `TELEGRAM_BOT_TOKEN` | from BotFather |
| `TELEGRAM_CHAT_ID` | the chat or channel ID |
| `REQUEST_THROTTLE_SECONDS` *(optional)* | match your Coinglass plan's rate limit (see below) |

Click **Deploy** and watch the **Deploy Logs**.

### 4. Verify

In Telegram you should receive `✅ Bollinger Alert Bot started (Coinglass).`
and in Railway logs you should see something like:

```
2026-05-09 13:00:00 [INFO] main: Bot started. Scanning every 120s ...
2026-05-09 13:00:42 [INFO] main: Universe: 100 coins. Top by OI: BTC, ETH, SOL, ...
2026-05-09 13:01:55 [INFO] main: Cycle done in 75.1s. Alerts sent: 3. ...
```

### Notes for Railway

- This service does **not** open a port, so do not enable a public
  domain or any health check that expects HTTP.
- If you don't use a `Procfile`, set the **Custom Start Command** in
  Railway service settings to `python main.py`.
- Set **Restart Policy** to **Always**. The bot exits cleanly on SIGTERM
  so deploys / restarts are graceful.

## Rate-limit tuning

Each scan cycle does ~101 Coinglass requests (1 universe + 100 price
histories). With the default throttle of 0.8s, a cycle takes ~80 seconds,
which fits inside the 120-second scan interval.

| Coinglass plan | Rate limit | Recommended `REQUEST_THROTTLE_SECONDS` |
|---|---|---|
| Hobbyist | 30/min | 2.0 (cycle won't fit; lower `TOP_N` or upgrade) |
| Startup | 80/min | **0.8** (default) |
| Standard | 300/min | 0.25 |
| Professional+ | higher | 0.1 |

If a cycle exceeds the scan interval the bot logs a warning and starts the
next cycle immediately (no sleep).

## What the bot does *not* do

Per spec, deliberately **omitted**:

- Heartbeat / keep-alive monitoring
- EMA, MACD, OI-surge, volume-spike or any other signal
- Funding-rate filters
- Multi-timeframe scanning
- Multi-exchange fan-out beyond what Coinglass already aggregates
- Direct Binance / Bybit / OKX API calls (everything routes through Coinglass)

## Troubleshooting

- **No alerts ever** — verify `COINGLASS_API_KEY` is valid and your plan
  includes `/api/futures/coins-markets` and `/api/futures/price/history`.
  Both are on the Hobbyist tier and above.
- **`code=4XXXX msg='...'` errors** — Coinglass returned a non-success
  envelope. Check the message; common causes are key invalid, IP blocked,
  or plan-tier endpoint restrictions.
- **`429` rate limit warnings** — increase `REQUEST_THROTTLE_SECONDS`.
- **Some top-100 coins consistently skipped** — they may not have a
  `<COIN>USDT` perp on Binance via Coinglass. Add fallbacks:
  `PRICE_EXCHANGES=Binance,Bybit` (still routed through Coinglass).
