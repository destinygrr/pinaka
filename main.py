# main.py
"""
PINAKA Algo-Trade Bot
Manual trigger only (workflow_dispatch).
Warm-up : 09:00–09:15 IST
Active  : 09:15–15:15 IST
Polling : every 60 s
"""

import time
import os
from datetime import datetime, date

import pytz

from config import (
    PAPER_TRADE,
    UNDERLYING_MODE,
    UNDERLYING_INSTRUMENT_KEYS,
    VIX_INSTRUMENT_KEY,
    LOT_SIZES,
    MAX_TRADES_PER_DAY,
    MAX_PROFIT_PCT,
    MAX_LOSS_PCT,
    TRAIL_SL_MTM_PER_LOT_INR,
    POLLING_INTERVAL_SEC,
    MIN_CONFIDENCE,
    EXIT_COOLDOWN_SEC,
    DEFAULT_INITIAL_PAPER_BALANCE,
    VRD_FALLBACK,
)
from market_service import (
    fetch_ltp,
    fetch_option_contracts,
    fetch_option_chain,
    fetch_global_quotes,
    fetch_breadth,
    fetch_vix,
    fetch_fii_data,
    fetch_candles,
)
from strategy_engine       import evaluate_signal, build_score_breakdown
from indicators             import compute_indicators
from v3_sentiment           import get_v3_signal
from vrd_signals            import get_vrd_data
from synthetic_calculators  import compute_mmi
from order_gateway          import place_order

from alerts.telegram import (
    send_signal_entry_alert,
    send_trail_sl_alert,
    send_exit_alert,
    send_eod_summary_alert,
    send_warmup_complete_alert,
    send_vix_blocked_alert,
    send_error_alert,
)

IST = pytz.timezone("Asia/Kolkata")

WARMUP_END_TIME   = (9, 15)    # 09:15 IST — active polling starts
MARKET_CLOSE_TIME = (15, 15)   # 15:15 IST — force-exit & EOD


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _ist_now() -> datetime:
    return datetime.now(IST)


def _past_warmup() -> bool:
    t = _ist_now()
    return (t.hour, t.minute) >= WARMUP_END_TIME


def _past_market_close() -> bool:
    t = _ist_now()
    return (t.hour, t.minute) >= MARKET_CLOSE_TIME


def _pct(entry: float, current: float) -> float:
    if entry == 0:
        return 0.0
    return (current - entry) / entry * 100


# ─────────────────────────────────────────────────────────────────────────────
# Paper-trade account
# ─────────────────────────────────────────────────────────────────────────────

class PaperAccount:
    def __init__(self):
        self.balance_paise = DEFAULT_INITIAL_PAPER_BALANCE
        self.total_pnl_inr = 0.0

    def execute_buy(self, premium: float, qty: int) -> float:
        """Returns actual fill price with slippage."""
        fill = round(premium * 1.001, 2)
        self.balance_paise -= int(fill * qty * 100)
        return fill

    def execute_sell(self, premium: float, qty: int) -> float:
        """Returns actual fill price with slippage."""
        fill = round(premium * 0.999, 2)
        self.balance_paise += int(fill * qty * 100)
        return fill

    def record_pnl(self, entry: float, exit_fill: float, qty: int) -> float:
        pnl = round((exit_fill - entry) * qty, 2)
        self.total_pnl_inr += pnl
        return pnl


# ─────────────────────────────────────────────────────────────────────────────
# Position state
# ─────────────────────────────────────────────────────────────────────────────

class Position:
    def __init__(
        self,
        instrument_key: str,
        option_type: str,       # "CE" or "PE"
        strike: int,
        entry_premium: float,
        qty: int,
        lot_size: int,
    ):
        self.instrument_key     = instrument_key
        self.option_type        = option_type
        self.strike             = strike
        self.entry_premium      = entry_premium
        self.qty                = qty
        self.lot_size           = lot_size

        # Exit levels
        self.sl_level           = round(entry_premium * (1 - MAX_LOSS_PCT / 100), 2)
        self.target_level       = round(entry_premium * (1 + MAX_PROFIT_PCT / 100), 2)

        # Trail SL: ₹1,150 per lot — premium gap = 1150 / lot_size
        # (same price gap whether 1 lot or 2 lots)
        num_lots                = qty // lot_size
        trail_mtm_total         = TRAIL_SL_MTM_PER_LOT_INR * num_lots
        self.trail_trigger      = round(entry_premium + (trail_mtm_total / qty), 2)
        self.trail_sl_activated = False

        self.last_v3            = None
        self.last_v4            = None


