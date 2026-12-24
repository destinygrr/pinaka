# ─── market_service.py ────────────────────────────────────────────────────────
# Source: app/client/src/lib/marketService.ts
# 1:1 port of all fetch functions to direct Upstox REST API calls.
import requests
import logging
import urllib.parse
import datetime
import time
from typing import Optional
from config import (
    UPSTOX_API_BASE,
    UNDERLYING_INSTRUMENT_KEYS,
    VIX_INSTRUMENT_KEY,
    MARKET_DATA_NSE_FO_INDEX_FUTURES,
    MARKET_DATA_NSE_EQ_CASH,
    NIFTY50_INSTRUMENT_KEYS,
    OTM_SKIP,
)
from indicators import compute_all_indicators, get_otm_strike
from v3_sentiment import (
    evaluate_global_sentiment,
    evaluate_nifty_sentiment_from_advance_count,
    evaluate_pcr,
    get_v3_signal,
)
from synthetic_calculators import (
    compute_mmi,
    compute_proxy_flow,
    compute_proxy_valuation,
    compute_straddle_iv,
    resolve_contract_lot_size,
)
from vrd_signals import classify_news

# ── FIX 1: Corrected GLOBAL_QUOTE_KEYS ────────────────────────────────────────
# Keys taken from Upstox Global Instruments file (global.json.gz).
# Only GLOBAL_INDEX|SGX NIFTY matched before, so 7 of 8 keys failed.
GLOBAL_QUOTE_KEYS = {
    "GLOBAL_INDEX|^DJI":       "DOW JONES",
    "GLOBAL_INDEX|^GSPC":      "S&P 500",
    "GLOBAL_INDEX|^N225":      "NIKKEI 225",
    "GLOBAL_INDEX|^HSI":       "HANG SENG",
    "GLOBAL_INDEX|^FTSE":      "FTSE 100",
    "GLOBAL_INDEX|SGX NIFTY":  "GIFT NIFTY",
    "GLOBAL_INDICATOR|BZUSD":  "BRENT OIL",
    "GLOBAL_INDICATOR|USDINR": "USD/INR",
}

def _headers(token: str) -> dict:
    return {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    }

# ── HTTP helper with retry ────────────────────────────────────────────────────
# Upstox drops connections intermittently (ConnectionResetError 104).
# Retry each GET up to 3 times with a short backoff.
RETRY_ATTEMPTS    = 3
RETRY_BACKOFF_SEC = 0.75
RETRY_STATUS_CODES = (429, 500, 502, 503, 504)

def _get(token: str, url: str, params: Optional[dict] = None, timeout: int = 10):
    """GET with retry on connection errors and temporary server errors."""
    last_err = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            resp = requests.get(
                url,
                params=params,
                headers=_headers(token),
                timeout=timeout,
            )
            if resp.status_code in RETRY_STATUS_CODES and attempt < RETRY_ATTEMPTS:
                last_err = f"HTTP {resp.status_code}"
                logging.debug(f"GET {url} -> {last_err}; retry {attempt}/{RETRY_ATTEMPTS}")
                time.sleep(RETRY_BACKOFF_SEC * attempt)
                continue
            return resp
        except requests.exceptions.RequestException as e:
            last_err = e
            if attempt < RETRY_ATTEMPTS:
                logging.debug(f"GET {url} error: {e}; retry {attempt}/{RETRY_ATTEMPTS}")
                time.sleep(RETRY_BACKOFF_SEC * attempt)
                continue
    if isinstance(last_err, Exception):
        raise last_err
    raise requests.exceptions.RetryError(
        f"GET {url} failed after {RETRY_ATTEMPTS} attempts: {last_err}"
    )

def _ist_today() -> str:
    """Today's date in IST as YYYY-MM-DD."""
    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    return datetime.datetime.now(ist).strftime("%Y-%m-%d")

# ── fetch VIX ─────────────────────────────────────────────────────────────────
def fetch_vix(token: str) -> Optional[float]:
    """
    Source: marketService.ts → fetchGlobalMarketData → API_MARKET_VIX
    GET /v2/market-quote/quotes?instrument_key=NSE_INDEX|India VIX
    """
    try:
        url = f"{UPSTOX_API_BASE}/market-quote/quotes"
        resp = _get(
            token,
            url,
            params={"instrument_key": VIX_INSTRUMENT_KEY},
            timeout=10,
        )
        if resp.status_code != 200:
            logging.warning(f"VIX fetch HTTP {resp.status_code}")
            return None
        data = resp.json().get("data", {})
        key = VIX_INSTRUMENT_KEY.replace("|", ":")
        return data.get(key, {}).get("last_price")
    except Exception as e:
        logging.error(f"fetch_vix error: {e}")
        return None

