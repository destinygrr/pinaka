# ─── strategy_engine.py ───────────────────────────────────────────────────────
# Source: app/client/src/lib/strategyEngine.ts + app/client/src/lib/vrdSignals.ts
# 1:1 port. No additions. No changes to thresholds or logic.

from config import (
    SIGNAL_BUY_CE, SIGNAL_BUY_PE, SIGNAL_NO_TRADE, SIGNAL_WAIT,
    CONFIDENCE_STRONG, CONFIDENCE_MODERATE, CONFIDENCE_WEAK, CONFIDENCE_NONE,
    POSITION_SIZE_FULL, POSITION_SIZE_HALF, POSITION_SIZE_NONE,
    STRONG_THRESHOLD, MODERATE_THRESHOLD, STRONG_GAP, MODERATE_GAP,
    MIN_CONFIDENCE, TRADE_TYPE_BUYING,
    BRENT_CRUDE_OVERHANG_THRESHOLD, BRENT_CRUDE_EXTREME_THRESHOLD,
)


# ── VIX Hard Stop (vrdSignals.ts → scoreVix / VIX gating) ─────────────────────
def check_vix_hard_stop(vix: float) -> dict:
    """
    Source: vrdSignals.ts
    VIX < 10  → BLOCKED (no volatility)
    VIX 10–17.99 → tradeable, buying favored
    VIX 18–25 → tradeable, preferSell=True
    VIX > 25  → BLOCKED (too volatile)
    Returns: {blocked: bool, prefer_sell: bool, reason: str}
    """
    if vix < 10:
        return {"blocked": True, "prefer_sell": False, "reason": f"VIX={vix:.1f} too low (<10) — no volatility"}
    if vix > 25:
        return {"blocked": True, "prefer_sell": False, "reason": f"VIX={vix:.1f} too high (>25) — too volatile"}
    if vix >= 18:
        return {"blocked": False, "prefer_sell": True, "reason": ""}
    return {"blocked": False, "prefer_sell": False, "reason": ""}


# ── runHardStopChecks ──────────────────────────────────────────────────────────
# Source: strategyEngine.ts → runHardStopChecks
# Two call sites confirmed from source:
#   1. runHardStopChecks(vrdData) → pre-entry check
#   2. runHardStopChecks(position, signalData, config) → active position check
def run_hard_stop_checks(vrd_data_or_position, signal_data=None, config=None) -> dict:
    """
    Returns: {blocked: bool, blockedDirection: str, reasons: list}
    blockedDirection: 'CE' | 'PE' | 'BOTH' | 'NONE'
    """
    reasons = []
    blocked_direction = "NONE"

    # ── Call site 1: vrdData only (pre-entry) ─────────────────────────────────
    if signal_data is None:
        vrd = vrd_data_or_position
        if vrd is None:
            return {"blocked": False, "blockedDirection": "NONE", "reasons": []}

        vix = vrd.get("vix")
        if vix is not None:
            vix_check = check_vix_hard_stop(vix)
            if vix_check["blocked"]:
                reasons.append(vix_check["reason"])
                blocked_direction = "BOTH"

        blocked = len(reasons) > 0
        return {"blocked": blocked, "blockedDirection": blocked_direction, "reasons": reasons}

    # ── Call site 2: active position check ────────────────────────────────────
    position = vrd_data_or_position
    if position is None:
        return {"blocked": False, "blockedDirection": "NONE", "reasons": []}

    entry_price = position.get("entryPrice", 0)
    current_price = position.get("currentPrice", entry_price)
    if entry_price == 0:
        return {"blocked": False, "blockedDirection": "NONE", "reasons": []}

    trade_type = position.get("tradeType", "buying")
    direction = position.get("direction", "CE")

    pnl_pct = (
        ((entry_price - current_price) / entry_price * 100) if trade_type == "selling"
        else ((current_price - entry_price) / entry_price * 100)
    )

    max_profit = (config or {}).get("maxProfitPct", 20.0)
    max_loss = (config or {}).get("maxLossPct", 15.0)

    if pnl_pct >= max_profit:
        reasons.append(f"TARGET_HIT pnl={pnl_pct:.1f}%")
        blocked_direction = "BOTH"
    if pnl_pct <= -max_loss:
        reasons.append(f"SL_HIT pnl={pnl_pct:.1f}%")
        blocked_direction = "BOTH"

    # V3/V4 reversal checks from signalData
    if signal_data:
        v3 = signal_data.get("v3", "hold")
        indicators = signal_data.get("indicators", {})
        vrd = signal_data.get("vrd") or {}

        v4_signal = _compute_v4(indicators)
        ad_ratio = (vrd.get("advancesDeclines") or {}).get("ratio")

        if direction == "CE":
            if v4_signal == "Sell":
                reasons.append("V4_REVERSAL: V4=Sell on CE position")
                blocked_direction = "BOTH"
            if v3 == "sell":
                reasons.append("V3_REVERSAL: V3=sell on CE position")
                blocked_direction = "BOTH"
            if ad_ratio is not None and ad_ratio < 0.8:
                reasons.append(f"BREADTH_EXIT: AD ratio={ad_ratio:.2f} < 0.8 on CE")
                blocked_direction = "BOTH"
        elif direction == "PE":
            if v4_signal == "Buy":
                reasons.append("V4_REVERSAL: V4=Buy on PE position")
                blocked_direction = "BOTH"
            if v3 == "buy":
                reasons.append("V3_REVERSAL: V3=buy on PE position")
                blocked_direction = "BOTH"
            if ad_ratio is not None and ad_ratio > 1.5:
                reasons.append(f"BREADTH_EXIT: AD ratio={ad_ratio:.2f} > 1.5 on PE")
                blocked_direction = "BOTH"

    blocked = len(reasons) > 0
    return {"blocked": blocked, "blockedDirection": blocked_direction, "reasons": reasons}


