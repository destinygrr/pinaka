# ─── telegram_paper.py ───────────────────────────────────────────────────────
# Telegram alerts for the paper engine (section 5.2).
# Uses PAPER_TELEGRAM_BOT_TOKEN / PAPER_TELEGRAM_CHAT_ID.
# All Python alerts: started, entry_filled, trade2_stage, exited,
# daily_loss_limit, eod_summary, weekly CSV document, 30-session report, stopped.
import logging
import os
import pytz
from datetime import datetime
import requests

from config import PAPER_TELEGRAM_BOT_TOKEN, PAPER_TELEGRAM_CHAT_ID

BOT_NAME = "PINAKA"
IST = pytz.timezone("Asia/Kolkata")


def _now_ist() -> str:
    return datetime.now(IST).strftime("%d-%b-%Y %I:%M %p IST").replace(" 0", " ")


def _send(text: str) -> bool:
    """sendMessage (HTML). Returns True on ok=true."""
    if not PAPER_TELEGRAM_BOT_TOKEN or not PAPER_TELEGRAM_CHAT_ID:
        logging.warning("Paper Telegram not configured — skipping alert")
        return False
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{PAPER_TELEGRAM_BOT_TOKEN}/sendMessage",
            json={
                "chat_id": PAPER_TELEGRAM_CHAT_ID,
                "text": text,
                "parse_mode": "HTML",
            },
            timeout=10,
        )
        return bool(resp.ok and (resp.json() or {}).get("ok"))
    except Exception as e:
        logging.error(f"Telegram send error: {e}")
        return False


def send_document(path: str, caption: str) -> bool:
    """sendDocument: upload the CSV file with an HTML caption (max 1024 chars)."""
    if not PAPER_TELEGRAM_BOT_TOKEN or not PAPER_TELEGRAM_CHAT_ID:
        logging.warning("Paper Telegram not configured — skipping document")
        return False
    caption = (caption or "")[:1024]
    try:
        with open(path, "rb") as fh:
            resp = requests.post(
                f"https://api.telegram.org/bot{PAPER_TELEGRAM_BOT_TOKEN}/sendDocument",
                data={
                    "chat_id": PAPER_TELEGRAM_CHAT_ID,
                    "caption": caption,
                    "parse_mode": "HTML",
                },
                files={
                    "document": (os.path.basename(path), fh, "text/csv"),
                },
                timeout=30,
            )
        return bool(resp.ok and (resp.json() or {}).get("ok"))
    except Exception as e:
        logging.error(f"Telegram sendDocument error: {e}")
        return False


def format_stats(stats: dict, title: str) -> str:
    """Caption text for the weekly CSV / 30-session report (section 5.2)."""
    text = (
        f"📊 <b>{BOT_NAME} — {title}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Sessions       : {stats.get('sessions', 0)}\n"
        f"Total Trades   : {stats.get('total_trades', 0)}\n"
        f"Win Rate       : {stats.get('win_rate', 0):.2f}%\n"
        f"Gross P&L      : ₹{stats.get('gross_pnl', 0):,.2f}\n"
        f"Charges        : ₹{stats.get('charges', 0):,.2f}\n"
        f"Net P&L        : ₹{stats.get('net_pnl', 0):,.2f}\n"
        f"Max Drawdown   : ₹{stats.get('max_drawdown', 0):,.2f}\n"
        f"Avg R:R        : {stats.get('avg_rr', 0):.2f}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📎 CSV attached\n"
        f"⏰ {_now_ist()}"
    )
    return text[:1024]


def started(running_capital: float) -> None:
    _send(
        f"🚀 <b>{BOT_NAME} — PAPER BOT STARTED</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Capital        : ₹{running_capital:,.2f}\n"
        f"Max Trades/Day : 2 (Trade 1 + Trade 2)\n"
        f"⏰ {_now_ist()}"
    )


def entry_filled(pos, fill: dict, spot: float = 0.0) -> None:
    trade_label = f"TRADE {pos.trade_no}"
    lines = [
        f"🎯 <b>{BOT_NAME} — {trade_label} ENTRY FILLED (PAPER)</b>",
        "━━━━━━━━━━━━━━━━━━━━━━━",
        f"Signal         : BUY {pos.direction} ({pos.strike})",
        f"Confidence     : {pos.confidence.upper()} | Score {pos.total_score}/{27}",
        f"Instrument     : {pos.instrument_key}",
        f"Signal Premium : ₹{pos.signal_premium}",
        f"Fill Price     : ₹{pos.entry_price} ({fill.get('side')} VWAP, "
        f"{fill.get('slippage_levels', 0)} level(s))",
        f"Slippage       : ₹{pos.slippage_rs:.2f} ({pos.slippage_pct:.2f}%)",
        f"Bid / Ask      : ₹{fill.get('best_bid')} / ₹{fill.get('best_ask')} "
        f"(spread {fill.get('spread_pct', 0):.2f}%)",
        f"Quantity       : {pos.quantity} ({pos.lot_size} x lot)",
        f"Spot Price     : ₹{spot:,.2f}" if spot else "",
        f"Nifty Sent.    : nifty={pos.nifty_sentiment or 'neutral'}"
        f" | V3={pos.v3_signal or 'hold'}",
        "━━━━━━━━━━━━━━━━━━━━━━━",
        f"Initial SL     : ₹{pos.initial_sl} (15%)",
        f"Target         : ₹{pos.target} ({pos.target_pct * 100:.0f}%)",
    ]
    if pos.trade_no == 1:
        lines.append(
            f"MTM Exit       : ₹{pos.mtm_trigger} (₹1,100 profit, stop day)"
        )
    else:
        lines.append(f"Recovery       : ₹{pos.recovery_amount:,.2f}")
        lines.append(
            f"Stage 1 Lock   : ₹{pos.stage1_lock} (₹1,100 MTM — SL moves, no exit)"
        )
        lines.append(
            f"Stage 2 Lock   : ₹{pos.stage2_lock} (full recovery — SL moves)"
        )
        lines.append("Force Exit     : 14:45 IST")
    lines.append("━━━━━━━━━━━━━━━━━━━━━━━")
    _send("\n".join(line for line in lines if line))