# ── fetch FII ─────────────────────────────────────────────────────────────────
def fetch_fii(token: str) -> Optional[dict]:
    """
    Source: marketService.ts → fetchGlobalMarketData → API_MARKET_FII
    GET /v2/market/fii?data_type=NSE_FO|INDEX_FUTURES&interval=1D
    """
    try:
        url = f"{UPSTOX_API_BASE}/market/fii"
        resp = _get(
            token,
            url,
            params={"data_type": MARKET_DATA_NSE_FO_INDEX_FUTURES, "interval": "1D"},
            timeout=10,
        )
        if resp.status_code != 200:
            logging.warning(f"FII fetch HTTP {resp.status_code}")
            return None
        return resp.json()
    except Exception as e:
        logging.error(f"fetch_fii error: {e}")
        return None

# ── fetch DII ─────────────────────────────────────────────────────────────────
def fetch_dii(token: str) -> Optional[dict]:
    """
    Source: marketService.ts → fetchGlobalMarketData → API_MARKET_DII
    GET /v2/market/dii?data_type=NSE_EQ|CASH&interval=1D
    """
    try:
        url = f"{UPSTOX_API_BASE}/market/dii"
        resp = _get(
            token,
            url,
            params={"data_type": MARKET_DATA_NSE_EQ_CASH, "interval": "1D"},
            timeout=10,
        )
        if resp.status_code != 200:
            logging.warning(f"DII fetch HTTP {resp.status_code}")
            return None
        return resp.json()
    except Exception as e:
        logging.error(f"fetch_dii error: {e}")
        return None

# ── fetch News ────────────────────────────────────────────────────────────────
def fetch_news(token: str, instrument_keys: str) -> list:
    """
    Source: marketService.ts → fetchGlobalMarketData → API_MARKET_NEWS
    GET /v2/news?category=instrument_keys&instrument_keys={keys}
    """
    try:
        url = f"{UPSTOX_API_BASE}/news"
        resp = _get(
            token,
            url,
            params={"category": "instrument_keys", "instrument_keys": instrument_keys},
            timeout=10,
        )
        if resp.status_code != 200:
            return []
        raw = resp.json().get("data") or {}
        if isinstance(raw, list):
            return raw
        return [item for sublist in raw.values() for item in sublist]
    except Exception as e:
        logging.error(f"fetch_news error: {e}")
        return []

# ── fetch Global Indices ───────────────────────────────────────────────────────
# Upstox quote API rejects GLOBAL_INDICATOR keys (BZUSD, USDINR) with
# "Invalid instrument key" (open Upstox issue). Use Yahoo Finance for these two.
YAHOO_FALLBACK = {
    "BRENT OIL": "BZ=F",
    "USD/INR":   "INR=X",
}

def _fetch_yahoo_quote(symbol: str) -> Optional[dict]:
    """Last price and previous close from Yahoo Finance chart API."""
    try:
        resp = requests.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
            params={"interval": "1m", "range": "1d"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=8,
        )
        if resp.status_code != 200:
            logging.debug(f"Yahoo {symbol} HTTP {resp.status_code}")
            return None
        meta = (
            (resp.json().get("chart", {}).get("result") or [{}])[0].get("meta", {})
        )
        last = meta.get("regularMarketPrice")
        prev = meta.get("chartPreviousClose") or meta.get("previousClose") or 0
        if not last:
            return None
        return {"last_price": float(last), "prev_close": float(prev or 0)}
    except Exception as e:
        logging.debug(f"Yahoo {symbol} error: {e}")
        return None

