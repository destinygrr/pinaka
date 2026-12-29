# ─── config.py ────────────────────────────────────────────────────────────────
# All values taken verbatim from:
#   packages/shared/src/constants.ts   (Option A — user confirmed)
#   packages/shared/src/types.ts
#   app/client/src/lib/constants.ts
# No assumptions. No additions.
import os

# ── Execution ──────────────────────────────────────────────────────────────────
PAPER_TRADE        = os.getenv("PAPER_TRADE", "true").lower() == "true"
UPSTOX_API_KEY     = os.getenv("UPSTOX_API_KEY", "")
UPSTOX_API_SECRET  = os.getenv("UPSTOX_API_SECRET", "")
UPSTOX_TOKEN       = os.getenv("UPSTOX_TOKEN", "")   # Access Token
REDIRECT_URI       = os.getenv("REDIRECT_URI", "http://localhost:8080")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")

# ── Upstox Base URL ────────────────────────────────────────────────────────────
UPSTOX_API_BASE = "https://api.upstox.com/v2"

# ── Strategy Config — Option A from constants.ts ───────────────────────────────
UNDERLYING_MODE:               str   = "NIFTY 50"
MULTI_SYMBOL_EXECUTION_MODE:   str   = "independent"
STRONG_THRESHOLD:              int   = 14
MODERATE_THRESHOLD:            int   = 10
STRONG_GAP:                    int   = 6
MODERATE_GAP:                  int   = 3
MAX_PROFIT_PCT:                float = 20.0
MAX_LOSS_PCT:                  float = 15.0
MAX_TRADES_PER_DAY:            int   = 2          # Trade 1 + Trade 2 only
LAST_ENTRY_TIME:               str   = "15:00"
POLLING_INTERVAL_SEC:          int   = 60
MIN_CONFIDENCE:                str   = "moderate"
OTM_SKIP:                      int   = 0
EXECUTION_MODE:                str   = "paper" if PAPER_TRADE else "live"
TRADE_TYPE:                    str   = "buying"
BRENT_CRUDE_EXTREME_THRESHOLD: float = 90.0
BRENT_CRUDE_OVERHANG_THRESHOLD:float = 85.0
EXIT_COOLDOWN_SEC:             int   = 60

# ── Trade 1 / Trade 2 paper engine ────────────────────────────────────────────
# Rules from REPO_LOGIC_NOTES: depth VWAP fills, Trade 1/2, charges, journal.
def _read_trade2_extended_target() -> float:
    raw = os.getenv("TRADE2_EXTENDED_TARGET", "0.40").strip()
    try:
        val = round(float(raw), 2)
    except ValueError:
        return 0.40
    return val if val in (0.25, 0.30, 0.35, 0.40) else 0.40


def _env_bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().upper() in ("YES", "TRUE", "1")


MAX_TRADES_DAY:                int   = 2      # fixed by rules
TARGET_PCT:                    float = 0.20
SL_PCT:                        float = 0.15
MTM_PROFIT_TRIGGER_INR:        float = 1100.0
MAX_SPREAD_PCT:                float = 1.0
MAX_DAILY_LOSS:                float = float(os.getenv("MAX_DAILY_LOSS", "3000"))
TRADE2_EXTENDED_TARGET:        float = _read_trade2_extended_target()
TRADE2_EXIT_H, TRADE2_EXIT_M   = 14, 45
SIGNAL_CHECK_INTERVAL_SEC:     int   = 60
MONITOR_INTERVAL_SEC:          int   = 15
LOTS:                          int   = int(os.getenv("LOTS", "1"))
STARTING_CAPITAL:              float = float(os.getenv("STARTING_CAPITAL", "20000"))
BLOCK_REPEAT_SIGNAL:           bool  = _env_bool("BLOCK_REPEAT_SIGNAL", "YES")
ALLOW_REENTRY:                 bool  = _env_bool("ALLOW_REENTRY", "NO")
MARKET_DEPTH_MAX_AGE_SEC:      int   = 10
# Expiry-day rule: buy next-week expiry ATM strike; entries start 09:30 IST
EXPIRY_DAY_ENTRY_H:            int   = 9
EXPIRY_DAY_ENTRY_M:            int   = 30
# WebSocket feed (V3) + paper fill timing
WS_STALE_SEC:                  float = 3.0    # silent stream -> REST fallback
WS_FALLBACK_POLL_SEC:          float = 1.0    # REST poll rate during fallback
WS_FIRST_TICK_WAIT_SEC:        float = 1.5    # wait for first WS tick on entry
ORDER_DELAY_MS:                int   = int(os.getenv("ORDER_DELAY_MS", "500"))
UPSTOX_V3_BASE:                str   = "https://api.upstox.com/v3"
UPSTOX_ACCESS_TOKEN:           str   = os.getenv("UPSTOX_ACCESS_TOKEN", "") or UPSTOX_TOKEN
PAPER_TELEGRAM_BOT_TOKEN:      str   = (
    os.getenv("PAPER_TELEGRAM_BOT_TOKEN", "") or TELEGRAM_BOT_TOKEN
)
PAPER_TELEGRAM_CHAT_ID:        str   = (
    os.getenv("PAPER_TELEGRAM_CHAT_ID", "") or TELEGRAM_CHAT_ID
)


