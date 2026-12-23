# alerts/telegram.py
"""
All Telegram alert functions for PINAKA bot.

Bot display name  : PINAKA
Alert style       : Rich structured blocks matching the reference design
Daily limit spam  : send_daily_limit_alert deliberately REMOVED —
                    main.py suppresses it with a one-shot flag instead
Trail SL trigger  : ₹1,150 per lot  (₹2,300 for 2 lots / strong signal)
                    premium trigger  = entry + (1150 / lot_size)
                    total MTM shown  = 1150 × num_lots
"""

import os
import requests
from datetime import datetime
import pytz

BOT_NAME = "PINAKA"
IST      = pytz.timezone("Asia/Kolkata")


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _now_ist() -> str:
    """Return current IST time formatted as  09:15 am IST"""
    return datetime.now(IST).strftime("%I:%M %p IST").lstrip("0")


def _send(text: str) -> None:
    token   = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        print("[TELEGRAM] Missing credentials — skipping.")
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=10,
        )
        if resp.status_code != 200:
            print(f"[TELEGRAM] HTTP {resp.status_code}: {resp.text}")
    except Exception as exc:
        print(f"[TELEGRAM] Exception: {exc}")


def _sep() -> str:
    return "━━━━━━━━━━━━━━━━━━━━━━━"


def _div() -> str:
    return "─" * 40


# ─────────────────────────────────────────────────────────────────────────────
# 1. ENTRY SIGNAL
# ─────────────────────────────────────────────────────────────────────────────

