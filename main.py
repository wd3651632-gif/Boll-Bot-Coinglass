"""
Bollinger Upper-Band Alert Bot (Coinglass-only).

Every 2 minutes:
    1. Fetch top-100 futures coins by USD open interest from Coinglass.
    2. For each coin, fetch 1H OHLC via Coinglass (Binance pair by default).
    3. If `current_price > current 1H upper Bollinger band`, send a Telegram
       alert immediately and put that coin on a 1-hour cooldown.

Design rules:
    - One bad coin must never crash the loop.
    - Coinglass-level errors fall through to the next 2-minute cycle.
    - SIGINT / SIGTERM exit cleanly within ~1 second.
"""

from __future__ import annotations

import logging
import signal
import sys
import time

import config
from alert_cache import AlertCooldown
from coinglass_client import CoinglassClient
from scanner import scan_coin, select_top_oi_universe
from telegram_client import TelegramClient


# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


# --------------------------------------------------------------------------- #
# Graceful shutdown
# --------------------------------------------------------------------------- #
_running = True


def _handle_signal(signum, _frame) -> None:
    global _running
    logging.getLogger("main").info("Received signal %s, shutting down...", signum)
    _running = False


# --------------------------------------------------------------------------- #
# Main loop
# --------------------------------------------------------------------------- #
def main() -> None:
    setup_logging()
    log = logging.getLogger("main")
    config.validate()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    coinglass = CoinglassClient()
    telegram = TelegramClient(config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID)
    cooldown = AlertCooldown()

    telegram.send_message("✅ Bollinger Alert Bot started (Coinglass).")
    log.info(
        "Bot started. Scanning every %ds | top %d by OI | %dm BB(%d, %.1f).",
        config.SCAN_INTERVAL_SECONDS,
        config.TOP_N,
        60,  # interval display
        config.BB_LENGTH,
        config.BB_STD,
    )

    while _running:
        cycle_start = time.time()
        alerts_sent = 0

        try:
            universe = select_top_oi_universe(coinglass, top_n=config.TOP_N)
            if universe:
                top_preview = ", ".join(c["symbol"] for c in universe[:5])
                log.info(
                    "Universe: %d coins. Top by OI: %s ...",
                    len(universe), top_preview,
                )
            else:
                log.warning("Universe came back empty; will retry next cycle.")

            for coin in universe:
                if not _running:
                    break
                try:
                    if scan_coin(coinglass, telegram, cooldown, coin):
                        alerts_sent += 1
                except Exception as e:
                    # One coin must never kill the whole loop.
                    log.warning("Error scanning %s: %s", coin.get("symbol"), e)

        except Exception as e:
            # Coinglass-level outage / parsing error: log and try again next cycle.
            log.exception("Cycle error: %s", e)

        elapsed = time.time() - cycle_start
        log.info(
            "Cycle done in %.1fs. Alerts sent: %d. Symbols on cooldown: %d.",
            elapsed, alerts_sent, len(cooldown),
        )

        sleep_for = max(0.0, config.SCAN_INTERVAL_SECONDS - elapsed)
        if sleep_for == 0.0:
            log.warning(
                "Cycle took %.1fs (>= scan interval %ds). Consider raising "
                "REQUEST_THROTTLE_SECONDS, lowering TOP_N, or upgrading your "
                "Coinglass plan.",
                elapsed, config.SCAN_INTERVAL_SECONDS,
            )
        else:
            log.info("Sleeping %.1fs.", sleep_for)

        end_at = time.time() + sleep_for
        while _running and time.time() < end_at:
            time.sleep(1)

    log.info("Bot stopped cleanly.")


if __name__ == "__main__":
    main()
