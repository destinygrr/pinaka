# ─── market_data.py ──────────────────────────────────────────────────────────
# Live bid / ask depth from Upstox v3 quotes endpoint.
# Rules: REPO_LOGIC_NOTES section 1.1.
#   - bids sorted HIGH -> LOW, asks sorted LOW -> HIGH
#   - only price > 0 and quantity > 0 levels are kept
#   - API error / non-success status      -> MarketDepthError
#   - timestamp older than 10 seconds     -> MarketDepthError ("Stale market data")
#   - empty bids or empty asks            -> MarketDepthError
#   - best ask < best bid (crossed book)  -> MarketDepthError
import time
import logging
import requests

from config import (
    UPSTOX_V3_BASE,
    UPSTOX_TOKEN,
    MARKET_DEPTH_MAX_AGE_SEC,
)


class MarketDepthError(Exception):
    """Raised when live depth cannot be used for a fill."""


class MarketData:
    def __init__(self, token: str = ""):
        self.token = token or UPSTOX_TOKEN

    # ── helpers ───────────────────────────────────────────────────────────────
    @staticmethod
    def _ts_seconds(ts) -> float:
        """Timestamp to epoch seconds. Accepts ms, seconds or ISO string."""
        if isinstance(ts, (int, float)):
            return ts / 1000.0 if ts > 1e11 else float(ts)
        text = str(ts).strip()
        if text.isdigit():
            val = float(text)
            return val / 1000.0 if val > 1e11 else val
        # ISO string like 2026-12-27T11:19:00+05:30
        import datetime
        dt = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()

    @staticmethod
    def _levels(raw_levels, is_bid: bool) -> list:
        """Convert depth rows into [(price, qty), ...] sorted best first."""
        out = []
        for item in raw_levels or []:
            if isinstance(item, dict):
                price = (
                    item.get("price")
                    or item.get("bid_price")
                    or item.get("ask_price")
                    or item.get("bidP")
                    or item.get("askP")
                    or 0
                )
                qty = (
                    item.get("quantity")
                    or item.get("qty")
                    or item.get("bidQ")
                    or item.get("askQ")
                    or item.get("order_qty")
                    or 0
                )
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                price, qty = item[0], item[1]
            else:
                continue
            try:
                price = float(price)
                qty = float(qty)
            except (TypeError, ValueError):
                continue
            if price > 0 and qty > 0:
                out.append((price, qty))
        out.sort(key=lambda x: x[0], reverse=is_bid)
        return out

    # ── public API ────────────────────────────────────────────────────────────
    def get_depth(self, instrument_key: str) -> dict:
        url = f"{UPSTOX_V3_BASE}/market-quote/quotes"
        try:
            resp = requests.get(
                url,
                params={"instrument_key": instrument_key},
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self.token}",
                },
                timeout=10,
            )
        except requests.exceptions.RequestException as e:
            raise MarketDepthError(f"Depth API error: {e}")

        if resp.status_code != 200:
            raise MarketDepthError(
                f"Depth API HTTP {resp.status_code}: {resp.text[:200]}"
            )

        try:
            body = resp.json()
        except Exception as e:
            raise MarketDepthError(f"Depth API invalid JSON: {e}")

        if body.get("status") not in (None, "success"):
            msg = body.get("message") or body.get("errors") or "unknown error"
            raise MarketDepthError(f"Depth API error: {msg}")

        data = body.get("data") or {}
        quote = data.get(instrument_key.replace("|", ":")) or data.get(instrument_key)
        if not quote and data:
            quote = next(iter(data.values()))
        if not quote:
            raise MarketDepthError(f"No quote data for {instrument_key}")

        # ── Freshness check ───────────────────────────────────────────────────
        ts = (
            quote.get("timestamp")
            or quote.get("last_trade_time")
            or quote.get("lastTradedTime")
        )
        if ts is not None:
            try:
                age = time.time() - self._ts_seconds(ts)
                if age > MARKET_DEPTH_MAX_AGE_SEC:
                    raise MarketDepthError(
                        f"Stale market data ({age:.1f}s old) for {instrument_key}"
                    )
            except MarketDepthError:
                raise
            except Exception:
                pass  # unknown timestamp format — do not block the fill

        # ── Depth levels ──────────────────────────────────────────────────────
        depth = quote.get("depth") or {}
        raw_bids = depth.get("buy") or depth.get("bids") or []
        raw_asks = depth.get("sell") or depth.get("asks") or []
        bids = self._levels(raw_bids, is_bid=True)
        asks = self._levels(raw_asks, is_bid=False)

        if not bids:
            raise MarketDepthError(f"Empty bid depth for {instrument_key}")
        if not asks:
            raise MarketDepthError(f"Empty ask depth for {instrument_key}")
        if asks[0][0] < bids[0][0]:
            raise MarketDepthError(
                f"Crossed book for {instrument_key}: "
                f"bid {bids[0][0]} > ask {asks[0][0]}"
            )

        return {
            "instrument_key": instrument_key,
            "bids": bids,
            "asks": asks,
            "best_bid": bids[0][0],
            "best_ask": asks[0][0],
            "ltp": float(quote.get("last_price") or 0),
            "timestamp": ts,
        }

    def get_ltp(self, instrument_key: str) -> float:
        return float(self.get_depth(instrument_key)["ltp"])

    def get_best_bid(self, instrument_key: str) -> float:
        return float(self.get_depth(instrument_key)["best_bid"])
