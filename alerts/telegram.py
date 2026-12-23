# ─── alerts/telegram.py ───────────────────────────────────────────────────────
# Telegram alert sender. Alert types from useStrategyBot.ts and tenantManager.ts.
# No dashboard. Telegram only.

import requests
import logging
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID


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


def alert_warmup_complete() -> None:
    _send("✅ <b>Warmup Complete</b>\nBot is ready. Market opens at 9:15 AM IST.")


def alert_signal_found(symbol: str, signal: str, confidence: str, bull: int, bear: int) -> None:
    _send(
        f"🔍 <b>Signal Found [{symbol}]</b>\n"
        f"Signal: {signal} | Confidence: {confidence}\n"
        f"Bull: {bull} | Bear: {bear}"
    )


def alert_entry(symbol: str, direction: str, instrument_key: str,
                price: float, qty: int, execution_mode: str) -> None:
    mode_tag = "📄 PAPER" if execution_mode == "paper" else "🔴 LIVE"
    _send(
        f"{mode_tag} <b>Entry [{symbol}]</b>\n"
        f"Direction: {direction}\n"
        f"Key: {instrument_key}\n"
        f"Price: ₹{price:.2f} | Qty: {qty}"
    )


def alert_exit(symbol: str, direction: str, reason: str,
               entry: float, exit_price: float, pnl: float, execution_mode: str) -> None:
    mode_tag = "📄 PAPER" if execution_mode == "paper" else "🔴 LIVE"
    pnl_tag = "🟢" if pnl >= 0 else "🔴"
    _send(
        f"{mode_tag} <b>Exit [{symbol}]</b>\n"
        f"Direction: {direction} | Reason: {reason}\n"
        f"Entry: ₹{entry:.2f} → Exit: ₹{exit_price:.2f}\n"
        f"{pnl_tag} PnL: ₹{pnl:.2f}"
    )


def alert_daily_limit(symbol: str, max_trades: int) -> None:
    _send(f"⚠️ <b>Daily Limit [{symbol}]</b>\nMax trades/day ({max_trades}) reached.")


def alert_hard_stop(reasons: list) -> None:
    _send(f"🛑 <b>Hard Stop</b>\n" + "\n".join(reasons))


def alert_error(msg: str) -> None:
    _send(f"❌ <b>Error</b>\n{msg}")


def alert_eod_summary(trades_count: int, total_pnl: float, paper_balance: int) -> None:
    _send(
        f"📊 <b>EOD Summary</b>\n"
        f"Trades today: {trades_count}\n"
        f"Total PnL: ₹{total_pnl:.2f}\n"
        f"Paper Balance: ₹{paper_balance/100:.2f}"
    )