def fetch_global_indices(token: str) -> dict:
    """
    Source: marketService.ts → fetchMarket → global indices block
    FIX: fetch each key individually — a single bad key causes HTTP 400 for the whole batch.
    """
    items      = []
    gift_nifty = None
    for instrument_key, friendly_name in GLOBAL_QUOTE_KEYS.items():
        try:
            url  = f"{UPSTOX_API_BASE}/market-quote/quotes"
            resp = _get(
                token,
                url,
                params={"instrument_key": instrument_key},
                timeout=8,
            )
            if resp.status_code != 200:
                logging.debug(f"global key {instrument_key} HTTP {resp.status_code} — skipping")
                continue
            raw         = resp.json().get("data", {})
            response_key = instrument_key.replace("|", ":")
            quote       = raw.get(response_key)
            if not quote:
                if raw:
                    quote = next(iter(raw.values()))
            if not quote:
                continue
            last_price = quote.get("last_price", 0) or 0
            ohlc       = quote.get("ohlc", {}) or {}
            prev_close = ohlc.get("close", 0) or 0
            change_per = (
                round(((last_price - prev_close) / prev_close) * 100, 2)
                if prev_close > 0 else 0.0
            )
            item = {
                "name":       friendly_name,
                "last_price": last_price,
                "change_per": change_per,
            }
            items.append(item)
            if friendly_name == "GIFT NIFTY":
                gift_nifty = last_price
        except Exception as e:
            logging.debug(f"global key {instrument_key} error: {e} — skipping")
            continue

    # Fill the keys Upstox rejects with Yahoo Finance prices
    resolved = {item["name"] for item in items}
    for name, yahoo_symbol in YAHOO_FALLBACK.items():
        if name in resolved:
            continue
        fb = _fetch_yahoo_quote(yahoo_symbol)
        if not fb:
            continue
        last_price, prev_close = fb["last_price"], fb["prev_close"]
        change_per = (
            round(((last_price - prev_close) / prev_close) * 100, 2)
            if prev_close > 0 else 0.0
        )
        items.append({
            "name":       name,
            "last_price": last_price,
            "change_per": change_per,
        })

    if items:
        resolved = {item["name"] for item in items}
        missing  = [name for name in GLOBAL_QUOTE_KEYS.values() if name not in resolved]
        msg = f"Global indices: {len(items)}/{len(GLOBAL_QUOTE_KEYS)} keys resolved"
        if missing:
            msg += f" (missing: {', '.join(missing)})"
        logging.info(msg)
    else:
        logging.warning("Global indices: all keys failed — global sentiment will be neutral")

    return {"data": items, "giftNifty": gift_nifty}

# ── fetch Candles ──────────────────────────────────────────────────────────────
def _candle_time(candle) -> str:
    """Timestamp string of a candle in dict or Upstox array form."""
    if isinstance(candle, dict):
        return str(candle.get("time") or candle.get("timestamp") or "")
    if isinstance(candle, (list, tuple)) and candle:
        return str(candle[0] or "")
    return ""

def fetch_candles_intraday(token: str, instrument_key: str, interval: str = "1minute") -> list:
    """
    Source: marketService.ts → fetchMarket → API_MARKET_CANDLES_INTRADAY
    GET /v2/historical-candle/intraday/{instrument_key}/{interval}
    """
    try:
        encoded_key = urllib.parse.quote(instrument_key, safe="")
        url         = f"{UPSTOX_API_BASE}/historical-candle/intraday/{encoded_key}/{interval}"
        resp        = _get(token, url, timeout=10)
        if resp.status_code != 200:
            logging.warning(f"candles HTTP {resp.status_code}: {resp.text[:300]}")
            return []
        body    = resp.json()
        candles = body.get("data", {}).get("candles") or []
        if not candles:
            logging.debug(
                f"Candles 200 but empty (normal before 9:15 AM IST) — "
                f"top-level keys: {list(body.keys())} | "
                f"data keys: {list(body.get('data', {}).keys()) if isinstance(body.get('data'), dict) else type(body.get('data')).__name__}"
            )
        # Upstox returns candles newest-first (e.g. 15:15 before 14:45).
        # Sort oldest-first so candles[-1] is the latest candle.
        if candles:
            try:
                candles = sorted(candles, key=_candle_time)
            except Exception as e:
                logging.debug(f"candle sort skipped: {e}")
        return candles
    except Exception as e:
        logging.error(f"fetch_candles_intraday error: {e}")
        return []