def validate_config() -> None:
    """Rules validation: max trades per day must be 2."""
    if MAX_TRADES_DAY != 2:
        raise ValueError(f"MAX_TRADES_DAY must be 2 (got {MAX_TRADES_DAY})")
    if TRADE2_EXTENDED_TARGET not in (0.25, 0.30, 0.35, 0.40):
        raise ValueError(
            f"TRADE2_EXTENDED_TARGET must be 0.25/0.30/0.35/0.40 "
            f"(got {TRADE2_EXTENDED_TARGET})"
        )

# ── Instrument Keys ────────────────────────────────────────────────────────────
UNDERLYING_INSTRUMENT_KEYS: dict = {
    "NIFTY 50":  "NSE_INDEX|Nifty 50",
    "BANKNIFTY": "NSE_INDEX|Nifty Bank",
    "FINNIFTY":  "NSE_INDEX|Nifty Fin Service",
}
VIX_INSTRUMENT_KEY: str = "NSE_INDEX|India VIX"

# ── String Constants ───────────────────────────────────────────────────────────
SIGNAL_BUY      = "Buy"
SIGNAL_SELL     = "Sell"
SIGNAL_HOLD     = "Hold"
SIGNAL_BUY_CE   = "BUY_CE"
SIGNAL_BUY_PE   = "BUY_PE"
SIGNAL_NO_TRADE = "NO_TRADE"
SIGNAL_WAIT     = "WAIT"

ORDER_TYPE_BUY  = "buy"
ORDER_TYPE_SELL = "sell"
ORDER_TYPE_HOLD = "hold"

CONFIDENCE_STRONG   = "strong"
CONFIDENCE_MODERATE = "moderate"
CONFIDENCE_WEAK     = "weak"
CONFIDENCE_NONE     = "none"

POSITION_SIZE_FULL = "full"
POSITION_SIZE_HALF = "half"
POSITION_SIZE_NONE = "none"

TRADE_TYPE_BUYING  = "buying"
TRADE_TYPE_SELLING = "selling"
TRADE_TYPE_BOTH    = "both"

EXECUTION_MODE_PAPER = "paper"
EXECUTION_MODE_LIVE  = "live"

LEG_DIRECTION_CE = "CE"
LEG_DIRECTION_PE = "PE"

# ── Paper Trading ──────────────────────────────────────────────────────────────
DEFAULT_INITIAL_PAPER_BALANCE: int = 10_000_000   # paise = ₹1,00,000

# ── FII Data Keys ──────────────────────────────────────────────────────────────
MARKET_DATA_NSE_FO_INDEX_FUTURES = "NSE_FO|INDEX_FUTURES"
MARKET_DATA_NSE_EQ_CASH          = "NSE_EQ|CASH"