# ── shouldExit ─────────────────────────────────────────────────────────────────
# Source: strategyEngine.ts → shouldExit
def should_exit(position: dict, signal_data: dict, current_price: float, config: dict) -> dict:
    """
    Returns: {exit: bool, reason: str}
    Exit conditions (any one triggers):
    1. pnl >= maxProfitPct% → TARGET_HIT
    2. pnl <= -maxLossPct%  → SL_HIT
    3. V4 reverses direction → V4_REVERSAL
    4. V3 reverses direction → V3_REVERSAL
    5. AD ratio < 0.8 on CE  → BREADTH_EXIT
    6. AD ratio > 1.5 on PE  → BREADTH_EXIT
    """
    entry_price = position.get("entryPrice", 0)
    if entry_price == 0:
        return {"exit": False, "reason": ""}

    trade_type = position.get("tradeType", "buying")
    direction = position.get("direction", "CE")
    max_profit = config.get("maxProfitPct", 20.0)
    max_loss = config.get("maxLossPct", 15.0)

    pnl_pct = (
        ((entry_price - current_price) / entry_price * 100) if trade_type == "selling"
        else ((current_price - entry_price) / entry_price * 100)
    )

    if pnl_pct >= max_profit:
        return {"exit": True, "reason": f"TARGET_HIT pnl={pnl_pct:.1f}%"}
    if pnl_pct <= -max_loss:
        return {"exit": True, "reason": f"SL_HIT pnl={pnl_pct:.1f}%"}

    indicators = signal_data.get("indicators", {})
    v3 = signal_data.get("v3", "hold")
    vrd = signal_data.get("vrd") or {}
    ad_ratio = (vrd.get("advancesDeclines") or {}).get("ratio")

    v4_signal = _compute_v4(indicators)

    if direction == "CE":
        if v4_signal == "Sell":
            return {"exit": True, "reason": "V4_REVERSAL"}
        if v3 == "sell":
            return {"exit": True, "reason": "V3_REVERSAL"}
        if ad_ratio is not None and ad_ratio < 0.8:
            return {"exit": True, "reason": f"BREADTH_EXIT AD={ad_ratio:.2f}"}
    elif direction == "PE":
        if v4_signal == "Buy":
            return {"exit": True, "reason": "V4_REVERSAL"}
        if v3 == "buy":
            return {"exit": True, "reason": "V3_REVERSAL"}
        if ad_ratio is not None and ad_ratio > 1.5:
            return {"exit": True, "reason": f"BREADTH_EXIT AD={ad_ratio:.2f}"}

    return {"exit": False, "reason": ""}


