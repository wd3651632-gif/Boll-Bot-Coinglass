"""
Configuration for the Bollinger Upper-Band Alert Bot (Coinglass-only).

All secrets come from environment variables (.env locally, Railway service
variables in production). All tunables live here so the rest of the codebase
stays clean.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Secrets (loaded from env)
# ---------------------------------------------------------------------------
COINGLASS_API_KEY: str | None = os.getenv("COINGLASS_API_KEY")
TELEGRAM_BOT_TOKEN: str | None = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID: str | None = os.getenv("TELEGRAM_CHAT_ID")

# ---------------------------------------------------------------------------
# Coinglass API
# ---------------------------------------------------------------------------
COINGLASS_BASE_URL: str = "https://open-api-v4.coinglass.com"

# Coinglass `coins-markets` returns coin tickers (BTC, ETH, ...). Price OHLC
# however needs a pair on a specific exchange (BTCUSDT on Binance, etc.).
# All requests go through Coinglass — no direct exchange APIs are contacted.
# Comma-separated, tried in order until one returns data for that coin.
PRICE_EXCHANGES: list[str] = [
    e.strip() for e in os.getenv("PRICE_EXCHANGES", "Binance").split(",") if e.strip()
]
PRICE_QUOTE: str = os.getenv("PRICE_QUOTE", "USDT")  # pair format: <COIN>USDT

# ---------------------------------------------------------------------------
# Universe
# ---------------------------------------------------------------------------
TOP_N: int = 100  # top-N coins by USD open interest

# ---------------------------------------------------------------------------
# Klines / Bollinger Bands
# ---------------------------------------------------------------------------
KLINE_INTERVAL: str = "1h"
KLINE_LIMIT: int = 100      # need >= BB_LENGTH+1; 100 is plenty
BB_LENGTH: int = 20
BB_STD: float = 2.0

# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------
SCAN_INTERVAL_SECONDS: int = 120     # check every 2 minutes
COOLDOWN_SECONDS: int = 3600         # 1h cooldown per symbol after alert

HTTP_TIMEOUT_SECONDS: int = 15

# Throttle between Coinglass requests. Tune to your plan's rate limit:
#   Hobbyist  (30 req/min)  -> ~2.0s   (a 100-coin cycle won't fit in 120s)
#   Startup   (80 req/min)  -> ~0.8s   (recommended default)
#   Standard  (300 req/min) -> ~0.25s
#   Professional+           -> ~0.1s
REQUEST_THROTTLE_SECONDS: float = float(os.getenv("REQUEST_THROTTLE_SECONDS", "0.8"))


def validate() -> None:
    """Fail fast at startup if required env vars are missing."""
    missing = [
        name for name, val in {
            "COINGLASS_API_KEY": COINGLASS_API_KEY,
            "TELEGRAM_BOT_TOKEN": TELEGRAM_BOT_TOKEN,
            "TELEGRAM_CHAT_ID": TELEGRAM_CHAT_ID,
        }.items() if not val
    ]
    if missing:
        raise EnvironmentError(
            f"Missing required environment variables: {', '.join(missing)}. "
            "Set them in Railway service variables (or in a local .env)."
        )