# ── globalNiftyMapping ────────────────────────────────────────────────────────
GLOBAL_NIFTY_MAPPING = [
    {"globalSentiment": "bearish",  "marketSentiment": "very bullish",  "canTrade": 0},
    {"globalSentiment": "bearish",  "marketSentiment": "bullish",        "canTrade": 0},
    {"globalSentiment": "bearish",  "marketSentiment": "neutral",        "canTrade": 1},
    {"globalSentiment": "bearish",  "marketSentiment": "bearish",        "canTrade": 1},
    {"globalSentiment": "bearish",  "marketSentiment": "very bearish",   "canTrade": 1},
    {"globalSentiment": "neutral",  "marketSentiment": "very bullish",   "canTrade": 1},
    {"globalSentiment": "neutral",  "marketSentiment": "bullish",        "canTrade": 1},
    {"globalSentiment": "neutral",  "marketSentiment": "neutral",        "canTrade": 1},
    {"globalSentiment": "neutral",  "marketSentiment": "bearish",        "canTrade": 1},
    {"globalSentiment": "neutral",  "marketSentiment": "very bearish",   "canTrade": 1},
    {"globalSentiment": "bullish",  "marketSentiment": "very bullish",   "canTrade": 1},
    {"globalSentiment": "bullish",  "marketSentiment": "bullish",        "canTrade": 1},
    {"globalSentiment": "bullish",  "marketSentiment": "neutral",        "canTrade": 1},
    {"globalSentiment": "bullish",  "marketSentiment": "bearish",        "canTrade": 0},
    {"globalSentiment": "bullish",  "marketSentiment": "very bearish",   "canTrade": 0},
]

# ── marketStrategyMapping ─────────────────────────────────────────────────────
MARKET_STRATEGY_MAPPING = [
    {"marketSentiment": "very bullish",  "putCallRatio": "overbought", "orderType": "buy"},
    {"marketSentiment": "bullish",       "putCallRatio": "overbought", "orderType": "buy"},
    {"marketSentiment": "neutral",       "putCallRatio": "overbought", "orderType": "buy"},
    {"marketSentiment": "bearish",       "putCallRatio": "overbought", "orderType": "buy"},
    {"marketSentiment": "very bearish",  "putCallRatio": "overbought", "orderType": "buy"},
    {"marketSentiment": "very bullish",  "putCallRatio": "buy",        "orderType": "buy"},
    {"marketSentiment": "bullish",       "putCallRatio": "buy",        "orderType": "buy"},
    {"marketSentiment": "neutral",       "putCallRatio": "buy",        "orderType": "buy"},
    {"marketSentiment": "bearish",       "putCallRatio": "buy",        "orderType": "buy"},
    {"marketSentiment": "very bearish",  "putCallRatio": "buy",        "orderType": "buy"},
    {"marketSentiment": "very bullish",  "putCallRatio": "neutral",    "orderType": "buy"},
    {"marketSentiment": "bullish",       "putCallRatio": "neutral",    "orderType": "buy"},
    {"marketSentiment": "neutral",       "putCallRatio": "neutral",    "orderType": "hold"},
    {"marketSentiment": "bearish",       "putCallRatio": "neutral",    "orderType": "sell"},
    {"marketSentiment": "very bearish",  "putCallRatio": "neutral",    "orderType": "sell"},
    {"marketSentiment": "very bullish",  "putCallRatio": "sell",       "orderType": None},
    {"marketSentiment": "bullish",       "putCallRatio": "sell",       "orderType": None},
    {"marketSentiment": "neutral",       "putCallRatio": "sell",       "orderType": "sell"},
    {"marketSentiment": "bearish",       "putCallRatio": "sell",       "orderType": "sell"},
    {"marketSentiment": "very bearish",  "putCallRatio": "sell",       "orderType": "sell"},
    {"marketSentiment": "very bullish",  "putCallRatio": "oversold",   "orderType": "buy"},
    {"marketSentiment": "bullish",       "putCallRatio": "oversold",   "orderType": "buy"},
    {"marketSentiment": "neutral",       "putCallRatio": "oversold",   "orderType": "buy"},
    {"marketSentiment": "bearish",       "putCallRatio": "oversold",   "orderType": "buy"},
    {"marketSentiment": "very bearish",  "putCallRatio": "oversold",   "orderType": "buy"},
]

