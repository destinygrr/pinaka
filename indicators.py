# ─── indicators.py ────────────────────────────────────────────────────────────
# Source: app/core/src/services/indicators.ts
# 1:1 port. No additions. No changes to parameters or formulas.

import math
from typing import List, Optional

# ── Types ──────────────────────────────────────────────────────────────────────
# Candle: [timestamp, open, high, low, close, volume, oi?]
Candle = list


def _closes(candles: List[Candle]) -> List[float]:
    return [float(c[4]) for c in candles]


def _highs(candles: List[Candle]) -> List[float]:
    return [float(c[2]) for c in candles]


def _lows(candles: List[Candle]) -> List[float]:
    return [float(c[3]) for c in candles]


# ── EMA ────────────────────────────────────────────────────────────────────────
# Source: indicators.ts — fast=10, slow=42, k=2/(period+1), min candles=43
EMA_FAST_PERIOD = 10
EMA_SLOW_PERIOD = 42
EMA_MIN_CANDLES = 43


def compute_ema(closes: List[float], period: int) -> Optional[float]:
    if len(closes) < period:
        return None
    k = 2.0 / (period + 1)
    ema = sum(closes[:period]) / period
    for price in closes[period:]:
        ema = price * k + ema * (1 - k)
    return ema


def compute_ema_signal(candles: List[Candle]) -> dict:
    """
    Returns: {signal: 'Buy'|'Sell'|'Hold', fast_ema: float|None, slow_ema: float|None}
    """
    if len(candles) < EMA_MIN_CANDLES:
        return {"signal": "Hold", "fast_ema": None, "slow_ema": None}
    closes = _closes(candles)
    fast = compute_ema(closes, EMA_FAST_PERIOD)
    slow = compute_ema(closes, EMA_SLOW_PERIOD)
    if fast is None or slow is None:
        return {"signal": "Hold", "fast_ema": fast, "slow_ema": slow}
    if fast > slow:
        signal = "Buy"
    elif fast < slow:
        signal = "Sell"
    else:
        signal = "Hold"
    return {"signal": signal, "fast_ema": fast, "slow_ema": slow}


# ── ADX ────────────────────────────────────────────────────────────────────────
# Source: indicators.ts — period=14, threshold=25, Wilder smoothing, min candles=28
ADX_PERIOD = 14
ADX_THRESHOLD = 25
ADX_MIN_CANDLES = 28


def compute_adx(candles: List[Candle]) -> dict:
    """
    Returns: {signal: 'Buy'|'Sell'|'Hold', adx: float|None, plus_di: float|None, minus_di: float|None}
    """
    if len(candles) < ADX_MIN_CANDLES:
        return {"signal": "Hold", "adx": None, "plus_di": None, "minus_di": None}

    highs = _highs(candles)
    lows = _lows(candles)
    closes = _closes(candles)
    n = len(candles)

    tr_list = []
    plus_dm_list = []
    minus_dm_list = []

    for i in range(1, n):
        h, l, pc = highs[i], lows[i], closes[i - 1]
        tr = max(h - l, abs(h - pc), abs(l - pc))
        tr_list.append(tr)
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        plus_dm = up_move if up_move > down_move and up_move > 0 else 0.0
        minus_dm = down_move if down_move > up_move and down_move > 0 else 0.0
        plus_dm_list.append(plus_dm)
        minus_dm_list.append(minus_dm)

    # Wilder smoothing — initial sum then rolling
    p = ADX_PERIOD
    atr = sum(tr_list[:p])
    plus_dm_sm = sum(plus_dm_list[:p])
    minus_dm_sm = sum(minus_dm_list[:p])

    plus_di_list = []
    minus_di_list = []
    dx_list = []

    def calc_di(sm, atr_v):
        return (sm / atr_v) * 100 if atr_v != 0 else 0.0

    for i in range(p, len(tr_list)):
        atr = atr - (atr / p) + tr_list[i]
        plus_dm_sm = plus_dm_sm - (plus_dm_sm / p) + plus_dm_list[i]
        minus_dm_sm = minus_dm_sm - (minus_dm_sm / p) + minus_dm_list[i]
        pdi = calc_di(plus_dm_sm, atr)
        mdi = calc_di(minus_dm_sm, atr)
        plus_di_list.append(pdi)
        minus_di_list.append(mdi)
        di_sum = pdi + mdi
        dx = (abs(pdi - mdi) / di_sum) * 100 if di_sum != 0 else 0.0
        dx_list.append(dx)

    if not dx_list:
        return {"signal": "Hold", "adx": None, "plus_di": None, "minus_di": None}

    # Wilder smooth DX to get ADX
    adx_val = sum(dx_list[:p]) / p if len(dx_list) >= p else sum(dx_list) / len(dx_list)
    for dx in dx_list[p:]:
        adx_val = (adx_val * (p - 1) + dx) / p

    pdi_last = plus_di_list[-1] if plus_di_list else 0.0
    mdi_last = minus_di_list[-1] if minus_di_list else 0.0

    # Signal: BUY if +DI > -DI AND ADX >= threshold
    if pdi_last > mdi_last and adx_val >= ADX_THRESHOLD:
        signal = "Buy"
    elif mdi_last > pdi_last and adx_val >= ADX_THRESHOLD:
        signal = "Sell"
    else:
        signal = "Hold"

    return {"signal": signal, "adx": adx_val, "plus_di": pdi_last, "minus_di": mdi_last}