# ── V4 Composite Signal (vrdSignals.ts exact) ──────────────────────────────────
# Uses: EMA(10/42), ADX(14, threshold 25), PCR(>1.2=BUY/<0.8=SELL), Bollinger(20,2)
# BUY: 3 or 4 of 4 agree BUY
# SELL: 3 or 4 of 4 agree SELL
# HOLD: fewer than 3 agree
def _compute_v4(indicators: dict) -> str:
    votes_buy = 0
    votes_sell = 0

    ema = indicators.get("ema", "Hold")
    adx = indicators.get("adx", "Hold")
    pcr_signal = indicators.get("pcr_signal", "Hold")
    bollinger = indicators.get("bollinger", "Hold")

    for sig in [ema, adx, pcr_signal, bollinger]:
        if sig == "Buy":
            votes_buy += 1
        elif sig == "Sell":
            votes_sell += 1

    if votes_buy >= 3:
        return "Buy"
    if votes_sell >= 3:
        return "Sell"
    return "Hold"


# ── Scoring helpers ────────────────────────────────────────────────────────────
# Source: strategyEngine.ts — exact point values

def _score_mmi(mmi_score: float) -> tuple:
    """Returns (bull_points, bear_points). Max contribution: 3."""
    if mmi_score < 30:
        return 3, -3
    elif mmi_score < 50:
        return 1, -1
    elif mmi_score < 70:
        return -1, 1
    else:
        return -3, 3


def _score_ad_ratio(ratio: float) -> tuple:
    """Returns (bull_points, bear_points)."""
    if ratio >= 2.0:
        return 3, -3
    elif ratio >= 1.2:
        return 2, -2
    elif ratio >= 0.8:
        return 0, 0
    elif ratio >= 0.5:
        return -2, 2
    else:
        return -3, 3


def _score_fii_long_short(long_pct, short_pct, short_pct_trend) -> tuple:
    """
    Returns (bull_points, bear_points). Capped max 3.
    Source: strategyEngine.ts exact.
    """
    if short_pct is not None and short_pct >= 80 and short_pct_trend == "Falling":
        return 4, -4   # contrarian: shorts unwinding = bullish
    if short_pct is not None and short_pct >= 80:
        return 3, -3
    if short_pct is not None and short_pct >= 60:
        return -2, 2
    if long_pct is not None and long_pct >= 60:
        return 2, -2
    return 0, 0


def _score_fii_net(consecutive_short_days, net_position) -> tuple:
    """Returns (bull_points, bear_points). Max contribution: 1."""
    bull = 0
    bear = 0
    if consecutive_short_days is not None and consecutive_short_days >= 15:
        bull += 1
    if net_position is not None:
        if net_position > 50000:
            bull += 1
        elif net_position < -50000:
            bear += 1
    return bull, bear


def _score_nifty_pe(pe: float) -> tuple:
    """Returns (bull_points, bear_points)."""
    if pe > 28:
        return -2, 2
    elif pe >= 24:
        return 0, 0
    elif pe >= 18:
        return 1, -1
    else:
        return 2, -2


def _score_straddle_iv(pct_above_avg) -> tuple:
    """Returns (bull_points, bear_points). Max contribution: 1."""
    if pct_above_avg is None:
        return 0, 0
    if pct_above_avg > 30:
        return -1, -1
    elif pct_above_avg >= 0:
        return 0, 0
    else:
        return 1, 1