# ─────────────────────────────────────────────────────────────────────────────
# Main bot entry point
# ─────────────────────────────────────────────────────────────────────────────

def run_bot():
    underlying_key = UNDERLYING_INSTRUMENT_KEYS[UNDERLYING_MODE]
    lot_size       = LOT_SIZES[UNDERLYING_MODE]

    # ── Session state ─────────────────────────────────────────────────────────
    position:             Position | None = None
    trades_today:         int             = 0
    wins:                 int             = 0
    losses:               int             = 0
    daily_limit_alerted:  bool            = False   # one-shot; NO repeat Telegram alerts
    vix_block_alerted:    bool            = False
    warmup_alerted:       bool            = False
    last_exit_time:       float           = 0.0
    paper                                 = PaperAccount()
    today_date:           date            = _ist_now().date()

    print(
        f"[PINAKA] Starting. Underlying={UNDERLYING_MODE} "
        f"Paper={PAPER_TRADE} MaxTrades={MAX_TRADES_PER_DAY}"
    )

    # ── Warm-up wait ──────────────────────────────────────────────────────────
    while not _past_warmup():
        t = _ist_now()
        print(f"[WARMUP] {t.strftime('%H:%M:%S')} — waiting for 09:15 IST …")
        time.sleep(30)

    if not warmup_alerted:
        send_warmup_complete_alert(underlying=UNDERLYING_MODE)
        warmup_alerted = True

    # ── Load option contracts once at open ────────────────────────────────────
    try:
        contracts  = fetch_option_contracts(underlying_key)
        chain_data = (
            fetch_option_chain(underlying_key, contracts[0]["expiry"])
            if contracts else []
        )
    except Exception as exc:
        send_error_alert(context="fetch_option_contracts", error=str(exc))
        chain_data = []

    # ── Main polling loop ─────────────────────────────────────────────────────
    while not _past_market_close():

        # Date rollover guard
        now = _ist_now()
        if now.date() != today_date:
            trades_today        = 0
            daily_limit_alerted = False
            vix_block_alerted   = False
            today_date          = now.date()

        try:
            # pack mutable refs
            pos_ref    = [position]
            td_ref     = [trades_today]
            win_ref    = [wins]
            loss_ref   = [losses]
            dlim_ref   = [daily_limit_alerted]
            vix_ref    = [vix_block_alerted]
            exit_ref   = [last_exit_time]

            _tick(
                underlying_key = underlying_key,
                lot_size       = lot_size,
                chain_data     = chain_data,
                pos_ref        = pos_ref,
                td_ref         = td_ref,
                win_ref        = win_ref,
                loss_ref       = loss_ref,
                dlim_ref       = dlim_ref,
                vix_ref        = vix_ref,
                exit_ref       = exit_ref,
                paper          = paper,
            )

            # unpack
            position            = pos_ref[0]
            trades_today        = td_ref[0]
            wins                = win_ref[0]
            losses              = loss_ref[0]
            daily_limit_alerted = dlim_ref[0]
            vix_block_alerted   = vix_ref[0]
            last_exit_time      = exit_ref[0]

        except Exception as exc:
            send_error_alert(context="main_tick", error=str(exc))
            print(f"[ERROR] tick exception: {exc}")

        time.sleep(POLLING_INTERVAL_SEC)

    # ── EOD force-exit ─────────────────────────────────────────────────────────
    if position is not None:
        try:
            ltp = fetch_ltp(position.instrument_key)
            if PAPER_TRADE:
                fill    = paper.execute_sell(ltp, position.qty)
                pnl_inr = paper.record_pnl(position.entry_premium, fill, position.qty)
            else:
                place_order(position.instrument_key, position.qty, "SELL")
                fill    = ltp
                pnl_inr = round((fill - position.entry_premium) * position.qty, 2)

            pnl_pct = _pct(position.entry_premium, fill)
            if pnl_inr >= 0:
                wins   += 1
            else:
                losses += 1

            send_exit_alert(
                underlying    = UNDERLYING_MODE,
                option_type   = position.option_type,
                reason        = "EOD",
                strike        = position.strike,
                entry_premium = position.entry_premium,
                exit_premium  = round(fill, 2),
                pnl_pct       = round(pnl_pct, 1),
                pnl_inr       = round(pnl_inr, 2),
                qty           = position.qty,
            )
        except Exception as exc:
            send_error_alert(context="EOD_exit", error=str(exc))

    # ── EOD summary ───────────────────────────────────────────────────────────
    send_eod_summary_alert(
        underlying    = UNDERLYING_MODE,
        total_trades  = trades_today,
        wins          = wins,
        losses        = losses,
        total_pnl_inr = paper.total_pnl_inr if PAPER_TRADE else 0.0,
        paper         = PAPER_TRADE,
    )
    print("[PINAKA] Session complete.")


