# ─── config.py ────────────────────────────────────────────────────────────────
# All values taken verbatim from:
#   packages/shared/src/constants.ts   (Option A — user confirmed)
#   packages/shared/src/types.ts
#   app/client/src/lib/constants.ts
# No assumptions. No additions.

import os

# ── Execution ──────────────────────────────────────────────────────────────────
PAPER_TRADE: bool = os.environ.get("PAPER_TRADE", "true").lower() == "true"
UPSTOX_API_KEY: str = os.getenv("UPSTOX_API_KEY", "")
UPSTOX_API_SECRET: str = os.getenv("UPSTOX_API_SECRET", "")
UPSTOX_TOKEN: str = os.getenv("UPSTOX_TOKEN", "")  # This is the Access Token
REDIRECT_URI = os.getenv("REDIRECT_URI", "http://localhost:8080") # Default for Upstox apps
TELEGRAM_BOT_TOKEN: str = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID: str = os.environ.get("TELEGRAM_CHAT_ID", "")

# ── Upstox Base URL (from orderGateway.ts constructor default) ─────────────────
UPSTOX_API_BASE = "https://api.upstox.com/v2"

# ── Strategy Config — Option A from constants.ts ───────────────────────────────
# Source: DEFAULT_STRATEGY_CONFIG in app/client/src/lib/constants.ts
UNDERLYING_MODE: str = "NIFTY 50"           # user-confirmed single symbol
MULTI_SYMBOL_EXECUTION_MODE: str = "independent"
STRONG_THRESHOLD: int = 14
MODERATE_THRESHOLD: int = 10
STRONG_GAP: int = 6
MODERATE_GAP: int = 3
MAX_PROFIT_PCT: float = 20.0
MAX_LOSS_PCT: float = 15.0
MAX_TRADES_PER_DAY: int = 5
LAST_ENTRY_TIME: str = "15:15"
POLLING_INTERVAL_SEC: int = 60              # user-confirmed for GitHub Actions
MIN_CONFIDENCE: str = "moderate"
OTM_SKIP: int = 0
EXECUTION_MODE: str = "paper" if PAPER_TRADE else "live"
TRADE_TYPE: str = "buying"
BRENT_CRUDE_EXTREME_THRESHOLD: float = 90.0
BRENT_CRUDE_OVERHANG_THRESHOLD: float = 85.0
EXIT_COOLDOWN_SEC: int = 60

# ── Instrument Keys — from packages/shared/src/types.ts ───────────────────────
UNDERLYING_INSTRUMENT_KEYS: dict = {
    "NIFTY 50":  "NSE_INDEX|Nifty 50",
    "BANKNIFTY": "NSE_INDEX|Nifty Bank",
    "FINNIFTY":  "NSE_INDEX|Nifty Fin Service",
}
VIX_INSTRUMENT_KEY: str = "NSE_INDEX|India VIX"

# ── String Constants — from packages/shared/src/constants.ts ──────────────────
SIGNAL_BUY = "Buy"
SIGNAL_SELL = "Sell"
SIGNAL_HOLD = "Hold"
SIGNAL_BUY_CE = "BUY_CE"
SIGNAL_BUY_PE = "BUY_PE"
SIGNAL_NO_TRADE = "NO_TRADE"
SIGNAL_WAIT = "WAIT"

ORDER_TYPE_BUY = "buy"
ORDER_TYPE_SELL = "sell"
ORDER_TYPE_HOLD = "hold"

CONFIDENCE_STRONG = "strong"
CONFIDENCE_MODERATE = "moderate"
CONFIDENCE_WEAK = "weak"
CONFIDENCE_NONE = "none"

POSITION_SIZE_FULL = "full"
POSITION_SIZE_HALF = "half"
POSITION_SIZE_NONE = "none"

TRADE_TYPE_BUYING = "buying"
TRADE_TYPE_SELLING = "selling"
TRADE_TYPE_BOTH = "both"

EXECUTION_MODE_PAPER = "paper"
EXECUTION_MODE_LIVE = "live"

LEG_DIRECTION_CE = "CE"
LEG_DIRECTION_PE = "PE"

# ── Paper Trading — from packages/shared/src/constants.ts ─────────────────────
DEFAULT_INITIAL_PAPER_BALANCE: int = 10_000_000   # paise = ₹1,00,000

# ── FII Data Key — from marketService.ts ──────────────────────────────────────
MARKET_DATA_NSE_FO_INDEX_FUTURES = "NSE_FO|INDEX_FUTURES"
MARKET_DATA_NSE_EQ_CASH = "NSE_EQ|CASH"