def _score_brent(brent_price: float) -> tuple:
    """
    Source: strategyEngine.ts
    Bullish side: >=85 = -2 penalty, >=90 = -4 penalty
    Bearish side: >=85 = +1 bonus,   >=90 = +2 bonus
    """
    if brent_price >= BRENT_CRUDE_EXTREME_THRESHOLD:
        return -4, 2
    elif brent_price >= BRENT_CRUDE_OVERHANG_THRESHOLD:
        return -2, 1
    return 0, 0


def _score_news(news_alerts: list) -> tuple:
    """
    Source: strategyEngine.ts
    MACRO news HIGH/MEDIUM: -2 per alert (both sides)
    EARNINGS HIGH/MEDIUM: -1 per alert (both sides)
    Bearish MACRO gets +2 bonus (capped).
    """
    bull_penalty = 0
    bear_penalty = 0
    bear_macro_bonus = 0

    for alert in news_alerts:
        category = alert.get("category", "")
        severity = alert.get("severity", "")
        if category == "MACRO" and severity in ("HIGH", "MEDIUM"):
            bull_penalty -= 2
            bear_macro_bonus = min(bear_macro_bonus + 2, 2)   # capped at +2
        elif category == "EARNINGS" and severity in ("HIGH", "MEDIUM"):
            bull_penalty -= 1
            bear_penalty -= 1

    return bull_penalty, bear_penalty + bear_macro_bonus


def _score_v3(v3: str) -> tuple:
    """
    Source: strategyEngine.ts
    V3 Macro Signal: BUY=+4, HOLD=0, SELL=-2 (max 4)
    """
    if v3 == "buy":
        return 4, -2
    elif v3 == "sell":
        return -2, 4
    return 0, 0


def _score_v4(v4_signal: str) -> tuple:
    """
    Source: strategyEngine.ts
    V4 Price Action: BUY=+5, HOLD=0, SELL=-3 (max 5)
    """
    if v4_signal == "Buy":
        return 5, -3
    elif v4_signal == "Sell":
        return -3, 5
    return 0, 0


def _score_ema(ema: str) -> tuple:
    """
    Source: strategyEngine.ts
    EMA Crossover: BUY=+3, HOLD=0, SELL=-1 (max 3)
    """
    if ema == "Buy":
        return 3, -1
    elif ema == "Sell":
        return -1, 3
    return 0, 0


def _score_rsi(rsi_signal: str) -> tuple:
    """
    Source: strategyEngine.ts
    RSI: Oversold=+2, Hold=+1, Overbought=-1 (max 2)
    """
    if rsi_signal == "Buy":    # oversold
        return 2, -1
    elif rsi_signal == "Sell": # overbought
        return -1, 2
    return 1, 1


def _score_atr(atr_label: str) -> tuple:
    """
    Source: strategyEngine.ts
    ATR Low: -2 penalty only (no max contribution)
    """
    if atr_label == "Low":
        return -2, -2
    return 0, 0