# ── fetch Breadth (Upstox market-quote — Nifty 50 constituents) ───────────────
def fetch_breadth(token: str) -> Optional[dict]:
    """
    Source: marketService.ts → fetchMarket → API_MARKET_BREADTH
    Implementation: Upstox market-quote/quotes for Nifty 50 constituent list.
    Counts advances (last_price > ohlc.close) and declines (last_price < ohlc.close).
    Returns: {advances: int, declines: int, ratio: float, total: int}
    """
    try:
        keys = ",".join(NIFTY50_INSTRUMENT_KEYS)
        url = f"{UPSTOX_API_BASE}/market-quote/quotes"
        resp = _get(
            token,
            url,
            params={"instrument_key": keys},
            timeout=15,
        )
        if resp.status_code != 200:
            logging.warning(f"breadth HTTP {resp.status_code}")
            return None
        data = resp.json().get("data", {})
        advances = 0
        declines = 0
        if data:
            first_key   = next(iter(data))
            first_quote = data[first_key]
            logging.debug(
                f"Sample breadth quote fields: "
                f"last_price={first_quote.get('last_price')} "
                f"ohlc={first_quote.get('ohlc')} "
                f"close={first_quote.get('close')} "
                f"net_change={first_quote.get('net_change')}"
            )
        for key in data:
            quote      = data[key]
            last_price = quote.get("last_price", 0) or 0
            # Previous close: prefer last_price - net_change (exact), then ohlc.close.
            net_change = quote.get("net_change")
            ohlc       = quote.get("ohlc") or {}
            if net_change is not None and last_price:
                prev_close = last_price - net_change
            else:
                prev_close = ohlc.get("close", 0) or quote.get("close", 0) or 0
            if prev_close == 0 or last_price == 0:
                continue
            if last_price > prev_close:
                advances += 1
            elif last_price < prev_close:
                declines += 1
        total = advances + declines
        ratio = advances / declines if declines > 0 else float(advances)
        logging.info(f"Breadth: {advances}↑ {declines}↓ ratio={ratio:.2f} (resolved {len(data)}/{len(NIFTY50_INSTRUMENT_KEYS)} keys)")
        return {
            "advances": advances,
            "declines": declines,
            "ratio": round(ratio, 2),
            "total": total,
        }
    except Exception as e:
        logging.error(f"fetch_breadth error: {e}")
        return None

# ── fetch Option Contracts ─────────────────────────────────────────────────────
# FIX 2: Endpoint is /v2/option/contract (singular). No top-level "expiries" key.
# Expiries extracted from data[].expiry, de-duped, sorted ascending.
def fetch_option_contracts(token: str, instrument_key: str) -> dict:
    """
    Source: marketService.ts → fetchMarket → API_MARKET_OPTION_CONTRACTS
    GET /v2/option/contract?instrument_key={key}   ← singular "contract"
    Returns: {data: [OptionContract], expiries: [str]}
    """
    try:
        url = f"{UPSTOX_API_BASE}/option/contract"
        resp = _get(
            token,
            url,
            params={"instrument_key": instrument_key},
            timeout=10,
        )
        if resp.status_code != 200:
            logging.warning(f"option contract HTTP {resp.status_code}: {resp.text[:200]}")
            return {"data": [], "expiries": []}
        body      = resp.json()
        contracts = body.get("data") or []
        # ── FIX 2: extract expiries from data[].expiry ─────────────────────
        seen     = set()
        expiries = []
        for c in contracts:
            exp = c.get("expiry")
            if exp and exp not in seen:
                seen.add(exp)
                expiries.append(exp)
        expiries.sort()
        logging.info(f"Option contracts: {len(contracts)} contracts, {len(expiries)} expiries: {expiries[:5]}")
        return {"data": contracts, "expiries": expiries}
    except Exception as e:
        logging.error(f"fetch_option_contracts error: {e}")
        return {"data": [], "expiries": []}

# ── fetch Option Chain ─────────────────────────────────────────────────────────
def fetch_option_chain(token: str, instrument_key: str, expiry_date: str) -> list:
    """
    Source: marketService.ts → fetchMarket → API_MARKET_OPTION_CHAIN
    GET /v2/option/chain?instrument_key={key}&expiry_date={date}
    Returns: list of OptionData
    """
    try:
        url = f"{UPSTOX_API_BASE}/option/chain"
        resp = _get(
            token,
            url,
            params={"instrument_key": instrument_key, "expiry_date": expiry_date},
            timeout=10,
        )
        if resp.status_code != 200:
            logging.warning(f"option chain {expiry_date} HTTP {resp.status_code}")
            return []
        return resp.json().get("data") or []
    except Exception as e:
        logging.error(f"fetch_option_chain error: {e}")
        return []

