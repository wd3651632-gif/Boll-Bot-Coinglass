"""
Coinglass Open API v4 client.

Wraps the two endpoints the bot needs:
    - GET /api/futures/coins-markets   (top-N ranking by open_interest_usd)
    - GET /api/futures/price/history   (1H OHLC candles for BB calculation)

Authentication is via the `CG-API-KEY` request header. Coinglass envelopes
every response as `{"code": "0", "msg": "success", "data": [...]}`; non-zero
`code` is treated as a request-level error and raised as `CoinglassError`.

This client is the *only* place in the project that talks to a market-data
provider. There are no Binance / Bybit / OKX direct calls anywhere.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import pandas as pd
import requests

from config import (
    COINGLASS_API_KEY,
    COINGLASS_BASE_URL,
    HTTP_TIMEOUT_SECONDS,
    REQUEST_THROTTLE_SECONDS,
)

logger = logging.getLogger(__name__)


class CoinglassError(RuntimeError):
    """Raised when Coinglass returns a non-success envelope."""


class CoinglassClient:
    def __init__(
        self,
        api_key: str | None = COINGLASS_API_KEY,
        base_url: str = COINGLASS_BASE_URL,
        throttle: float = REQUEST_THROTTLE_SECONDS,
        timeout: int = HTTP_TIMEOUT_SECONDS,
    ) -> None:
        self.api_key = api_key or ""
        self.base_url = base_url
        self.throttle = throttle
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "CG-API-KEY": self.api_key,
            "Accept": "application/json",
            "User-Agent": "BollingerAlertBot/2.0 (+coinglass)",
        })

    # ------------------------------------------------------------------ #
    # Internal
    # ------------------------------------------------------------------ #
    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}{path}"
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
        finally:
            # Throttle even on failure so we don't hammer during outages.
            time.sleep(self.throttle)

        # Polite handling of rate limiting.
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", "5"))
            logger.warning("Coinglass rate-limit (429). Sleeping %ss.", retry_after)
            time.sleep(retry_after)

        resp.raise_for_status()
        body = resp.json()

        # Coinglass success code is the string "0".
        code = str(body.get("code"))
        if code != "0":
            raise CoinglassError(
                f"{path} returned code={code} msg={body.get('msg')!r}"
            )
        return body.get("data")

    # ------------------------------------------------------------------ #
    # Public endpoints
    # ------------------------------------------------------------------ #
    def get_coins_markets(self) -> list[dict]:
        """Aggregated futures metrics for every supported coin.

        Each row includes: `symbol`, `current_price`, `open_interest_usd`,
        plus volumes, funding-rate aggregates, etc. We only consume the
        first three.
        """
        return self._get("/api/futures/coins-markets") or []

    def get_price_history(
        self,
        exchange: str,
        symbol: str,
        interval: str = "1h",
        limit: int = 100,
    ) -> pd.DataFrame:
        """OHLC price candles for a futures pair on a given exchange.

        `symbol` must be a pair (e.g. "BTCUSDT"), not a coin ticker.
        Returns an empty DataFrame if Coinglass returns no data (e.g. the
        coin doesn't have a perp on that exchange).
        """
        data = self._get("/api/futures/price/history", {
            "exchange": exchange,
            "symbol": symbol,
            "interval": interval,
            "limit": limit,
        }) or []

        if not data:
            return pd.DataFrame()

        df = pd.DataFrame(data)

        # OHLC come back as strings; coerce to numeric.
        for c in ("open", "high", "low", "close", "volume_usd"):
            if c in df.columns:
                df[c] = pd.to_numeric(df[c], errors="coerce")

        # `time` is open-time in milliseconds.
        if "time" in df.columns:
            df["time"] = pd.to_numeric(df["time"], errors="coerce")
            df["open_time"] = pd.to_datetime(df["time"], unit="ms", utc=True)
            df = df.sort_values("open_time").reset_index(drop=True)

        return df