# ── RSI ────────────────────────────────────────────────────────────────────────
# Source: indicators.ts — period=14, overbought=70, oversold=30, Wilder smoothing, min=15
RSI_PERIOD = 14
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30
RSI_MIN_CANDLES = 15


def compute_rsi(candles: List[Candle]) -> dict:
    """
    Returns: {signal: 'Buy'|'Sell'|'Hold', value: float}
    """
    if len(candles) < RSI_MIN_CANDLES:
        return {"signal": "Hold", "value": 50.0}

    closes = _closes(candles)
    gains = []
    losses = []
    for i in range(1, len(closes)):
        change = closes[i] - closes[i - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))

    p = RSI_PERIOD
    avg_gain = sum(gains[:p]) / p
    avg_loss = sum(losses[:p]) / p

    for i in range(p, len(gains)):
        avg_gain = (avg_gain * (p - 1) + gains[i]) / p
        avg_loss = (avg_loss * (p - 1) + losses[i]) / p

    if avg_loss == 0:
        rsi_val = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi_val = 100.0 - (100.0 / (1 + rs))

    if rsi_val <= RSI_OVERSOLD:
        signal = "Buy"
    elif rsi_val >= RSI_OVERBOUGHT:
        signal = "Sell"
    else:
        signal = "Hold"

    return {"signal": signal, "value": rsi_val}


# ── Stochastic ─────────────────────────────────────────────────────────────────
# Source: indicators.ts — K=14, D=3, overbought=80, oversold=20
STOCH_K_PERIOD = 14
STOCH_D_PERIOD = 3
STOCH_OVERBOUGHT = 80
STOCH_OVERSOLD = 20


def compute_stochastic(candles: List[Candle]) -> dict:
    """
    Returns: {signal: 'Buy'|'Sell'|'Hold', k: float, d: float}
    BUY if K > D AND K < 80
    SELL if K < D AND K > 20
    """
    if len(candles) < STOCH_K_PERIOD + STOCH_D_PERIOD:
        return {"signal": "Hold", "k": 50.0, "d": 50.0}

    closes = _closes(candles)
    highs = _highs(candles)
    lows = _lows(candles)

    k_values = []
    for i in range(STOCH_K_PERIOD - 1, len(candles)):
        window_h = highs[i - STOCH_K_PERIOD + 1: i + 1]
        window_l = lows[i - STOCH_K_PERIOD + 1: i + 1]
        hh = max(window_h)
        ll = min(window_l)
        k = ((closes[i] - ll) / (hh - ll) * 100) if hh != ll else 50.0
        k_values.append(k)

    if len(k_values) < STOCH_D_PERIOD:
        return {"signal": "Hold", "k": k_values[-1] if k_values else 50.0, "d": 50.0}

    k = k_values[-1]
    d = sum(k_values[-STOCH_D_PERIOD:]) / STOCH_D_PERIOD

    if k > d and k < STOCH_OVERBOUGHT:
        signal = "Buy"
    elif k < d and k > STOCH_OVERSOLD:
        signal = "Sell"
    else:
        signal = "Hold"

    return {"signal": signal, "k": k, "d": d}


# ── Bollinger Bands ────────────────────────────────────────────────────────────
# Source: indicators.ts — period=20, stddev=2
# BUY if close <= lower, SELL if close >= upper
BB_PERIOD = 20
BB_STDDEV = 2


def compute_bollinger(candles: List[Candle]) -> dict:
    """
    Returns: {signal: 'Buy'|'Sell'|'Hold', upper: float, lower: float, mid: float}
    """
    if len(candles) < BB_PERIOD:
        return {"signal": "Hold", "upper": 0.0, "lower": 0.0, "mid": 0.0}

    closes = _closes(candles)
    window = closes[-BB_PERIOD:]
    mid = sum(window) / BB_PERIOD
    variance = sum((x - mid) ** 2 for x in window) / BB_PERIOD
    std = math.sqrt(variance)
    upper = mid + BB_STDDEV * std
    lower = mid - BB_STDDEV * std
    close = closes[-1]

    if close <= lower:
        signal = "Buy"
    elif close >= upper:
        signal = "Sell"
    else:
        signal = "Hold"

    return {"signal": signal, "upper": upper, "lower": lower, "mid": mid}


# ── ATR ────────────────────────────────────────────────────────────────────────
# Source: indicators.ts — period=14, High if atr% > 1.5%, Low if atr% < 0.5%
# formula: (atr / lastClose) * 100
ATR_PERIOD = 14
ATR_HIGH_THRESHOLD = 1.5
ATR_LOW_THRESHOLD = 0.5


