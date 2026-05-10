"""
Scanner: universe selection (top-N by USD OI) + per-coin Bollinger check.
"""

from __future__ import annotations

import logging

import pandas as pd

from alert_cache import AlertCooldown
from coinglass_client import CoinglassClient
from config import (
    BB_LENGTH,
    BB_STD,
    KLINE_INTERVAL,
    KLINE_LIMIT,
    PRICE_EXCHANGES,
    PRICE_QUOTE,
    TOP_N,
)
from indicators import is_above_upper_band
from telegram_client import TelegramClient

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Universe
# --------------------------------------------------------------------------- #
def select_top_oi_universe(
    client: CoinglassClient,
    top_n: int = TOP_N,
) -> list[dict]:
    """Top-N coins ranked by `open_interest_usd` from /api/futures/coins-markets.

    Returns a list of dicts with keys: symbol, current_price, open_interest_usd, rank.
    """
    rows = client.get_coins_markets()

    cleaned: list[dict] = []
    for r in rows:
        sym = r.get("symbol")
        oi = r.get("open_interest_usd")
        price = r.get("current_price")
        if not sym or oi is None or price is None:
            continue
        try:
            cleaned.append({
                "symbol": sym,
                "current_price": float(price),
                "open_interest_usd": float(oi),
            })
        except (TypeError, ValueError):
            continue

    cleaned.sort(key=lambda x: x["open_interest_usd"], reverse=True)
    top = cleaned[:top_n]
    for i, c in enumerate(top, start=1):
        c["rank"] = i
    return top


# --------------------------------------------------------------------------- #
# 1H closes via Coinglass (with exchange fallback)
# --------------------------------------------------------------------------- #
def _fetch_1h_closes(
    client: CoinglassClient,
    coin_symbol: str,
) -> pd.Series | None:
    """Try each configured exchange via Coinglass; return close series or None.

    All requests go through Coinglass. PRICE_EXCHANGES are *names* used by
    the Coinglass query — no direct exchange APIs are touched here.
    """
    pair = f"{coin_symbol}{PRICE_QUOTE}"
    for ex in PRICE_EXCHANGES:
        try:
            df = client.get_price_history(
                exchange=ex,
                symbol=pair,
                interval=KLINE_INTERVAL,
                limit=KLINE_LIMIT,
            )
        except Exception as e:
            logger.debug("price_history failed for %s on %s: %s", pair, ex, e)
            continue

        if df.empty or "close" not in df.columns or len(df) < BB_LENGTH:
            continue
        return df["close"]

    return None


# --------------------------------------------------------------------------- #
# Alert formatting
# --------------------------------------------------------------------------- #
def format_alert(symbol: str, price: float, upper: float, rank: int) -> str:
    return (
        "🚨 <b>Bollinger Upper Band Breakout</b>\n"
        f"Symbol: <b>{symbol}</b>\n"
        "Timeframe: 1H\n"
        f"Current Price: {price:.6g}\n"
        f"Upper Band: {upper:.6g}\n"
        f"Open Interest Rank: #{rank}\n\n"
        "Signal: Current price is above the 1H Bollinger upper band."
    )


# --------------------------------------------------------------------------- #
# Per-coin scan
# --------------------------------------------------------------------------- #
def scan_coin(
    client: CoinglassClient,
    telegram: TelegramClient,
    cooldown: AlertCooldown,
    coin: dict,
) -> bool:
    """Returns True if an alert was sent (and cooldown engaged), else False."""
    symbol = coin["symbol"]

    if cooldown.is_in_cooldown(symbol):
        logger.debug(
            "Skipping %s (cooldown %.0fs remaining).",
            symbol, cooldown.cooldown_remaining(symbol),
        )
        return False

    closes = _fetch_1h_closes(client, symbol)
    if closes is None:
        logger.debug("No 1H price data available for %s; skipping.", symbol)
        return False

    breakout = is_above_upper_band(
        closes,
        coin["current_price"],
        length=BB_LENGTH,
        std_mult=BB_STD,
    )
    if not breakout:
        return False

    msg = format_alert(symbol, breakout["price"], breakout["upper"], coin["rank"])
    logger.info(
        "ALERT %s | rank=#%d price=%.6g upper=%.6g",
        symbol, coin["rank"], breakout["price"], breakout["upper"],
    )

    if telegram.send_message(msg):
        cooldown.mark_alerted(symbol)
        return True

    logger.warning("Alert send failed for %s; cooldown not engaged.", symbol)
    return False
