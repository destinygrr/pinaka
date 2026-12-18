# ─── vrd_signals.py ───────────────────────────────────────────────────────────
# Source: app/client/src/lib/vrdSignals.ts
# classifyNews only — scoring logic is in strategy_engine.py

import hashlib
from datetime import datetime, timezone, timedelta


# ── News Classification ────────────────────────────────────────────────────────
# Source: vrdSignals.ts → classifyNews (exact keywords and severity rules)

MACRO_KEYWORDS = [
    "fed", "fomc", "rbi", "interest rate", "inflation",
    "cpi", "gdp", "war", "geopolitical", "budget", "crude oil", "brent",
]
EARNINGS_KEYWORDS = [
    "earnings", "q1", "q2", "q3", "q4", "net profit", "dividend",
    "quarterly results", "earnings results", "financial results",
]

# HIGH: 'war' (not 'price war'/'trade war') OR 'escalate' OR 'rate hike'
#       OR 'shock' OR 'crash' OR 3+ matches
# MEDIUM: 'earnings' OR 'profit' OR 'quarterly results' OR 2+ matches
HIGH_SEVERITY_KEYWORDS = ["escalate", "rate hike", "shock", "crash"]
MEDIUM_SEVERITY_KEYWORDS = ["earnings", "profit", "quarterly results"]


def _is_war_mention(text: str) -> bool:
    """
    Source: vrdSignals.ts — 'war' but NOT 'price war' or 'trade war'
    """
    idx = text.find("war")
    while idx != -1:
        prefix = text[max(0, idx - 7):idx].strip().lower()
        if not (prefix.endswith("price") or prefix.endswith("trade")):
            return True
        idx = text.find("war", idx + 1)
    return False


def _classify_severity(text: str, match_count: int, category: str) -> str:
    """
    Source: vrdSignals.ts severity rules.
    """
    lower = text.lower()
    if _is_war_mention(lower):
        return "HIGH"
    for kw in HIGH_SEVERITY_KEYWORDS:
        if kw in lower:
            return "HIGH"
    if match_count >= 3:
        return "HIGH"
    if match_count >= 2:
        return "MEDIUM"
    for kw in MEDIUM_SEVERITY_KEYWORDS:
        if kw in lower:
            return "MEDIUM"
    return "LOW"


def classify_news(news_items: list) -> list:
    """
    Source: vrdSignals.ts → classifyNews
    - Time filter: last 24 hours only
    - De-duplicate by MD5 of headline
    Returns list of NewsAlert dicts.
    """
    seen_hashes = set()
    alerts = []
    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(hours=24)

    for item in news_items:
        headline = item.get("title") or item.get("headline") or ""
        if not headline:
            continue

        # De-duplicate
        h = hashlib.md5(headline.encode()).hexdigest()
        if h in seen_hashes:
            continue
        seen_hashes.add(h)

        # Time filter
        pub_str = item.get("published_at") or item.get("publishedAt") or ""
        if pub_str:
            try:
                pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                if pub_dt < cutoff:
                    continue
            except Exception:
                pass

        lower = headline.lower()

        # Determine category
        macro_matches = sum(1 for kw in MACRO_KEYWORDS if kw in lower)
        earnings_matches = sum(1 for kw in EARNINGS_KEYWORDS if kw in lower)

        if macro_matches == 0 and earnings_matches == 0:
            continue

        if macro_matches >= earnings_matches:
            category = "MACRO"
            match_count = macro_matches
        else:
            category = "EARNINGS"
            match_count = earnings_matches

        severity = _classify_severity(lower, match_count, category)
        if severity == "LOW":
            continue

        alerts.append({
            "headline": headline,
            "category": category,
            "severity": severity,
            "publishedAt": pub_str,
        })

    return alerts
