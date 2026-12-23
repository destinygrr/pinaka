# config.py
import os

# ─── Mode ────────────────────────────────────────────────────────────────────
PAPER_TRADE = os.getenv("PAPER_TRADE", "true").lower() == "true"

# ─── Underlying ──────────────────────────────────────────────────────────────
UNDERLYING_MODE = "NIFTY 50"

UNDERLYING_INSTRUMENT_KEYS = {
    "NIFTY 50":  "NSE_INDEX|Nifty 50",
    "BANKNIFTY": "NSE_INDEX|Nifty Bank",
    "FINNIFTY":  "NSE_INDEX|Nifty Fin Service",
}

VIX_INSTRUMENT_KEY = "NSE_INDEX|India VIX"
BRENT_CRUDE_KEY    = "GLOBAL_INDICATOR|Oil (Brent)"

# ─── Lot sizes ───────────────────────────────────────────────────────────────
LOT_SIZES = {
    "NIFTY 50":    65,
    "BANKNIFTY":   30,
    "FINNIFTY":    60,
    "MIDCPNIFTY": 120,
}

# ─── Strategy constants (Option A from constants.ts) ─────────────────────────
MAX_TRADES_PER_DAY              = 3        # max 3 trades per session
MAX_PROFIT_PCT                  = 20.0
MAX_LOSS_PCT                    = 15.0
LAST_ENTRY_TIME                 = "15:15"
POLLING_INTERVAL_SEC            = 60
MIN_CONFIDENCE                  = "moderate"
OTM_SKIP                        = 0
TRADE_TYPE                      = "buying"

BRENT_CRUDE_EXTREME_THRESHOLD   = 90
BRENT_CRUDE_OVERHANG_THRESHOLD  = 85

EXIT_COOLDOWN_SEC               = 60
STRONG_THRESHOLD                = 14
MODERATE_THRESHOLD              = 10
STRONG_GAP                      = 6
MODERATE_GAP                    = 3

# Trail SL — fixed ₹1,150 per lot (₹2,300 for 2 lots)
# Premium trigger = entry + (1150 / lot_size) — same price gap always
# Total MTM trigger scales with number of lots automatically
TRAIL_SL_MTM_PER_LOT_INR        = 1150

# ─── Scoring cap ─────────────────────────────────────────────────────────────
SCORE_MAX = 27

# ─── Paper trade ─────────────────────────────────────────────────────────────
DEFAULT_INITIAL_PAPER_BALANCE   = 10_000_000   # paise = ₹1,00,000

# ─── Global quote keys ───────────────────────────────────────────────────────
GLOBAL_QUOTE_KEYS = {
    "GLOBAL_INDEX|DOW JONES":       "DOW JONES",
    "GLOBAL_INDEX|S&P":             "S&P 500",
    "GLOBAL_INDEX|NIKKEI 225":      "NIKKEI",
    "GLOBAL_INDEX|HANG SENG":       "HANG SENG",
    "GLOBAL_INDEX|FTSE 100":        "FTSE 100",
    "GLOBAL_INDEX|SGX NIFTY":       "GIFT NIFTY",
    "GLOBAL_INDICATOR|Oil (Brent)": "BRENT OIL",
    "GLOBAL_INDICATOR|USD INR":     "USD/INR",
}

# ─── Nifty 50 constituents (breadth) ─────────────────────────────────────────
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
    "NSE_EQ|INE239A01016",   # Nestle India
    "NSE_EQ|INE733E01010",   # NTPC
    "NSE_EQ|INE752E01010",   # Power Grid Corporation
    "NSE_EQ|INE002A01018",   # Reliance Industries
    "NSE_EQ|INE123W01016",   # SBI Life Insurance
    "NSE_EQ|INE217B01036",   # Shriram Finance
    "NSE_EQ|INE062A01020",   # State Bank of India
    "NSE_EQ|INE044A01036",   # Sun Pharmaceutical Industries
    "NSE_EQ|INE467B01029",   # TCS
    "NSE_EQ|INE192R01011",   # Tata Consumer Products
    "NSE_EQ|INE155A01022",   # Tata Motors
    "NSE_EQ|INE081A01020",   # Tata Steel
    "NSE_EQ|INE669C01036",   # Tech Mahindra
    "NSE_EQ|INE280A01028",   # Titan Company
    "NSE_EQ|INE849A01020",   # Trent
    "NSE_EQ|INE481G01011",   # UltraTech Cement
    "NSE_EQ|INE075A01022",   # Wipro
]

# ─── VRD fallback defaults ────────────────────────────────────────────────────
VRD_FALLBACK = {
    "mmi":                    45.0,
    "advances":               30,
    "declines":               20,
    "ad_ratio":               1.5,
    "fii_long_pct":           58.0,
    "fii_short_pct":          42.0,
    "fii_short_trend":        "Rising",
    "fii_net_position":       450.0,
    "consecutive_short_days": 0,
    "straddle_iv_above_avg":  0.0,
    "nifty_pe":               21.5,
    "vix":                    14.2,
}