# ── SKIP_SYMBOLS ───────────────────────────────────────────────────────────────
SKIP_SYMBOLS = []

# ── Nifty 50 constituent instrument keys for breadth calculation ───────────────
NIFTY50_INSTRUMENT_KEYS = [
    "NSE_EQ|INE423A01024",   # Adani Enterprises
    "NSE_EQ|INE742F01042",   # Adani Ports & SEZ
    "NSE_EQ|INE437A01024",   # Apollo Hospitals
    "NSE_EQ|INE021A01026",   # Asian Paints
    "NSE_EQ|INE238A01034",   # Axis Bank
    "NSE_EQ|INE917I01010",   # Bajaj Auto
    "NSE_EQ|INE296A01032",   # Bajaj Finance
    "NSE_EQ|INE918I01026",   # Bajaj Finserv
    "NSE_EQ|INE263A01024",   # Bharat Electronics (BEL)
    "NSE_EQ|INE397D01024",   # Bharti Airtel
    "NSE_EQ|INE118H01025",   # BSE Ltd
    "NSE_EQ|INE059A01026",   # Cipla
    "NSE_EQ|INE522F01014",   # Coal India
    "NSE_EQ|INE089A01031",   # Dr. Reddy's Laboratories
    "NSE_EQ|INE066A01021",   # Eicher Motors
    "NSE_EQ|INE758T01015",   # Eternal (Zomato)
    "NSE_EQ|INE047A01021",   # Grasim Industries
    "NSE_EQ|INE860A01027",   # HCL Technologies
    "NSE_EQ|INE040A01034",   # HDFC Bank
    "NSE_EQ|INE795G01014",   # HDFC Life Insurance
    "NSE_EQ|INE038A01020",   # Hindalco Industries
    "NSE_EQ|INE030A01027",   # Hindustan Unilever
    "NSE_EQ|INE090A01021",   # ICICI Bank
    "NSE_EQ|INE646L01027",   # IndiGo (InterGlobe Aviation)
    "NSE_EQ|INE009A01021",   # Infosys
    "NSE_EQ|INE154A01025",   # ITC
    "NSE_EQ|INE758E01017",   # Jio Financial Services
    "NSE_EQ|INE019A01038",   # JSW Steel
    "NSE_EQ|INE237A01036",   # Kotak Mahindra Bank
    "NSE_EQ|INE018A01030",   # Larsen & Toubro
    "NSE_EQ|INE101A01026",   # Mahindra & Mahindra
    "NSE_EQ|INE585B01010",   # Maruti Suzuki
    "NSE_EQ|INE027H01010",   # Max Healthcare
    "NSE_EQ|INE239A01024",   # Nestle India
    "NSE_EQ|INE733E01010",   # NTPC
    "NSE_EQ|INE752E01010",   # Power Grid Corporation
    "NSE_EQ|INE002A01018",   # Reliance Industries
    "NSE_EQ|INE123W01016",   # SBI Life Insurance
    "NSE_EQ|INE217B01036",   # Shriram Finance
    "NSE_EQ|INE062A01020",   # State Bank of India
    "NSE_EQ|INE044A01036",   # Sun Pharmaceutical Industries
    "NSE_EQ|INE467B01029",   # TCS
    "NSE_EQ|INE192R01011",   # Tata Consumer Products
    "NSE_EQ|INE155A01022",   # Tata Motors Passenger Vehicles (TMPV)
    "NSE_EQ|INE081A01020",   # Tata Steel
    "NSE_EQ|INE669C01036",   # Tech Mahindra
    "NSE_EQ|INE280A01028",   # Titan Company
    "NSE_EQ|INE849A01020",   # Trent
    "NSE_EQ|INE481G01011",   # UltraTech Cement
    "NSE_EQ|INE075A01022",   # Wipro
]

# ── Session Timing (IST) ───────────────────────────────────────────────────────
WARMUP_START_H, WARMUP_START_M = 9, 0
MARKET_OPEN_H,  MARKET_OPEN_M  = 9, 15
MARKET_CLOSE_H, MARKET_CLOSE_M = 15, 15
IST_TIMEZONE = "Asia/Kolkata"