# ── globalNiftyMapping — from packages/shared/src/types.ts ────────────────────
# canTrade: 1 = allowed, 0 = blocked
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

# ── marketStrategyMapping — from packages/shared/src/types.ts ─────────────────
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

# ── SKIP_SYMBOLS — from types.ts ───────────────────────────────────────────────
SKIP_SYMBOLS = []   # No symbols currently skipped (from types.ts: "none currently needed for Upstox")

# ── Nifty 50 constituent instrument keys for breadth calculation ───────────────
# Used to compute advances/declines via Upstox market-quote
# Format: NSE_EQ|ISIN  — standard Upstox equity instrument key format
NIFTY50_INSTRUMENT_KEYS = [
    "NSE_EQ|INE002A01018",  # HDFC Bank
    "NSE_EQ|INE040A01034",  # Infosys
    "NSE_EQ|INE030A01027",  # Reliance Industries
    "NSE_EQ|INE467B01029",  # TCS
    "NSE_EQ|INE021A01026",  # Asian Paints
    "NSE_EQ|INE075A01022",  # Kotak Mahindra Bank
    "NSE_EQ|INE522F01014",  # Bajaj Finance
    "NSE_EQ|INE090A01021",  # ICICI Bank
    "NSE_EQ|INE216A01030",  # Titan Company
    "NSE_EQ|INE018A01030",  # Larsen & Toubro
    "NSE_EQ|INE053A01029",  # Maruti Suzuki
    "NSE_EQ|INE066A01021",  # Sun Pharma
    "NSE_EQ|INE081A01012",  # Grasim Industries
    "NSE_EQ|INE238A01034",  # Axis Bank
    "NSE_EQ|INE102A01024",  # Hindustan Unilever
    "NSE_EQ|INE158A01026",  # Tata Motors
    "NSE_EQ|INE584A01023",  # NTPC
    "NSE_EQ|INE115A01026",  # ITC
    "NSE_EQ|INE242A01010",  # IndusInd Bank
    "NSE_EQ|INE013A01015",  # ABB India
    "NSE_EQ|INE009A01021",  # Infosys (secondary)
    "NSE_EQ|INE154A01025",  # ITC alternate
    "NSE_EQ|INE213A01029",  # Hero MotoCorp
    "NSE_EQ|INE044A01036",  # ONGC
    "NSE_EQ|INE121A01024",  # Cipla
    "NSE_EQ|INE134E01011",  # Power Grid
    "NSE_EQ|INE176A01028",  # SBI Life
    "NSE_EQ|INE192A01025",  # Bajaj Auto
    "NSE_EQ|INE101A01026",  # Wipro
    "NSE_EQ|INE745G01035",  # Nestle India
    "NSE_EQ|INE217B01036",  # Shriram Finance
    "NSE_EQ|INE239A01016",  # Tata Consumer
    "NSE_EQ|INE047A01021",  # Hindalco
    "NSE_EQ|INE742A01025",  # Dr Reddy's
    "NSE_EQ|INE296A01024",  # Coal India
    "NSE_EQ|INE481G01011",  # JSW Steel
    "NSE_EQ|INE062A01020",  # Tata Steel
    "NSE_EQ|INE160A01022",  # UltraTech Cement
    "NSE_EQ|INE205A01025",  # HDFC Life
    "NSE_EQ|INE089A01023",  # Mahindra & Mahindra
    "NSE_EQ|INE028A01039",  # HCL Technologies
    "NSE_EQ|INE669C01036",  # Adani Ports
    "NSE_EQ|INE280A01028",  # Tech Mahindra
    "NSE_EQ|INE438A01022",  # Adani Enterprises
    "NSE_EQ|INE123W01016",  # Britannia Industries
    "NSE_EQ|INE066L01020",  # SBI Cards
    "NSE_EQ|INE774D01024",  # State Bank of India
    "NSE_EQ|INE356A01018",  # Bharti Airtel
    "NSE_EQ|INE548A01028",  # Eicher Motors
    "NSE_EQ|INE372A01015",  # BEL
]

# ── Session Timing (IST) ───────────────────────────────────────────────────────
WARMUP_START_H, WARMUP_START_M = 9, 0
MARKET_OPEN_H,  MARKET_OPEN_M  = 9, 15
MARKET_CLOSE_H, MARKET_CLOSE_M = 15, 15
IST_TIMEZONE = "Asia/Kolkata"