# ── fetch PCR ─────────────────────────────────────────────────────────────────
def fetch_pcr(token: str, instrument_key: str, expiry: str) -> Optional[float]:
    """
    Source: marketService.ts → fetchSymbolSentiment → API_MARKET_PCR
    GET /v2/market/pcr?instrument_key={key}&expiry={date}&date={today}&bucket_interval=60
    Response: {status, data: {pcr: float, ...}}
    """
    try:
        url = f"{UPSTOX_API_BASE}/market/pcr"
        resp = _get(
            token,
            url,
            params={
                "instrument_key": instrument_key,
                "expiry": expiry,
                "date": _ist_today(),
                "bucket_interval": 60,
            },
            timeout=10,
        )
        if resp.status_code != 200:
            logging.debug(f"PCR fetch HTTP {resp.status_code}")
            return None
        body = resp.json()
        pcr = (body.get("data") or {}).get("pcr")
        return float(pcr) if pcr is not None else None
    except Exception as e:
        logging.error(f"fetch_pcr error: {e}")
        return None

# ── fetch Max Pain ─────────────────────────────────────────────────────────────
def fetch_max_pain(token: str, instrument_key: str, expiry: str) -> Optional[float]:
    """
    Source: marketService.ts → fetchSymbolSentiment → API_MARKET_MAX_PAIN
    GET /v2/market/max-pain?instrument_key={key}&expiry={date}&date={today}&bucket_interval=60
    Response: {status, data: {max_pain: float, ...}}
    """
    try:
        url = f"{UPSTOX_API_BASE}/market/max-pain"
        resp = _get(
            token,
            url,
            params={
                "instrument_key": instrument_key,
                "expiry": expiry,
                "date": _ist_today(),
                "bucket_interval": 60,
            },
            timeout=10,
        )
        if resp.status_code != 200:
            logging.debug(f"Max pain fetch HTTP {resp.status_code}")
            return None
        return (resp.json().get("data") or {}).get("max_pain")
    except Exception as e:
        logging.error(f"fetch_max_pain error: {e}")
        return None

