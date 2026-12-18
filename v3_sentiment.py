# ─── v3_sentiment.py ──────────────────────────────────────────────────────────
# Source: app/client/src/lib/v3Sentiment.ts
# 1:1 port. No additions.

from config import (
    SKIP_SYMBOLS,
    GLOBAL_NIFTY_MAPPING,
    MARKET_STRATEGY_MAPPING,
    ORDER_TYPE_BUY,
    ORDER_TYPE_SELL,
    ORDER_TYPE_HOLD,
)


def evaluate_global_sentiment(market_data: list) -> str:
    """
    Source: v3Sentiment.ts → evaluateGlobalSentiment
    market_data: list of GlobalIndexItem dicts
      Each item: {symbol, last_price, change_per, technical_rating?, ...}
    Returns: 'bullish' | 'bearish' | 'neutral'
    """
    score = 0

    for item in market_data:
        symbol = item.get("symbol", "")
        if symbol in SKIP_SYMBOLS:
            continue

        # Global indices feed does not double-weight GIFT Nifty
        # isSgx = False, m = 1 (from source comment)
        m = 1

        # Inversely correlated symbols
        upper_sym = symbol.upper()
        is_indicator = upper_sym in ("USD/INR", "BRENT OIL", "GOLD")
        direction_multiplier = -1 if is_indicator else 1

        technical_rating = item.get("technical_rating")
        change_per = item.get("change_per")

        if technical_rating:
            if technical_rating == "Very Bullish":
                score += 2 * m * direction_multiplier
            elif technical_rating == "Bullish":
                score += 1 * m * direction_multiplier
            elif technical_rating == "Very Bearish":
                score -= 2 * m * direction_multiplier
            elif technical_rating == "Bearish":
                score -= 1 * m * direction_multiplier
        elif isinstance(change_per, (int, float)):
            pct = change_per
            if pct >= 0.8:
                score += 2 * m * direction_multiplier
            elif pct >= 0.2:
                score += 1 * m * direction_multiplier
            elif pct <= -0.8:
                score -= 2 * m * direction_multiplier
            elif pct <= -0.2:
                score -= 1 * m * direction_multiplier

    # With 13 instruments (max ~±26 range), require clear directional consensus
    if score <= -5:
        return "bearish"
    if score >= 5:
        return "bullish"
    return "neutral"


def evaluate_nifty_sentiment_from_advance_count(advances) -> str:
    """
    Source: syntheticCalculators.ts → evaluateNiftySentimentFromAdvanceCount
    advances: raw integer count of advancing Nifty 50 stocks
    Returns: NiftySentiment string
    """
    if advances is None or (isinstance(advances, float) and advances != advances):
        return "neutral"
    if advances >= 39:
        return "very bullish"
    if advances >= 29:
        return "bullish"
    if advances >= 23:
        return "neutral"
    if advances >= 13:
        return "bearish"
    return "very bearish"


def evaluate_pcr(pcr: float) -> str:
    """
    Source: v3Sentiment.ts → evaluatePCR
    Returns: PcrZone string
    """
    if pcr >= 1.6:
        return "overbought"
    if pcr > 1.0:
        return ORDER_TYPE_BUY       # 'buy'
    if pcr <= 0.6:
        return "oversold"
    if pcr < 1.0:
        return ORDER_TYPE_SELL      # 'sell'
    return "neutral"                # pcr exactly == 1.0


def get_v3_signal(
    global_sentiment: str,
    nifty_sentiment: str,
    pcr: str,
) -> str:
    """
    Source: v3Sentiment.ts → getV3Signal
    Step 1: check globalNiftyMapping — if canTrade == 0 → return 'hold'
    Step 2: check marketStrategyMapping for (niftySentiment, pcrZone) → return orderType
    Fallback: 'hold'
    """
    # Step 1
    global_map = next(
        (
            v for v in GLOBAL_NIFTY_MAPPING
            if v["globalSentiment"] == global_sentiment
            and v["marketSentiment"] == nifty_sentiment
        ),
        None,
    )
    if not global_map or not global_map.get("canTrade"):
        return ORDER_TYPE_HOLD

    # Step 2
    strategy_map = next(
        (
            v for v in MARKET_STRATEGY_MAPPING
            if v["marketSentiment"] == nifty_sentiment
            and v["putCallRatio"] == pcr
            and v["orderType"] is not None
        ),
        None,
    )
    if strategy_map and strategy_map["orderType"]:
        return strategy_map["orderType"]

    return ORDER_TYPE_HOLD