# ── getFinalSignal ─────────────────────────────────────────────────────────────
# Source: strategyEngine.ts → getFinalSignal
def get_final_signal(all_signal_data: dict, config: dict) -> dict:
    """
    Returns: {
        signal: 'BUY_CE'|'BUY_PE'|'NO_TRADE'|'WAIT',
        confidence: 'strong'|'moderate'|'weak'|'none',
        positionSize: 'full'|'half'|'none',
        bullScore: int,
        bearScore: int,
        scoreMax: int,
        blocked: bool,
        blockReason: str,
    }
    """
    v3 = all_signal_data.get("v3", "hold")
    indicators = all_signal_data.get("indicators") or {}
    vrd = all_signal_data.get("vrd") or {}

    # ── VIX Hard Stop ─────────────────────────────────────────────────────────
    vix = vrd.get("vix")
    if vix is not None:
        vix_check = check_vix_hard_stop(vix)
        if vix_check["blocked"]:
            return {
                "signal": SIGNAL_NO_TRADE,
                "confidence": CONFIDENCE_NONE,
                "positionSize": POSITION_SIZE_NONE,
                "bullScore": 0, "bearScore": 0, "scoreMax": 0,
                "blocked": True,
                "blockReason": vix_check["reason"],
            }

    # ── V4 ────────────────────────────────────────────────────────────────────
    v4_signal = _compute_v4(indicators)

    # ── Collect VRD fields ────────────────────────────────────────────────────
    mmi_score = (vrd.get("mmi") or {}).get("score", 45.0)
    ad_data = vrd.get("advancesDeclines") or {}
    ad_ratio = ad_data.get("ratio")
    fii_ls = vrd.get("fiiLongShort") or {}
    fii_pos = vrd.get("fiiPositioning") or {}
    nifty_pe = (vrd.get("niftyPe") or {}).get("pe", 21.5)
    straddle_pct = (vrd.get("straddleIv") or {}).get("percentAboveAvg")
    brent_price = _extract_brent(all_signal_data.get("globalIndices") or [])
    news_alerts = vrd.get("newsAlerts") or []

    ema_sig = indicators.get("ema", "Hold")
    rsi_sig = indicators.get("rsi", "Hold")
    atr_label = indicators.get("atr_label", "Normal")

    long_pct = fii_ls.get("longPct")
    short_pct = fii_ls.get("shortPct")
    short_pct_trend = fii_ls.get("shortPctTrend")
    consecutive_short_days = fii_pos.get("consecutiveShortDays")
    net_position = fii_pos.get("netPosition")

    # ── Build bull score ──────────────────────────────────────────────────────
    bull = 0
    b_v3, _ = _score_v3(v3)
    b_v4, _ = _score_v4(v4_signal)
    b_ema, _ = _score_ema(ema_sig)
    b_rsi, _ = _score_rsi(rsi_sig)
    b_atr, _ = _score_atr(atr_label)
    b_mmi, _ = _score_mmi(mmi_score)
    b_news, _ = _score_news(news_alerts)
    b_brent, _ = _score_brent(brent_price)

    if ad_ratio is not None:
        b_ad, _ = _score_ad_ratio(ad_ratio)
    else:
        b_ad = 0
    b_fii, _ = _score_fii_long_short(long_pct, short_pct, short_pct_trend)
    b_fii_net, _ = _score_fii_net(consecutive_short_days, net_position)
    b_pe, _ = _score_nifty_pe(nifty_pe)
    b_iv, _ = _score_straddle_iv(straddle_pct)

    bull = (b_v3 + b_v4 + b_ema + b_rsi + b_atr + b_mmi +
            b_ad + b_fii + b_fii_net + b_pe + b_iv + b_news + b_brent)

    # ── Build bear score ──────────────────────────────────────────────────────
    _, be_v3 = _score_v3(v3)
    _, be_v4 = _score_v4(v4_signal)
    _, be_ema = _score_ema(ema_sig)
    _, be_rsi = _score_rsi(rsi_sig)
    _, be_atr = _score_atr(atr_label)
    _, be_mmi = _score_mmi(mmi_score)
    _, be_news = _score_news(news_alerts)
    _, be_brent = _score_brent(brent_price)

    if ad_ratio is not None:
        _, be_ad = _score_ad_ratio(ad_ratio)
    else:
        be_ad = 0
    _, be_fii = _score_fii_long_short(long_pct, short_pct, short_pct_trend)
    _, be_fii_net = _score_fii_net(consecutive_short_days, net_position)
    _, be_pe = _score_nifty_pe(nifty_pe)
    _, be_iv = _score_straddle_iv(straddle_pct)

    bear = (be_v3 + be_v4 + be_ema + be_rsi + be_atr + be_mmi +
            be_ad + be_fii + be_fii_net + be_pe + be_iv + be_news + be_brent)

    # ── Score max (sum of positive max contributions) ─────────────────────────
    # V3=4, V4=5, EMA=3, RSI=2, MMI=3, AD=3, FII=3, FII_NET=1, PE=2, IV=1 = 27
    score_max = 27

    strong_threshold = config.get("strongThreshold", 14)
    moderate_threshold = config.get("moderateThreshold", 10)
    strong_gap = config.get("strongGap", 6)
    moderate_gap = config.get("moderateGap", 3)
    min_confidence = config.get("minConfidence", "moderate")

    top = max(bull, bear)
    gap = abs(bull - bear)
    ratio = top / score_max if score_max > 0 else 0

    # ── Confidence ────────────────────────────────────────────────────────────
    satisfies_strong = top >= strong_threshold or (ratio >= 0.7 and top >= strong_threshold)
    satisfies_moderate = top >= moderate_threshold or (ratio >= 0.5 and top >= moderate_threshold)

    if satisfies_strong and gap >= strong_gap:
        confidence = CONFIDENCE_STRONG
        position_size = POSITION_SIZE_FULL
    elif satisfies_moderate and gap >= moderate_gap:
        confidence = CONFIDENCE_MODERATE
        position_size = POSITION_SIZE_HALF
    elif satisfies_moderate:
        confidence = CONFIDENCE_WEAK
        position_size = POSITION_SIZE_NONE
    else:
        confidence = CONFIDENCE_NONE
        position_size = POSITION_SIZE_NONE

    # ── Trade only if STRONG or MODERATE (minConfidence='moderate') ───────────
    if confidence not in (CONFIDENCE_STRONG, CONFIDENCE_MODERATE):
        return {
            "signal": SIGNAL_NO_TRADE,
            "confidence": confidence,
            "positionSize": position_size,
            "bullScore": bull, "bearScore": bear, "scoreMax": score_max,
            "blocked": False, "blockReason": "",
        }

    # ── Direction ─────────────────────────────────────────────────────────────
    if bull > bear:
        raw_signal = SIGNAL_BUY_CE
    elif bear > bull:
        raw_signal = SIGNAL_BUY_PE
    else:
        return {
            "signal": SIGNAL_NO_TRADE,
            "confidence": confidence,
            "positionSize": position_size,
            "bullScore": bull, "bearScore": bear, "scoreMax": score_max,
            "blocked": False, "blockReason": "",
        }

    # ── Pre-entry block (strategyEngine.ts exact) ─────────────────────────────
    # Bullish (BUY_CE): blocked if V4=SELL OR V3='sell' OR AD ratio<0.8
    # Bearish (BUY_PE): blocked if V4=BUY  OR V3='buy'  OR AD ratio>1.5
    block_reason = ""
    if raw_signal == SIGNAL_BUY_CE:
        if v4_signal == "Sell":
            block_reason = "V4=Sell blocks BUY_CE"
        elif v3 == "sell":
            block_reason = "V3=sell blocks BUY_CE"
        elif ad_ratio is not None and ad_ratio < 0.8:
            block_reason = f"AD ratio={ad_ratio:.2f} < 0.8 blocks BUY_CE"
    elif raw_signal == SIGNAL_BUY_PE:
        if v4_signal == "Buy":
            block_reason = "V4=Buy blocks BUY_PE"
        elif v3 == "buy":
            block_reason = "V3=buy blocks BUY_PE"
        elif ad_ratio is not None and ad_ratio > 1.5:
            block_reason = f"AD ratio={ad_ratio:.2f} > 1.5 blocks BUY_PE"

    if block_reason:
        return {
            "signal": SIGNAL_NO_TRADE,
            "confidence": confidence,
            "positionSize": POSITION_SIZE_NONE,
            "bullScore": bull, "bearScore": bear, "scoreMax": score_max,
            "blocked": True, "blockReason": block_reason,
        }

    return {
        "signal": raw_signal,
        "confidence": confidence,
        "positionSize": position_size,
        "bullScore": bull, "bearScore": bear, "scoreMax": score_max,
        "blocked": False, "blockReason": "",
    }


def _extract_brent(global_indices: list) -> float:
    """Extract Brent Crude price from global indices list."""
    for item in global_indices:
        sym = (item.get("symbol") or "").upper()
        if "BRENT" in sym or "BZUSD" in sym:
            return float(item.get("last_price") or 0)
    return 0.0