def trade2_stage(pos) -> None:
    if pos.stage >= 2:
        title = "TRADE 2 — STAGE 2 LOCK (FULL RECOVERY)"
        detail = (
            f"SL moved to Stage 2 lock ₹{pos.stage2_lock}\n"
            f"Recovery target ₹{pos.recovery_amount:,.2f} covered"
        )
    else:
        title = "TRADE 2 — STAGE 1 LOCK (₹1,100 MTM)"
        detail = (
            f"SL moved to Stage 1 lock ₹{pos.stage1_lock}\n"
            f"No exit at ₹1,100 — SL moves up instead"
        )
    _send(
        f"🟡 <b>{BOT_NAME} — {title}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Strike         : {pos.strike} {pos.direction}\n"
        f"Entry          : ₹{pos.entry_price}\n"
        f"Current SL     : ₹{pos.current_sl}\n"
        f"Target         : ₹{pos.target} ({pos.target_pct * 100:.0f}%)\n"
        f"{detail}\n"
        f"⏰ {_now_ist()}"
    )


def exited(pos, exit_price: float, gross: float, charges: float,
           net: float, reason: str, running_capital: float) -> None:
    emoji = "🟢" if net >= 0 else "🔴"
    lines = [
        f"{emoji} <b>{BOT_NAME} — TRADE {pos.trade_no} EXITED ({reason})</b>",
        "━━━━━━━━━━━━━━━━━━━━━━━",
        f"Strike         : {pos.strike} {pos.direction}",
        f"Entry Premium  : ₹{pos.entry_price}",
        f"Exit Premium   : ₹{exit_price}",
        f"Quantity       : {pos.quantity}",
    ]
    if reason in ("INITIAL_SL", "TRAIL_SL"):
        lines.append(f"Peak MTM       : ₹{pos.highest_mtm:,.2f}")
    lines += [
        "━━━━━━━━━━━━━━━━━━━━━━━",
        f"Gross P&L      : ₹{gross:,.2f}",
        f"Charges        : ₹{charges:,.2f}",
        f"Net P&L        : ₹{net:,.2f}",
    ]
    if pos.trade_no == 2:
        t1_loss = float(getattr(pos, "trade1_net_loss", 0.0) or 0.0)
        recovered = min(max(net, 0.0), t1_loss) if t1_loss > 0 else 0.0
        day_net = net - t1_loss
        lines += [
            f"T1 Net Loss    : ₹{t1_loss:,.2f}",
            f"Recovered      : ₹{recovered:,.2f} (from T1 loss)",
            f"Day Net P&L    : ₹{day_net:,.2f}",
        ]
    lines += [
        f"Running Capital: ₹{running_capital:,.2f}",
        f"⏰ {_now_ist()}",
    ]
    _send("\n".join(lines))


def daily_loss_limit(pnl: float, limit: float) -> None:
    _send(
        f"🛑 <b>{BOT_NAME} — DAILY LOSS LIMIT</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Today's NET P&L: ₹{pnl:,.2f}\n"
        f"Limit          : -₹{limit:,.2f}\n"
        f"No more entries today.\n"
        f"⏰ {_now_ist()}"
    )


def eod_summary(rows: list, running_capital: float) -> None:
    today_pnl = sum(
        float(r.get("net_pnl") or 0) if r.get("net_pnl") not in (None, "")
        else float(r.get("gross_pnl") or 0)
        for r in rows
    )
    lines = [
        f"📋 <b>{BOT_NAME} — EOD SUMMARY</b>",
        "━━━━━━━━━━━━━━━━━━━━━━━",
    ]
    if rows:
        for r in rows:
            lines.append(
                f"T{r.get('trade_no')} {r.get('direction')} {r.get('atm_strike')} "
                f"| net ₹{float(r.get('net_pnl') or 0):,.2f} "
                f"(gross ₹{float(r.get('gross_pnl') or 0):,.2f}, "
                f"chg ₹{float(r.get('charges') or 0):,.2f}) "
                f"| {r.get('exit_reason')}"
            )
    else:
        lines.append("No trades today.")
    emoji = "🟢" if today_pnl >= 0 else "🔴"
    lines += [
        "━━━━━━━━━━━━━━━━━━━━━━━",
        f"Trades Today   : {len(rows)}",
        f"{emoji} Net P&L Today  : ₹{today_pnl:,.2f}",
        f"Running Capital: ₹{running_capital:,.2f}",
        f"⏰ {_now_ist()}",
    ]
    _send("\n".join(lines))


def session_report(stats: dict, session_number: int) -> None:
    _send(format_stats(stats, f"{session_number}-SESSION REPORT"))


def stopped() -> None:
    _send(
        f"✅ <b>{BOT_NAME} — PAPER BOT STOPPED (CLEAN EXIT)</b>\n"
        f"⏰ {_now_ist()}"
    )