def compute_atr(candles: List[Candle]) -> dict:
    """
    Returns: {value: float, pct: float, label: 'High'|'Low'|'Normal'}
    """
    if len(candles) < ATR_PERIOD + 1:
        return {"value": 0.0, "pct": 0.0, "label": "Normal"}

    highs = _highs(candles)
    lows = _lows(candles)
    closes = _closes(candles)

    tr_list = []
    for i in range(1, len(candles)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        tr_list.append(tr)

    atr = sum(tr_list[:ATR_PERIOD]) / ATR_PERIOD
    for tr in tr_list[ATR_PERIOD:]:
        atr = (atr * (ATR_PERIOD - 1) + tr) / ATR_PERIOD

    last_close = closes[-1]
    pct = (atr / last_close) * 100 if last_close != 0 else 0.0

    if pct > ATR_HIGH_THRESHOLD:
        label = "High"
    elif pct < ATR_LOW_THRESHOLD:
        label = "Low"
    else:
        label = "Normal"

    return {"value": atr, "pct": pct, "label": label}


# ── PCR (Put-Call Ratio) ───────────────────────────────────────────────────────
# Source: indicators.ts — totalPutOI / totalCallOI
def compute_pcr(option_chain: list) -> dict:
    """
    option_chain: list of OptionData dicts from Upstox
    Returns: {value: float, signal: 'Buy'|'Sell'|'Hold'}
    BUY if PCR > 1.2, SELL if PCR < 0.8
    """
    total_put_oi = sum(
        (row.get("put_options", {}).get("market_data", {}).get("oi") or 0)
        for row in option_chain
    )
    total_call_oi = sum(
        (row.get("call_options", {}).get("market_data", {}).get("oi") or 0)
        for row in option_chain
    )
    if total_call_oi == 0:
        return {"value": 1.0, "signal": "Hold"}

    pcr = total_put_oi / total_call_oi

    if pcr > 1.2:
        signal = "Buy"
    elif pcr < 0.8:
        signal = "Sell"
    else:
        signal = "Hold"

    return {"value": pcr, "signal": signal}


# ── getOtmStrike ───────────────────────────────────────────────────────────────
# Source: used in useTradeExecution.ts, implemented in indicators.ts
# Identical logic to pickBestOptionContract in syntheticCalculators.ts
def get_otm_strike(option_chain: list, direction: str, otm_skip: int = 0) -> Optional[dict]:
    """
    Returns the OptionData row for the target strike.
    direction: 'CE' or 'PE'
    otm_skip: 0 = ATM (from constants.ts default)
    """
    if not option_chain:
        return None
    spot = option_chain[0].get("underlying_spot_price", 0)
    if spot == 0:
        return None

    sorted_chain = sorted(option_chain, key=lambda x: x.get("strike_price", 0))

    # Find ATM index (closest to spot)
    closest_idx = 0
    min_diff = float("inf")
    for i, row in enumerate(sorted_chain):
        diff = abs(row.get("strike_price", 0) - spot)
        if diff < min_diff:
            min_diff = diff
            closest_idx = i

    if direction == "CE":
        target_idx = min(len(sorted_chain) - 1, closest_idx + otm_skip)
    else:
        target_idx = max(0, closest_idx - otm_skip)

    return sorted_chain[target_idx]


# ── computeAllIndicators ───────────────────────────────────────────────────────
# Source: useStrategyBot.ts calls computeAllIndicators(candles, optionChain)
def compute_all_indicators(candles: List[Candle], option_chain: list) -> dict:
    """
    Returns the full IndicatorsResult dict used throughout the bot.
    Supertrend and VWAP are computed but NOT used in V4 or scoring (confirmed from source).
    """
    ema_result = compute_ema_signal(candles)
    adx_result = compute_adx(candles)
    rsi_result = compute_rsi(candles)
    stoch_result = compute_stochastic(candles)
    bb_result = compute_bollinger(candles)
    atr_result = compute_atr(candles)
    pcr_result = compute_pcr(option_chain)

    return {
        "ema": ema_result["signal"],          # 'Buy' | 'Sell' | 'Hold'
        "ema_fast": ema_result["fast_ema"],
        "ema_slow": ema_result["slow_ema"],
        "adx": adx_result["signal"],          # 'Buy' | 'Sell' | 'Hold'
        "adx_value": adx_result["adx"],
        "plus_di": adx_result["plus_di"],
        "minus_di": adx_result["minus_di"],
        "rsi": rsi_result["signal"],          # 'Buy' | 'Sell' | 'Hold'
        "rsi_value": rsi_result["value"],
        "stochastic": stoch_result["signal"], # 'Buy' | 'Sell' | 'Hold'
        "stoch_k": stoch_result["k"],
        "stoch_d": stoch_result["d"],
        "bollinger": bb_result["signal"],     # 'Buy' | 'Sell' | 'Hold'
        "bb_upper": bb_result["upper"],
        "bb_lower": bb_result["lower"],
        "bb_mid": bb_result["mid"],
        "atr_label": atr_result["label"],     # 'High' | 'Low' | 'Normal'
        "atr_value": atr_result["value"],
        "atr_pct": atr_result["pct"],
        "pcrValue": pcr_result["value"],
        "pcr_signal": pcr_result["signal"],
    }
