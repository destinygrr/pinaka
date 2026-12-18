# ─── synthetic_calculators.py ─────────────────────────────────────────────────
# Source: app/client/src/lib/syntheticCalculators.ts
# 1:1 port. No additions.

from typing import Optional


def evaluate_nifty_sentiment_from_advance_count(advances) -> str:
    """
    Source: syntheticCalculators.ts → evaluateNiftySentimentFromAdvanceCount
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


def get_lot_size_for_symbol(symbol: str, default_hint: int = 0) -> int:
    """
    Source: syntheticCalculators.ts → getLotSizeForSymbol
    """
    if default_hint and default_hint > 0:
        return default_hint
    if not symbol:
        return 1
    upper = symbol.upper()

    # Index Options & Futures
    if "BANKNIFTY" in upper or "NIFTY BANK" in upper:
        return 30
    if "FINNIFTY" in upper or "NIFTY FIN SERVICE" in upper or "FIN SERVICE" in upper:
        return 60
    if "MIDCPNIFTY" in upper or "NIFTY MID SELECT" in upper or "MIDCAP" in upper:
        return 120
    if "NIFTYNXT50" in upper or "NEXT50" in upper:
        return 10
    if "SENSEX" in upper or "BSX" in upper:
        return 10
    if "BANKEX" in upper:
        return 15
    if "NIFTY 50" in upper or "NIFTY" in upper:
        return 65

    # NSE Stock F&O
    if "RELIANCE" in upper:
        return 250
    if "INFY" in upper or "INFOSYS" in upper:
        return 400
    if "TCS" in upper:
        return 175
    if "HDFCBANK" in upper:
        return 550
    if "ICICIBANK" in upper:
        return 700
    if "SBIN" in upper:
        return 1500
    if "AXISBANK" in upper:
        return 625
    if "KOTAKBANK" in upper:
        return 400
    if "TATAMOTORS" in upper:
        return 1425
    if "TATASTEEL" in upper:
        return 5500
    if "BHARTIARTL" in upper:
        return 475
    if "LT" in upper or "LARSEN" in upper:
        return 300
    if "ITC" in upper:
        return 1600
    if "MARUTI" in upper:
        return 100
    if "BAJFINANCE" in upper:
        return 125
    if "BAJAJFINSV" in upper:
        return 500
    if "WIPRO" in upper:
        return 1500
    if "HCLTECH" in upper:
        return 700
    if "TECHM" in upper:
        return 600
    if "SUNPHARMA" in upper:
        return 700
    if "TITAN" in upper:
        return 175
    if "ULTRACEMCO" in upper:
        return 100
    if "ASIANPAINT" in upper:
        return 200
    if "NESTLEIND" in upper:
        return 250
    if "POWERGRID" in upper:
        return 3600
    if "NTPC" in upper:
        return 3000
    if "ONGC" in upper:
        return 3850
    if "COALINDIA" in upper:
        return 2100

    return default_hint if default_hint and default_hint > 0 else 1


def compute_mmi(vix: Optional[float], rsi_value: float, pcr_value: float) -> dict:
    """
    Source: syntheticCalculators.ts → computeMMI
    Returns: {score: int, label: str}
    """
    if vix is None:
        vix_score = 50
    elif vix > 25:
        vix_score = 10
    elif vix > 20:
        vix_score = 25
    elif vix > 16:
        vix_score = 40
    elif vix > 13:
        vix_score = 55
    elif vix > 10:
        vix_score = 70
    else:
        vix_score = 80

    if rsi_value < 30:
        rsi_score = 15
    elif rsi_value < 40:
        rsi_score = 30
    elif rsi_value < 50:
        rsi_score = 45
    elif rsi_value < 60:
        rsi_score = 55
    elif rsi_value < 70:
        rsi_score = 65
    else:
        rsi_score = 80

    if pcr_value > 1.5:
        pcr_score = 20
    elif pcr_value > 1.0:
        pcr_score = 35
    elif pcr_value > 0.8:
        pcr_score = 55
    elif pcr_value > 0.6:
        pcr_score = 65
    else:
        pcr_score = 80

    score = round(vix_score * 0.4 + rsi_score * 0.3 + pcr_score * 0.3)

    if score < 25:
        label = "Extreme Fear"
    elif score < 40:
        label = "Fear"
    elif score < 55:
        label = "Neutral"
    elif score < 70:
        label = "Greed"
    else:
        label = "Extreme Greed"

    return {"score": score, "label": label}


def pick_best_option_contract(
    chain: list,
    direction: str,
    otm_skip: int = 0,
) -> Optional[dict]:
    """
    Source: syntheticCalculators.ts → pickBestOptionContract
    Returns dict with keys: strike, instrumentKey, tradingSymbol, price, lotSize
    or None if not found.
    """
    if not chain:
        return None
    spot = chain[0].get("underlying_spot_price", 0)
    if spot == 0:
        return None

    sorted_chain = sorted(chain, key=lambda x: x.get("strike_price", 0))

    # Find ATM index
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

    selected_row = sorted_chain[target_idx]
    if not selected_row:
        return None

    if direction == "CE":
        opt = selected_row.get("call_options", {})
    else:
        opt = selected_row.get("put_options", {})

    if not opt or not opt.get("instrument_key"):
        return None

    trading_symbol = opt.get("trading_symbol") or f"{direction}_{selected_row.get('strike_price')}"
    price = opt.get("market_data", {}).get("ltp", 0)
    lot_size = get_lot_size_for_symbol("NIFTY 50")

    return {
        "strike": selected_row.get("strike_price"),
        "instrumentKey": opt.get("instrument_key"),
        "tradingSymbol": trading_symbol,
        "price": price,
        "lotSize": lot_size,
    }


def compute_proxy_flow(option_chain: list, nifty_ltp: float) -> dict:
    """
    Source: syntheticCalculators.ts → computeProxyFlow
    Used as FII fallback when Upstox FII API fails.
    Derives synthetic FII long/short from option chain OI.
    """
    if not option_chain:
        return {
            "longPct": None, "shortPct": None,
            "netPosition": None, "consecutiveShortDays": None,
        }

    total_call_oi = sum(
        (row.get("call_options", {}).get("market_data", {}).get("oi") or 0)
        for row in option_chain
    )
    total_put_oi = sum(
        (row.get("put_options", {}).get("market_data", {}).get("oi") or 0)
        for row in option_chain
    )
    total_oi = total_call_oi + total_put_oi
    if total_oi == 0:
        return {
            "longPct": None, "shortPct": None,
            "netPosition": None, "consecutiveShortDays": None,
        }

    # Calls = long bias (bullish), Puts = short bias (bearish) proxy
    long_pct = round((total_call_oi / total_oi) * 100, 1)
    short_pct = round((total_put_oi / total_oi) * 100, 1)
    net_position = total_call_oi - total_put_oi

    return {
        "longPct": long_pct,
        "shortPct": short_pct,
        "netPosition": net_position,
        "consecutiveShortDays": 0,
    }


def compute_proxy_valuation(
    ltp: float,
    indicators: dict,
    vix: Optional[float],
    ad_ratio: Optional[float],
) -> dict:
    """
    Source: syntheticCalculators.ts → computeProxyValuation
    Returns synthetic Nifty PE proxy: {pe: float, label: str}
    """
    # Base PE from LTP (Nifty 50 EPS proxy ~800)
    base_eps = 800.0
    base_pe = ltp / base_eps if base_eps > 0 else 21.5

    # Adjust for RSI
    rsi = indicators.get("rsi_value", 50.0)
    rsi_adj = 0.0
    if rsi > 70:
        rsi_adj = 1.5
    elif rsi > 60:
        rsi_adj = 0.5
    elif rsi < 30:
        rsi_adj = -1.5
    elif rsi < 40:
        rsi_adj = -0.5

    # Adjust for VIX
    vix_adj = 0.0
    if vix is not None:
        if vix > 25:
            vix_adj = -2.0
        elif vix > 20:
            vix_adj = -1.0
        elif vix < 12:
            vix_adj = 1.0

    # Adjust for AD ratio
    ad_adj = 0.0
    if ad_ratio is not None:
        if ad_ratio >= 2.0:
            ad_adj = 0.5
        elif ad_ratio < 0.5:
            ad_adj = -0.5

    pe = round(base_pe + rsi_adj + vix_adj + ad_adj, 1)

    if pe > 28:
        label = "Overvalued"
    elif pe >= 24:
        label = "Fair"
    elif pe >= 18:
        label = "Reasonable"
    else:
        label = "Undervalued"

    return {"pe": pe, "label": label}


def compute_straddle_iv(
    option_chain: list,
    ltp: float,
    vix: Optional[float],
) -> dict:
    """
    Source: syntheticCalculators.ts → computeStraddleIV
    Returns: {currentIv: float|None, percentAboveAvg: float|None, elevated: bool}
    Uses VIX as the IV baseline (since ATM IV ≈ VIX for index options).
    """
    if not option_chain or ltp == 0:
        return {"currentIv": None, "percentAboveAvg": None, "elevated": False}

    # Find ATM row
    sorted_chain = sorted(option_chain, key=lambda x: x.get("strike_price", 0))
    closest_row = min(sorted_chain, key=lambda x: abs(x.get("strike_price", 0) - ltp), default=None)
    if not closest_row:
        return {"currentIv": None, "percentAboveAvg": None, "elevated": False}

    call_iv = closest_row.get("call_options", {}).get("market_data", {}).get("iv")
    put_iv = closest_row.get("put_options", {}).get("market_data", {}).get("iv")

    if call_iv and put_iv:
        current_iv = (call_iv + put_iv) / 2
    elif call_iv:
        current_iv = call_iv
    elif put_iv:
        current_iv = put_iv
    else:
        # Fallback: use VIX as IV baseline
        current_iv = vix

    if current_iv is None:
        return {"currentIv": None, "percentAboveAvg": None, "elevated": False}

    # Average IV baseline = VIX (index options ATM IV ≈ VIX)
    avg_iv = vix if vix else current_iv
    if avg_iv and avg_iv > 0:
        pct_above = ((current_iv - avg_iv) / avg_iv) * 100
    else:
        pct_above = None

    elevated = pct_above is not None and pct_above > 30

    return {
        "currentIv": current_iv,
        "percentAboveAvg": pct_above,
        "elevated": elevated,
    }


def resolve_contract_lot_size(contracts: list, expiry: Optional[str]) -> Optional[int]:
    """
    Source: marketService.ts → resolveContractLotSize
    """
    if not contracts:
        return None
    contract = next((c for c in contracts if c.get("expiry") == expiry), contracts[0])
    lot_size_raw = contract.get("lot_size") or contract.get("minimum_lot")
    if lot_size_raw is None:
        return None
    lot_size = int(lot_size_raw)
    return lot_size if lot_size > 0 else None