# ── fetchGlobalMarketData ──────────────────────────────────────────────────────
def fetch_global_market_data(token: str, primary_option_chain: list, target_symbols: list) -> dict:
    """
    Source: marketService.ts → fetchGlobalMarketData
    Returns: GlobalSentimentData {vix, fiiLongShort, fiiPositioning, newsAlerts}
    """
    instrument_keys = ",".join(
        UNDERLYING_INSTRUMENT_KEYS.get(sym, "") for sym in target_symbols
    )
    # ── VIX ───────────────────────────────────────────────────────────────────
    vix = fetch_vix(token)
    if vix is not None:
        logging.info(f"VIX={vix}")
    else:
        logging.warning("VIX returned None")
    # ── FII ───────────────────────────────────────────────────────────────────
    fii_long_short  = None
    fii_positioning = None
    fii_resp = fetch_fii(token)
    if fii_resp and fii_resp.get("data"):
        fii_data      = fii_resp["data"]
        index_futures = fii_data.get(MARKET_DATA_NSE_FO_INDEX_FUTURES) or []
        sorted_fii    = sorted(index_futures, key=lambda x: x.get("time_stamp", 0), reverse=True)
        latest_fii    = sorted_fii[0] if sorted_fii else None
        if latest_fii:
            long  = latest_fii.get("total_long_contracts", 0) or 0
            short = latest_fii.get("total_short_contracts", 0) or 0
            total = long + short
            if total > 0:
                short_pct_trend = None
                if len(sorted_fii) >= 2:
                    def get_short_pct(entry):
                        l = entry.get("total_long_contracts", 0) or 0
                        s = entry.get("total_short_contracts", 0) or 0
                        return (s / (l + s) * 100) if (l + s) > 0 else 0
                    today_short_pct    = get_short_pct(sorted_fii[0])
                    comparison_idx     = min(len(sorted_fii) - 1, 3)
                    past_short_pct     = get_short_pct(sorted_fii[comparison_idx])
                    if today_short_pct - past_short_pct > 1.5:
                        short_pct_trend = "Rising"
                    elif past_short_pct - today_short_pct > 1.5:
                        short_pct_trend = "Falling"
                    else:
                        short_pct_trend = "Stable"
                long_pct  = round((long  / total) * 100, 1)
                short_pct = round((short / total) * 100, 1)
                fii_long_short = {
                    "longPct":       long_pct,
                    "shortPct":      short_pct,
                    "shortPctTrend": short_pct_trend,
                }
                net_pos    = long - short
                short_days = 0
                for entry in sorted_fii:
                    entry_net = (entry.get("total_long_contracts", 0) or 0) - (entry.get("total_short_contracts", 0) or 0)
                    if entry_net < 0:
                        short_days += 1
                    else:
                        break
                fii_positioning = {
                    "netPosition":          net_pos,
                    "consecutiveShortDays": short_days or None,
                }
                logging.info(f"FII: L={long_pct}% S={short_pct}% ({short_pct_trend}) Net={net_pos}")

    nifty_ltp = primary_option_chain[0].get("underlying_spot_price", 0) if primary_option_chain else 0
    if not fii_long_short or not fii_positioning:
        proxy_flow = compute_proxy_flow(primary_option_chain, nifty_ltp)
        if proxy_flow["longPct"] is not None and proxy_flow["shortPct"] is not None:
            fii_long_short = {
                "longPct":       proxy_flow["longPct"],
                "shortPct":      proxy_flow["shortPct"],
                "shortPctTrend": "Stable",
            }
        fii_positioning = (
            {
                "netPosition":          proxy_flow["netPosition"],
                "consecutiveShortDays": proxy_flow["consecutiveShortDays"],
            }
            if proxy_flow["netPosition"] is not None
            else None
        )
        logging.warning("FII API unavailable; fell back to synthetic flow options estimate")
    # ── DII (logged but not used in scoring) ──────────────────────────────────
    dii_resp = fetch_dii(token)
    if dii_resp and dii_resp.get("data"):
        dii_data = dii_resp["data"]
        if isinstance(dii_data, dict):
            cash_list = dii_data.get(MARKET_DATA_NSE_EQ_CASH) or []
        elif isinstance(dii_data, list):
            cash_list = dii_data
        else:
            cash_list = []
        # Today's row can be all zeros until the EOD publish. Use the latest
        # row that has real buy/sell amounts.
        cash_rows = []
        for r in cash_list:
            try:
                buy  = float(r.get("buy_amount") or 0)
                sell = float(r.get("sell_amount") or 0)
            except (TypeError, ValueError):
                continue
            if buy != 0 or sell != 0:
                cash_rows.append((r.get("time_stamp") or 0, buy, sell))
        if cash_rows:
            ts, buy, sell = max(cash_rows, key=lambda x: x[0])
            net_cash = buy - sell
            dii_date = ""
            if isinstance(ts, (int, float)) and ts > 0:
                ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
                secs = ts / 1000 if ts > 1e11 else ts
                dii_date = datetime.datetime.fromtimestamp(secs, ist).strftime("%Y-%m-%d")
            logging.info(
                f"DII Cash Net ({dii_date}): {net_cash / 10_000_000:.2f} Cr "
                f"[buy={buy / 10_000_000:.2f} Cr, sell={sell / 10_000_000:.2f} Cr]"
            )
        else:
            logging.debug("DII cash rows are all zero — data not published yet")
    # ── News ──────────────────────────────────────────────────────────────────
    news_items  = fetch_news(token, instrument_keys)
    news_alerts = []
    if news_items:
        news_alerts = classify_news(news_items)
        logging.info(f"News: {len(news_items)} articles → {len(news_alerts)} alerts")

    return {
        "vix":           vix,
        "fiiLongShort":  fii_long_short,
        "fiiPositioning": fii_positioning,
        "newsAlerts":    news_alerts,
    }