def send_signal_entry_alert(
    *,
    underlying: str,
    signal: str,            # "BUY_CE" or "BUY_PE"
    confidence: str,        # "strong" or "moderate"
    bull_score: int,
    bear_score: int,
    spot_price: float,
    strike: int,
    option_type: str,       # "CE" or "PE"
    premium: float,
    qty: int,
    lot_size: int,
    delta: float,
    score_breakdown: dict,  # {label: (score_int, reason_str)}
) -> None:

    direction_label = "CALL" if option_type == "CE" else "PUT"
    conf_label      = confidence.upper()
    conf_star       = "⭐⭐" if confidence == "strong" else "⭐"
    display_score   = bear_score if option_type == "PE" else bull_score

    sl_premium      = round(premium * 0.85, 2)
    target_premium  = round(premium * 1.20, 2)
    lot_cost        = round(premium * lot_size, 0)

    # Trail SL: ₹1,150 per lot — premium gap = 1150 / lot_size (always same gap)
    num_lots         = qty // lot_size                           # 1 or 2
    trail_mtm_total  = 1150 * num_lots                           # ₹1,150 or ₹2,300
    trail_trigger    = round(premium + (trail_mtm_total / qty), 2)
    # simplifies to: premium + (1150 / lot_size) — same premium level always

    abs_delta = abs(delta) if delta and delta != 0 else 0.50

    # Approximate spot levels via delta
    if option_type == "PE":
        spot_sl     = round(spot_price + (premium - sl_premium)     / abs_delta)
        spot_target = round(spot_price - (target_premium - premium) / abs_delta)
        spot_trail  = round(spot_price - (trail_trigger  - premium) / abs_delta)
    else:
        spot_sl     = round(spot_price - (premium - sl_premium)     / abs_delta)
        spot_target = round(spot_price + (target_premium - premium) / abs_delta)
        spot_trail  = round(spot_price + (trail_trigger  - premium) / abs_delta)

    sl_pts     = abs(int(spot_price - spot_sl))
    target_pts = abs(int(spot_price - spot_target))
    trail_pts  = abs(int(spot_price - spot_trail))

    # Score breakdown block
    breakdown_lines = ""
    for label, (sc, reason) in score_breakdown.items():
        sign = f"+{sc}" if sc > 0 else str(sc)
        breakdown_lines += f"\n{label:<12}: {sign:<5} ({reason})"

    text = (
        f"🎯 {BOT_NAME} — ENTRY SIGNAL\n"
        f"{_sep()}\n"
        f"Signal     : BUY {option_type} ({direction_label})\n"
        f"Confidence : {conf_label} {conf_star}\n"
        f"Score      : {display_score} / 27\n"
        f"{_sep()}\n"
        f"Spot Price : ₹{spot_price:,.2f}\n"
        f"Strike     : {strike} {option_type} (ATM)\n"
        f"Premium    : ₹{premium}  │  1 Lot Cost: ₹{lot_cost:,.0f}\n"
        f"Delta      : {delta:.3f} (live from Upstox)\n"
        f"{_sep()}\n"
        f"Stop Loss  : ₹{sl_premium} (15% loss on ₹{premium})\n"
        f"            📍 ≈ Approx Spot SL    : {spot_sl:,.0f} ({sl_pts} pts)\n"
        f"            Exit if premium ₹{sl_premium} OR spot ≈ {spot_sl:,.0f}\n"
        f"{_sep()}\n"
        f"Target     : ₹{target_premium} (20% profit on ₹{premium})\n"
        f"            📍 ≈ Approx Spot Target : {spot_target:,.0f} ({target_pts} pts)\n"
        f"─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─\n"
        f"Trail SL   : When premium hits ₹{trail_trigger} "
        f"(₹{trail_mtm_total:,} MTM / {qty} qty)\n"
        f"            📍 ≈ Approx Spot Trail  : {spot_trail:,.0f} ({trail_pts} pts)\n"
        f"            → Move SL to entry ₹{premium} at that point\n"
        f"            → Exit fully at 20% target\n"
        f"{_sep()}\n"
        f"📊 Score Breakdown:{breakdown_lines}\n"
        f"{_sep()}\n"
        f"⏰ Entry    : {_now_ist()}\n"
        f"⚠️  Exit by 3:15 PM IST\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 2. TRAIL SL ACTIVATED
# ─────────────────────────────────────────────────────────────────────────────

def send_trail_sl_alert(
    *,
    underlying: str,
    strike: int,
    option_type: str,
    entry_premium: float,
    current_premium: float,
    qty: int,
    lot_size: int,
    target_premium: float,
) -> None:

    num_lots        = qty // lot_size
    trail_mtm_total = 1150 * num_lots
    mtm_actual      = round((current_premium - entry_premium) * qty, 2)

    text = (
        f"🟡 {BOT_NAME} — TRAIL SL ACTIVATED\n"
        f"{_sep()}\n"
        f"Strike     : {strike} {option_type} (ATM)\n"
        f"{_sep()}\n"
        f"Entry Premium  : ₹{entry_premium}\n"
        f"Current Premium: ₹{current_premium}\n"
        f"MTM Profit     : ₹{mtm_actual:,.0f} ({qty} qty)\n"
        f"{_sep()}\n"
        f"✅ ACTION : Move SL to entry ₹{entry_premium}\n"
        f"            (No loss possible now!)\n"
        f"Trail Triggered : ₹{trail_mtm_total:,} MTM / {qty} qty\n"
        f"Target still    : ₹{target_premium} (20%)\n"
        f"{_sep()}\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 3. EXIT  (TARGET / SL / TRAIL-SL / V4 / V3 / BREADTH / EOD)
# ─────────────────────────────────────────────────────────────────────────────

def send_exit_alert(
    *,
    underlying: str,
    option_type: str,       # "CE" or "PE"
    reason: str,            # "TARGET_HIT" | "SL_HIT" | "TRAIL_SL_HIT" |
                            # "V4_REVERSAL" | "V3_REVERSAL" |
                            # "BREADTH_EXIT" | "EOD"
    strike: int,
    entry_premium: float,
    exit_premium: float,
    pnl_pct: float,
    pnl_inr: float,
    qty: int,
    sl_level: float = None,
) -> None:

    is_profit = pnl_inr >= 0

    if reason == "TARGET_HIT":
        heading = f"🟢 {BOT_NAME} — TARGET HIT!"
        body = (
            f"✅ 20% TARGET HIT!\n"
            f"MTM Profit     : ₹{abs(pnl_inr):,.2f} ({qty} qty)"
        )

    elif reason == "SL_HIT":
        heading = f"🔴 {BOT_NAME} — STOP LOSS HIT!"
        sl_line = f"SL Level       : ₹{sl_level}\n" if sl_level else ""
        body = (
            f"{sl_line}"
            f"❌ STOP LOSS HIT!\n"
            f"MTM Loss       : ₹{abs(pnl_inr):,.2f} ({qty} qty)"
        )

    elif reason == "TRAIL_SL_HIT":
        heading = f"🟡 {BOT_NAME} — TRAIL SL HIT (Break-Even Exit)"
        body = (
            f"ℹ️  Exited at break-even (trail SL moved to entry)\n"
            f"MTM Result     : ₹{pnl_inr:,.2f} ({qty} qty)"
        )

    elif reason == "V4_REVERSAL":
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — V4 SIGNAL REVERSAL EXIT"
        body    = (
            f"⚠️  V4 indicator reversed direction\n"
            f"MTM            : ₹{pnl_inr:,.2f} ({qty} qty)"
        )

    elif reason == "V3_REVERSAL":
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — V3 SENTIMENT REVERSAL EXIT"
        body    = (
            f"⚠️  V3 sentiment reversed direction\n"
            f"MTM            : ₹{pnl_inr:,.2f} ({qty} qty)"
        )

    elif reason == "BREADTH_EXIT":
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — BREADTH EXIT"
        body    = (
            f"⚠️  Market breadth reversed\n"
            f"MTM            : ₹{pnl_inr:,.2f} ({qty} qty)"
        )

    elif reason == "EOD":
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — EOD EXIT (3:15 PM)"
        body    = (
            f"ℹ️  End-of-day forced exit\n"
            f"MTM            : ₹{pnl_inr:,.2f} ({qty} qty)"
        )

    else:
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — EXIT ({reason})"
        body    = f"MTM            : ₹{pnl_inr:,.2f} ({qty} qty)"

    text = (
        f"{heading}\n"
        f"{_sep()}\n"
        f"Strike     : {strike} {option_type} (ATM)\n"
        f"{_sep()}\n"
        f"Entry Premium  : ₹{entry_premium}\n"
        f"Exit Premium   : ₹{exit_premium}\n"
        f"{_sep()}\n"
        f"{body}\n"
        f"{_sep()}\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 4. EOD SUMMARY
# ─────────────────────────────────────────────────────────────────────────────

def send_eod_summary_alert(
    *,
    underlying: str,
    total_trades: int,
    wins: int,
    losses: int,
    total_pnl_inr: float,
    paper: bool,
) -> None:

    mode  = "PAPER" if paper else "LIVE"
    emoji = "🟢" if total_pnl_inr >= 0 else "🔴"

    text = (
        f"📋 {BOT_NAME} — EOD SUMMARY ({mode})\n"
        f"{_sep()}\n"
        f"Underlying  : {underlying}\n"
        f"Total Trades: {total_trades}\n"
        f"✅ Wins     : {wins}   ❌ Losses: {losses}\n"
        f"{_sep()}\n"
        f"{emoji} Net PnL    : ₹{total_pnl_inr:,.2f}\n"
        f"{_sep()}\n"
        f"⏰ Time     : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 5. WARM-UP COMPLETE
# ─────────────────────────────────────────────────────────────────────────────

def send_warmup_complete_alert(*, underlying: str) -> None:
    text = (
        f"🟢 {BOT_NAME} — WARM-UP COMPLETE\n"
        f"{_sep()}\n"
        f"Underlying : {underlying}\n"
        f"Status     : Active polling started (every 60 s)\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 6. VIX HARD BLOCK  (fires once per session, not every tick)
# ─────────────────────────────────────────────────────────────────────────────

def send_vix_blocked_alert(*, vix: float, reason: str) -> None:
    text = (
        f"🚫 {BOT_NAME} — VIX BLOCK\n"
        f"{_sep()}\n"
        f"VIX        : {vix}\n"
        f"Reason     : {reason}\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 7. ERROR
# ─────────────────────────────────────────────────────────────────────────────

def send_error_alert(*, context: str, error: str) -> None:
    text = (
        f"⛔ {BOT_NAME} — ERROR\n"
        f"{_sep()}\n"
        f"Context    : {context}\n"
        f"Error      : {error}\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# DELIBERATELY REMOVED:
#   send_daily_limit_alert()
#   Reason: was firing every 60 s after limit hit, flooding Telegram.
#   Fix: main.py uses a one-shot boolean flag; daily limit is
#        reported only in the EOD summary.
# ─────────────────────────────────────────────────────────────────────────────
