# ─── alerts/telegram.py ───────────────────────────────────────────────────────
# Telegram alert sender.
# Bot name     : PINAKA
# Alert style  : Rich structured blocks
# alert_signal_found  → silent (merged into alert_entry)
# alert_daily_limit   → silent no-op (one-shot flag in main.py prevents spam)
import requests
import logging
from datetime import datetime
import pytz
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

BOT_NAME = "PINAKA"
IST      = pytz.timezone("Asia/Kolkata")


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _now_ist() -> str:
    return datetime.now(IST).strftime("%I:%M %p IST").lstrip("0")

def _sep() -> str:
    return "━━━━━━━━━━━━━━━━━━━━━━━"

def _div() -> str:
    return "─" * 40

def _send(text: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logging.warning("Telegram not configured — skipping alert")
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        requests.post(
            url,
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"},
            timeout=10,
        )
    except Exception as e:
        logging.error(f"Telegram send error: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# 1. WARMUP COMPLETE
# ─────────────────────────────────────────────────────────────────────────────

def alert_warmup_complete() -> None:
    text = (
        f"🟢 {BOT_NAME} — WARM-UP COMPLETE\n"
        f"{_sep()}\n"
        f"Status     : Active polling started (every 60 s)\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"⚠️  Market active until 3:15 PM IST\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 2. SIGNAL FOUND — silent, merged into alert_entry below
#    Keeping function so existing main.py import does not break.
# ─────────────────────────────────────────────────────────────────────────────

def alert_signal_found(
    symbol: str,
    signal: str,
    confidence: str,
    bull: int,
    bear: int,
) -> None:
    # Intentionally silent — full details sent inside alert_entry as one message
    pass


# ─────────────────────────────────────────────────────────────────────────────
# 3. ENTRY SIGNAL  (rich PINAKA format)
# ─────────────────────────────────────────────────────────────────────────────

def alert_entry(
    symbol: str,
    direction: str,         # "CE" or "PE"
    instrument_key: str,
    price: float,
    qty: int,
    execution_mode: str,
    *,
    # optional enrichment — passed when available from main.py
    signal: str         = "",
    confidence: str     = "",
    bull_score: int     = 0,
    bear_score: int     = 0,
    spot_price: float   = 0.0,
    strike: int         = 0,
    delta: float        = 0.5,
    lot_size: int       = 65,
) -> None:

    mode_tag       = "📄 PAPER" if execution_mode == "paper" else "🔴 LIVE"
    direction_full = "CALL" if direction == "CE" else "PUT"
    conf_label     = confidence.upper() if confidence else "—"
    conf_star      = "⭐⭐" if confidence == "strong" else "⭐"
    display_score  = bear_score if direction == "PE" else bull_score

    sl_premium     = round(price * 0.85, 2)
    target_premium = round(price * 1.20, 2)
    lot_cost       = round(price * lot_size, 0)

    # Trail SL: ₹1,150 per lot — same premium gap always
    num_lots         = qty // lot_size if lot_size > 0 else 1
    trail_mtm_total  = 1150 * num_lots                           # ₹1,150 or ₹2,300
    trail_trigger    = round(price + (trail_mtm_total / qty), 2) if qty > 0 else round(price * 1.1769, 2)

    abs_delta = abs(delta) if delta and delta != 0 else 0.50

    # Approximate spot levels via delta (only shown if spot_price available)
    if spot_price > 0:
        if direction == "PE":
            spot_sl     = round(spot_price + (price - sl_premium)     / abs_delta)
            spot_target = round(spot_price - (target_premium - price) / abs_delta)
            spot_trail  = round(spot_price - (trail_trigger  - price) / abs_delta)
        else:
            spot_sl     = round(spot_price - (price - sl_premium)     / abs_delta)
            spot_target = round(spot_price + (target_premium - price) / abs_delta)
            spot_trail  = round(spot_price + (trail_trigger  - price) / abs_delta)
        sl_pts     = abs(int(spot_price - spot_sl))
        target_pts = abs(int(spot_price - spot_target))
        trail_pts  = abs(int(spot_price - spot_trail))
        spot_line  = f"Spot Price : ₹{spot_price:,.2f}\n"
        sl_spot    = (
            f"            📍 ≈ Approx Spot SL    : {spot_sl:,.0f} ({sl_pts} pts)\n"
            f"            Exit if premium ₹{sl_premium} OR spot ≈ {spot_sl:,.0f}\n"
        )
        tgt_spot   = f"            📍 ≈ Approx Spot Target : {spot_target:,.0f} ({target_pts} pts)\n"
        trail_spot = (
            f"            📍 ≈ Approx Spot Trail  : {spot_trail:,.0f} ({trail_pts} pts)\n"
        )
    else:
        spot_line  = ""
        sl_spot    = f"            Exit if premium drops to ₹{sl_premium}\n"
        tgt_spot   = ""
        trail_spot = ""

    strike_label = f"{strike} {direction} (ATM)" if strike else instrument_key

    text = (
        f"🎯 {BOT_NAME} — {mode_tag} ENTRY SIGNAL\n"
        f"{_sep()}\n"
        f"Signal     : BUY {direction} ({direction_full})\n"
        f"Confidence : {conf_label} {conf_star}\n"
        f"Score      : {display_score} / 27\n"
        f"{_sep()}\n"
        f"{spot_line}"
        f"Strike     : {strike_label}\n"
        f"Premium    : ₹{price}  │  1 Lot Cost: ₹{lot_cost:,.0f}\n"
        f"Delta      : {delta:.3f} (live from Upstox)\n"
        f"{_sep()}\n"
        f"Stop Loss  : ₹{sl_premium} (15% loss on ₹{price})\n"
        f"{sl_spot}"
        f"{_sep()}\n"
        f"Target     : ₹{target_premium} (20% profit on ₹{price})\n"
        f"{tgt_spot}"
        f"─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─\n"
        f"Trail SL   : When premium hits ₹{trail_trigger} "
        f"(₹{trail_mtm_total:,} MTM / {qty} qty)\n"
        f"{trail_spot}"
        f"            → Move SL to entry ₹{price} at that point\n"
        f"            → Exit fully at 20% target\n"
        f"{_sep()}\n"
        f"⏰ Entry    : {_now_ist()}\n"
        f"⚠️  Exit by 3:15 PM IST\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 4. TRAIL SL ACTIVATED
# ─────────────────────────────────────────────────────────────────────────────

def alert_trail_sl(
    symbol: str,
    direction: str,
    strike: int,
    entry_premium: float,
    current_premium: float,
    qty: int,
    lot_size: int,
    target_premium: float,
) -> None:
    num_lots        = qty // lot_size if lot_size > 0 else 1
    trail_mtm_total = 1150 * num_lots
    mtm_actual      = round((current_premium - entry_premium) * qty, 2)
    strike_label    = f"{strike} {direction} (ATM)" if strike else direction

    text = (
        f"🟡 {BOT_NAME} — TRAIL SL ACTIVATED\n"
        f"{_sep()}\n"
        f"Strike     : {strike_label}\n"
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
# 5. EXIT
# ─────────────────────────────────────────────────────────────────────────────

def alert_exit(
    symbol: str,
    direction: str,
    reason: str,
    entry: float,
    exit_price: float,
    pnl: float,
    execution_mode: str,
    *,
    strike: int   = 0,
    qty: int      = 0,
    sl_level: float = None,
) -> None:

    is_profit    = pnl >= 0
    strike_label = f"{strike} {direction} (ATM)" if strike else direction
    qty_label    = f"{qty} qty" if qty else ""

    if "TARGET" in reason.upper():
        heading = f"🟢 {BOT_NAME} — TARGET HIT!"
        body    = (
            f"✅ 20% TARGET HIT!\n"
            f"MTM Profit     : ₹{abs(pnl):,.2f} {qty_label}"
        )
    elif "TRAIL_SL" in reason.upper():
        heading = f"🟡 {BOT_NAME} — TRAIL SL HIT (Break-Even Exit)"
        body    = (
            f"ℹ️  Exited at break-even (SL moved to entry)\n"
            f"MTM Result     : ₹{pnl:,.2f} {qty_label}"
        )
    elif "SL" in reason.upper() or "STOP" in reason.upper():
        heading  = f"🔴 {BOT_NAME} — STOP LOSS HIT!"
        sl_line  = f"SL Level       : ₹{sl_level}\n" if sl_level else ""
        body     = (
            f"{sl_line}"
            f"❌ STOP LOSS HIT!\n"
            f"MTM Loss       : ₹{abs(pnl):,.2f} {qty_label}"
        )
    elif "V4" in reason.upper():
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — V4 REVERSAL EXIT"
        body    = f"⚠️  V4 indicator reversed\nMTM : ₹{pnl:,.2f} {qty_label}"
    elif "V3" in reason.upper():
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — V3 SENTIMENT EXIT"
        body    = f"⚠️  V3 sentiment reversed\nMTM : ₹{pnl:,.2f} {qty_label}"
    elif "BREADTH" in reason.upper():
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — BREADTH EXIT"
        body    = f"⚠️  Market breadth reversed\nMTM : ₹{pnl:,.2f} {qty_label}"
    elif "EOD" in reason.upper() or "CUTOFF" in reason.upper() or "15:15" in reason:
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — EOD EXIT (3:15 PM)"
        body    = f"ℹ️  End-of-day forced exit\nMTM : ₹{pnl:,.2f} {qty_label}"
    else:
        emoji   = "🟢" if is_profit else "🔴"
        heading = f"{emoji} {BOT_NAME} — EXIT ({reason})"
        body    = f"MTM : ₹{pnl:,.2f} {qty_label}"

    text = (
        f"{heading}\n"
        f"{_sep()}\n"
        f"Strike     : {strike_label}\n"
        f"{_sep()}\n"
        f"Entry Premium  : ₹{entry}\n"
        f"Exit Premium   : ₹{exit_price}\n"
        f"{_sep()}\n"
        f"{body}\n"
        f"{_sep()}\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 6. DAILY LIMIT — silent no-op
#    One-shot flag in main.py ensures this is called at most once per session.
#    Keeping function so existing main.py import does not break.
# ─────────────────────────────────────────────────────────────────────────────

def alert_daily_limit(symbol: str, max_trades: int) -> None:
    # Intentionally silent — daily limit reported in EOD summary only.
    # main.py one-shot flag ensures this function is called at most once anyway.
    pass


# ─────────────────────────────────────────────────────────────────────────────
# 7. HARD STOP
# ─────────────────────────────────────────────────────────────────────────────

def alert_hard_stop(reasons: list) -> None:
    reasons_text = "\n".join(f"• {r}" for r in reasons) if reasons else "—"
    text = (
        f"🛑 {BOT_NAME} — HARD STOP\n"
        f"{_sep()}\n"
        f"{reasons_text}\n"
        f"{_sep()}\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 8. ERROR
# ─────────────────────────────────────────────────────────────────────────────

def alert_error(msg: str) -> None:
    text = (
        f"⛔ {BOT_NAME} — ERROR\n"
        f"{_sep()}\n"
        f"{msg}\n"
        f"{_sep()}\n"
        f"⏰ Time    : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)


# ─────────────────────────────────────────────────────────────────────────────
# 9. EOD SUMMARY
# ─────────────────────────────────────────────────────────────────────────────

def alert_eod_summary(
    trades_count: int,
    total_pnl: float,
    paper_balance: int,
) -> None:
    emoji = "🟢" if total_pnl >= 0 else "🔴"
    text = (
        f"📋 {BOT_NAME} — EOD SUMMARY\n"
        f"{_sep()}\n"
        f"Trades Today   : {trades_count}\n"
        f"{emoji} Total PnL    : ₹{total_pnl:,.2f}\n"
        f"Paper Balance  : ₹{paper_balance/100:,.2f}\n"
        f"{_sep()}\n"
        f"⏰ Time        : {_now_ist()}\n"
        f"{_div()}"
    )
    _send(text)