# ── fetchSymbolSentiment ───────────────────────────────────────────────────────
def fetch_symbol_sentiment(
    token: str,
    underlying_symbol: str,
    instrument_key: str,
    option_chain: list,
    indicators: dict,
    breadth: Optional[dict],
    gift_nifty,
    global_data: dict,
) -> dict:
    """
    Source: marketService.ts → fetchSymbolSentiment
    Returns VrdData dict.
    """
    latest_expiry = option_chain[0].get("expiry", "") if option_chain else ""
    # ── PCR ───────────────────────────────────────────────────────────────────
    official_pcr   = fetch_pcr(token, instrument_key, latest_expiry)
    if official_pcr is not None:
        logging.info(f"PCR ({underlying_symbol})={official_pcr:.3f}")
    effective_pcr  = official_pcr if official_pcr is not None else indicators.get("pcrValue", 1.0)
    logging.info(f"PCR effective={effective_pcr:.3f}")
    # ── Max Pain ──────────────────────────────────────────────────────────────
    max_pain = fetch_max_pain(token, instrument_key, latest_expiry)
    if max_pain is not None:
        logging.info(f"Max Pain ({underlying_symbol})={max_pain}")
    # ── Support / Resistance walls from option chain OI ───────────────────────
    support_wall    = None
    resistance_wall = None
    if option_chain:
        max_put_oi  = -1
        max_call_oi = -1
        for strike in option_chain:
            put_oi  = (strike.get("put_options",  {}).get("market_data", {}).get("oi") or 0)
            call_oi = (strike.get("call_options", {}).get("market_data", {}).get("oi") or 0)
            if put_oi > max_put_oi:
                max_put_oi   = put_oi
                support_wall = strike.get("strike_price")
            if call_oi > max_call_oi:
                max_call_oi      = call_oi
                resistance_wall  = strike.get("strike_price")

    ltp = option_chain[0].get("underlying_spot_price", 0) if option_chain else 0
    # ── Straddle IV ───────────────────────────────────────────────────────────
    straddle_iv = compute_straddle_iv(option_chain, ltp, global_data.get("vix"))
    logging.debug(
        f"Straddle IV {underlying_symbol}: ATM IV={straddle_iv['currentIv']} "
        f"VIX={global_data.get('vix')} → {straddle_iv['percentAboveAvg']}% above avg"
    )
    # ── AD Ratio ──────────────────────────────────────────────────────────────
    ad_ratio = breadth.get("ratio") if breadth else None
    # ── Proxy Valuation (synthetic Nifty PE) ──────────────────────────────────
    proxy_value = compute_proxy_valuation(ltp, indicators, global_data.get("vix"), ad_ratio)
    proxy_pe    = {"pe": proxy_value["pe"], "label": proxy_value["label"]}
    logging.info(f"Proxy PE ({underlying_symbol})={proxy_value['pe']} ({proxy_value['label']})")
    # ── Synthetic MMI ─────────────────────────────────────────────────────────
    mmi = compute_mmi(global_data.get("vix"), indicators.get("rsi_value", 50.0), effective_pcr)
    logging.info(
        f"MMI ({underlying_symbol})={mmi['score']} ({mmi['label']}) "
        f"[vix={global_data.get('vix')} rsi={indicators.get('rsi_value', 50.0):.1f} pcr={effective_pcr:.3f}]"
    )
    # ── PCR zone ──────────────────────────────────────────────────────────────
    if effective_pcr >= 1.6:
        pcr_zone = "Overbought"
    elif effective_pcr >= 1.0:
        pcr_zone = "Bullish"
    elif effective_pcr > 0.7:
        pcr_zone = "Neutral"
    else:
        pcr_zone = "Bearish"

    return {
        "mmi": {"score": mmi["score"], "label": mmi["label"]},
        "advancesDeclines": {
            "advances": breadth["advances"],
            "declines": breadth["declines"],
            "ratio":    breadth["ratio"],
            "label":    None,
        } if breadth is not None and breadth.get("advances") is not None else None,
        "fiiLongShort":   global_data.get("fiiLongShort"),
        "fiiPositioning": global_data.get("fiiPositioning"),
        "pcr": {
            "value": round(effective_pcr, 3),
            "zone":  pcr_zone,
        } if effective_pcr > 0 else None,
        "straddleIv": {
            "elevated":       straddle_iv["percentAboveAvg"] is not None and straddle_iv["percentAboveAvg"] > 30,
            "percentAboveAvg": straddle_iv["percentAboveAvg"],
        },
        "niftyPe":       proxy_pe,
        "vix":           global_data.get("vix"),
        "giftNifty":     gift_nifty,
        "supportWall":   support_wall,
        "resistanceWall": resistance_wall,
        "maxPain":       max_pain,
        "newsAlerts":    global_data.get("newsAlerts") or [],
        "fetchedAt":     __import__("datetime").datetime.utcnow().isoformat(),
    }

