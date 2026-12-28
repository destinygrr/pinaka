# ─── paper_broker.py ─────────────────────────────────────────────────────────
# Bid / ask VWAP fills for the paper trading bot.
# Rules: REPO_LOGIC_NOTES sections 1.2, 1.3, 4.
#   - Entry: BUY at ASK depth VWAP, spread filter (max 1%) on entry only.
#   - Exit : SELL at BID depth VWAP, no spread filter.
#   - Never invents a price. Rejects when depth cannot fill the full quantity.
from decimal import Decimal, ROUND_HALF_UP

from config import MAX_SPREAD_PCT


class SpreadTooWide(Exception):
    """Entry rejected: bid/ask spread is above MAX_SPREAD_PCT."""


class InsufficientLiquidity(Exception):
    """Depth cannot fill the full quantity."""


def round_paise(value: float) -> float:
    """Round HALF_UP to 2 decimals (paise)."""
    return float(
        Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    )


def format_levels(levels, limit: int = 5) -> str:
    """Depth levels as 'price@qty|...' text for the journal."""
    parts = []
    for price, qty in (levels or [])[:limit]:
        parts.append(f"{float(price):g}@{int(qty)}")
    return "|".join(parts)


class PaperBroker:
    @staticmethod
    def _vwap_fill(levels: list, quantity: int):
        """
        Walk the depth levels best price first.
        Returns (average_price, total_value, fills, levels_used).
        Raises InsufficientLiquidity when quantity cannot be fully filled.
        """
        remaining = int(quantity)
        total_value = 0.0
        fills = []
        for price, level_qty in levels:
            if remaining <= 0:
                break
            take = min(remaining, int(level_qty))
            if take <= 0:
                continue
            total_value += price * take
            fills.append({"price": price, "quantity": take})
            remaining -= take
        if remaining > 0:
            raise InsufficientLiquidity(
                f"Depth has {quantity - remaining} of {quantity} needed"
            )
        average_price = round_paise(total_value / quantity)
        return average_price, total_value, fills, len(fills)

    @classmethod
    def buy(cls, depth: dict, quantity: int) -> dict:
        """Entry fill: BUY at ASK depth with spread filter."""
        best_bid = float(depth["bids"][0][0])
        best_ask = float(depth["asks"][0][0])

        spread_pct = (best_ask - best_bid) / best_ask * 100 if best_ask > 0 else 100.0
        if spread_pct > MAX_SPREAD_PCT:
            raise SpreadTooWide(
                f"Spread {spread_pct:.2f}% > {MAX_SPREAD_PCT}% "
                f"(bid {best_bid} / ask {best_ask})"
            )

        average_price, total_value, fills, levels_used = cls._vwap_fill(
            depth["asks"], quantity
        )
        return {
            "side": "BUY",
            "average_price": average_price,
            "quantity": int(quantity),
            "total_value": round(total_value, 2),
            "fills": fills,
            "slippage_levels": levels_used,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "spread_pct": round(spread_pct, 4),
        }

    @classmethod
    def sell(cls, depth: dict, quantity: int) -> dict:
        """Exit fill: SELL at BID depth. No spread filter."""
        best_bid = float(depth["bids"][0][0])
        best_ask = float(depth["asks"][0][0])
        average_price, total_value, fills, levels_used = cls._vwap_fill(
            depth["bids"], quantity
        )
        return {
            "side": "SELL",
            "average_price": average_price,
            "quantity": int(quantity),
            "total_value": round(total_value, 2),
            "fills": fills,
            "slippage_levels": levels_used,
            "best_bid": best_bid,
            "best_ask": best_ask,
        }

    @staticmethod
    def slippage(signal_premium: float, fill_price: float) -> dict:
        """Entry slippage in rupees and percent."""
        if not signal_premium or signal_premium <= 0:
            return {"slippage_rs": 0.0, "slippage_pct": 0.0}
        slippage_rs = fill_price - signal_premium
        return {
            "slippage_rs": round(slippage_rs, 4),
            "slippage_pct": round(slippage_rs / signal_premium * 100, 4),
        }