# ─────────────────────────────────────────────────────────────────────────────
# Single polling tick
# ─────────────────────────────────────────────────────────────────────────────

def _tick(
    *,
    underlying_key: str,
    lot_size: int,
    chain_data: list,
    pos_ref:   list,
    td_ref:    list,
    win_ref:   list,
    loss_ref:  list,
    dlim_ref:  list,
    vix_ref:   list,
    exit_ref:  list,
    paper: PaperAccount,
):
    position            = pos_ref[0]
    trades_today        = td_ref[0]
    daily_limit_alerted = dlim_ref[0]
    now_ts              = time.time()

    # ── Fetch live market data ────────────────────────────────────────────────
    spot     = fetch_ltp(underlying_key)
    vix      = fetch_vix()
    global_q = fetch_global_quotes()
    breadth  = fetch_breadth()
    fii      = fetch_fii_data()
    vrd      = get_vrd_data(global_q, breadth, fii, VRD_FALLBACK)
    mmi      = compute_mmi(vix, vrd.get("rsi", 50), vrd.get("pcr", 1.0))

    # ── VIX hard block ────────────────────────────────────────────────────────
    if vix is not None and (vix < 10 or vix > 25):
        reason = f"VIX {vix} — outside tradeable range (10–25)"
        if not vix_ref[0]:
            send_vix_blocked_alert(vix=vix, reason=reason)
            vix_ref[0] = True
        # Still monitor open position, but skip new entries
        if position is not None:
            _monitor_position(
                position, lot_size, win_ref, loss_ref,
                exit_ref, paper, pos_ref,
            )
        return

    vix_ref[0] = False   # reset if VIX normalises

    # ── Monitor open position ─────────────────────────────────────────────────
    if position is not None:
        _monitor_position(
            position, lot_size, win_ref, loss_ref,
            exit_ref, paper, pos_ref,
        )
        position = pos_ref[0]   # may now be None after exit

    # ── New entry logic ───────────────────────────────────────────────────────
    if position is not None:
        return   # still in a trade

    if _past_market_close():
        return

    # Daily trade limit — SILENT after first console log, NO Telegram spam
    if trades_today >= MAX_TRADES_PER_DAY:
        if not daily_limit_alerted:
            print(
                f"[INFO] Daily limit ({MAX_TRADES_PER_DAY}) reached "
                f"for {UNDERLYING_MODE}. No further entries today."
            )
            dlim_ref[0] = True   # set flag — zero Telegram messages sent
        return

    # Exit cooldown
    last_exit_time = exit_ref[0]
    if last_exit_time and (now_ts - last_exit_time) < EXIT_COOLDOWN_SEC:
        return

    # ── Candles & indicators ──────────────────────────────────────────────────
    try:
        candles = fetch_candles(underlying_key)
        if not candles or len(candles) < 50:
            return
        indicators = compute_indicators(candles)
    except Exception as exc:
        print(f"[WARN] indicators: {exc}")
        return

    # ── V3 / V4 signals & scoring ─────────────────────────────────────────────
    v3     = get_v3_signal(global_q, breadth, vrd)
    v4     = indicators.get("v4_signal", "HOLD")
    signal, confidence, bull_score, bear_score = evaluate_signal(
        indicators, v3, v4, vrd, mmi
    )

    if signal == "HOLD":
        return
    if confidence not in ("strong", "moderate"):
        return
    if MIN_CONFIDENCE == "strong" and confidence != "strong":
        return

    # ── Select ATM contract ───────────────────────────────────────────────────
    option_type = "CE" if signal == "BUY_CE" else "PE"
    contract    = _select_atm_contract(chain_data, spot, option_type)
    if contract is None:
        return

    instrument_key = contract["instrument_key"]
    strike         = contract["strike_price"]
    delta          = contract.get("delta", 0.5)
    premium        = fetch_ltp(instrument_key)
    if premium is None or premium <= 0:
        return

    qty = lot_size * 2 if confidence == "strong" else lot_size * 1

    # ── Pre-entry block ───────────────────────────────────────────────────────
    ad_ratio = vrd.get("ad_ratio", 1.0)
    if option_type == "CE" and (v4 == "Sell" or v3 == "sell" or ad_ratio < 0.8):
        return
    if option_type == "PE" and (v4 == "Buy"  or v3 == "buy"  or ad_ratio > 1.5):
        return

    # ── Execute entry ─────────────────────────────────────────────────────────
    if PAPER_TRADE:
        fill = paper.execute_buy(premium, qty)
    else:
        place_order(instrument_key, qty, "BUY")
        fill = premium

    position = Position(
        instrument_key = instrument_key,
        option_type    = option_type,
        strike         = strike,
        entry_premium  = fill,
        qty            = qty,
        lot_size       = lot_size,
    )
    position.last_v3 = v3
    position.last_v4 = v4

    td_ref[0]  += 1
    pos_ref[0]  = position

    # ── Score breakdown for entry alert ──────────────────────────────────────
    score_bd = build_score_breakdown(indicators, v3, v4, vrd, mmi)

    send_signal_entry_alert(
        underlying      = UNDERLYING_MODE,
        signal          = signal,
        confidence      = confidence,
        bull_score      = bull_score,
        bear_score      = bear_score,
        spot_price      = round(spot, 2),
        strike          = strike,
        option_type     = option_type,
        premium         = fill,
        qty             = qty,
        lot_size        = lot_size,
        delta           = delta,
        score_breakdown = score_bd,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Position monitor (called every tick while in a trade)
# ─────────────────────────────────────────────────────────────────────────────

def _monitor_position(
    position: Position,
    lot_size: int,
    win_ref:  list,
    loss_ref: list,
    exit_ref: list,
    paper: PaperAccount,
    pos_ref:  list,
):
    ltp = fetch_ltp(position.instrument_key)
    if ltp is None:
        return

    # ── Trail SL: activate once when MTM ≥ ₹1,150 × lots ────────────────────
    if not position.trail_sl_activated and ltp >= position.trail_trigger:
        position.trail_sl_activated = True
        position.sl_level           = position.entry_premium   # move SL to entry

        send_trail_sl_alert(
            underlying      = UNDERLYING_MODE,
            strike          = position.strike,
            option_type     = position.option_type,
            entry_premium   = position.entry_premium,
            current_premium = round(ltp, 2),
            qty             = position.qty,
            lot_size        = lot_size,
            target_premium  = position.target_level,
        )

    # ── Determine exit reason ─────────────────────────────────────────────────
    exit_reason = None

    if ltp >= position.target_level:
        exit_reason = "TARGET_HIT"

    elif ltp <= position.sl_level:
        exit_reason = (
            "TRAIL_SL_HIT" if position.trail_sl_activated else "SL_HIT"
        )

    # Placeholder hooks for V3/V4 reversal and breadth exit:
    # elif <v4 reversed>:   exit_reason = "V4_REVERSAL"
    # elif <v3 reversed>:   exit_reason = "V3_REVERSAL"
    # elif <breadth flip>:  exit_reason = "BREADTH_EXIT"

    if exit_reason is None:
        return

    # ── Execute exit ──────────────────────────────────────────────────────────
    if PAPER_TRADE:
        fill    = paper.execute_sell(ltp, position.qty)
        pnl_inr = paper.record_pnl(position.entry_premium, fill, position.qty)
    else:
        place_order(position.instrument_key, position.qty, "SELL")
        fill    = ltp
        pnl_inr = round((fill - position.entry_premium) * position.qty, 2)

    pnl_pct = _pct(position.entry_premium, fill)

    if pnl_inr >= 0:
        win_ref[0]  += 1
    else:
        loss_ref[0] += 1

    send_exit_alert(
        underlying    = UNDERLYING_MODE,
        option_type   = position.option_type,
        reason        = exit_reason,
        strike        = position.strike,
        entry_premium = position.entry_premium,
        exit_premium  = round(fill, 2),
        pnl_pct       = round(pnl_pct, 1),
        pnl_inr       = round(pnl_inr, 2),
        qty           = position.qty,
        sl_level      = round(position.sl_level, 2),
    )

    exit_ref[0] = time.time()
    pos_ref[0]  = None


# ─────────────────────────────────────────────────────────────────────────────
# ATM contract selector
# ─────────────────────────────────────────────────────────────────────────────

def _select_atm_contract(
    chain_data: list,
    spot: float,
    option_type: str,
) -> dict | None:
    candidates = [
        c for c in chain_data
        if c.get("option_type", "").upper() == option_type
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda c: abs(c["strike_price"] - spot))


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    run_bot()