# ── fetchMarket ────────────────────────────────────────────────────────────────
def fetch_market(
    token: str,
    underlying_symbol: str = "NIFTY 50",
    shared_breadth: Optional[dict] = None,
    shared_global:  Optional[dict] = None,
) -> dict:
    """
    Source: marketService.ts → fetchMarket
    Returns the per-symbol market data bundle.
    """
    target_instrument_key = UNDERLYING_INSTRUMENT_KEYS.get(underlying_symbol, "NSE_INDEX|Nifty 50")
    logging.debug(f"fetchMarket: {underlying_symbol} ({target_instrument_key})")
    # ── Candles ───────────────────────────────────────────────────────────────
    candles = fetch_candles_intraday(token, target_instrument_key, "1minute")
    if candles:
        logging.info(f"{underlying_symbol}: {len(candles)} candles loaded")
    else:
        logging.error(f"{underlying_symbol}: no candle data")
    # ── Breadth ───────────────────────────────────────────────────────────────
    breadth = shared_breadth if shared_breadth is not None else fetch_breadth(token)
    if breadth:
        logging.info(f"Breadth: {breadth['advances']}↑ {breadth['declines']}↓ ratio={breadth['ratio']}")
    else:
        logging.error("Breadth fetch failed")
    # ── Option Contracts + expiry candidates ──────────────────────────────────
    contracts_data    = fetch_option_contracts(token, target_instrument_key)
    expiry_candidates = contracts_data.get("expiries", [])[:5]
    contracts         = contracts_data.get("data", [])
    # ── Option Chain — try expiries in order, use first non-empty ─────────────
    option_chain    = []
    selected_expiry = None
    for idx, candidate in enumerate(expiry_candidates):
        chain = fetch_option_chain(token, target_instrument_key, candidate)
        if not chain and idx == 0:
            # Nearest expiry is the one we want — retry once before moving on.
            time.sleep(1.0)
            chain = fetch_option_chain(token, target_instrument_key, candidate)
        if chain:
            option_chain    = chain
            selected_expiry = candidate
            logging.info(f"{underlying_symbol}: {len(option_chain)} strikes (expiry: {candidate})")
            break
        else:
            logging.warning(f"{underlying_symbol}: expiry {candidate} returned empty chain")
    if not option_chain:
        logging.error(f"{underlying_symbol}: no option chain loaded")
    # ── Global Indices ─────────────────────────────────────────────────────────
    if shared_global is not None:
        global_result = shared_global
    else:
        global_result = fetch_global_indices(token)
    global_indices   = global_result.get("data", [])
    gift_nifty       = global_result.get("giftNifty")
    global_sentiment = evaluate_global_sentiment(global_indices)
    logging.info(f"Global sentiment: {global_sentiment}")
    # ── V3 ────────────────────────────────────────────────────────────────────
    v3              = "hold"
    nifty_sentiment = "neutral"
    pcr_zone        = "neutral"
    if breadth and breadth.get("advances") is not None:
        nifty_sentiment = evaluate_nifty_sentiment_from_advance_count(breadth["advances"])
    total_put_oi  = sum(
        (row.get("put_options",  {}).get("market_data", {}).get("oi") or 0)
        for row in option_chain
    )
    total_call_oi = sum(
        (row.get("call_options", {}).get("market_data", {}).get("oi") or 0)
        for row in option_chain
    )
    if total_call_oi > 0:
        pcr_zone = evaluate_pcr(total_put_oi / total_call_oi)
    if global_indices or breadth or total_call_oi > 0:
        try:
            v3 = get_v3_signal(global_sentiment, nifty_sentiment, pcr_zone)
            logging.info(
                f"V3={v3} | global={global_sentiment} | nifty={nifty_sentiment} | pcr={pcr_zone}"
            )
        except Exception as e:
            logging.error(f"V3 compute failed: {e}")

    lot_size = resolve_contract_lot_size(contracts, selected_expiry)

    return {
        "underlyingSymbol": underlying_symbol,
        "candles":          candles,
        "optionChain":      option_chain,
        "lotSize":          lot_size,
        "expiry":           selected_expiry,
        "v3":               v3,
        "breadth":          breadth,
        "globalIndices":    global_indices,
        "giftNifty":        gift_nifty,
    }

# ── fetchMarketForSymbols ──────────────────────────────────────────────────────
def fetch_market_for_symbols(token: str, symbols: list) -> dict:
    """
    Source: marketService.ts → fetchMarketForSymbols
    Breadth and global indices fetched once and shared across symbols.
    """
    shared_breadth = fetch_breadth(token)
    shared_global  = fetch_global_indices(token)
    result = {}
    for sym in symbols:
        try:
            result[sym] = fetch_market(
                token,
                underlying_symbol=sym,
                shared_breadth=shared_breadth,
                shared_global=shared_global,
            )
        except Exception as e:
            logging.error(f"fetch_market failed for {sym}: {e}")
    return result
