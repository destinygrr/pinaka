# ─── risk.py ─────────────────────────────────────────────────────────────────
# Trade 1 / Trade 2 rules. Source: REPO_LOGIC_NOTES section 2.
#   Trade 1: 15% initial SL, 20% target, Rs 1,100 MTM exit + stop day.
#   Trade 2: extended target, two-stage recovery trail (SL moves, no exit at
#            Rs 1,100), 20% target, SL hit exits, 14:45 forced exit.
import datetime
from dataclasses import dataclass, field
from typing import Optional

from config import (
    SL_PCT,
    TARGET_PCT,
    MTM_PROFIT_TRIGGER_INR,
    TRADE2_EXTENDED_TARGET,
)

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


@dataclass
class Position:
    # Identity / entry data
    instrument_key: str
    direction: str                 # "CE" or "PE"
    strike: int
    expiry: str
    lot_size: int
    quantity: int
    signal_name: str
    confidence: str
    total_score: int
    signal_premium: float
    entry_price: float             # fill price (ask VWAP for paper)
    trade_no: int                  # 1 or 2
    entry_time: str = ""
    entry_spot: float = 0.0
    vix: float = 0.0
    support_strike: float = 0.0
    resistance_strike: float = 0.0
    signal_id: str = ""
    # Trade 2 recovery inputs (set by engine before Position is created)
    recovery_amount: float = 0.0
    trade1_net_loss: float = 0.0
    slippage_buffer: float = 0.0
    # Entry fill details (for journal + alerts)
    best_bid_at_entry: float = 0.0
    best_ask_at_entry: float = 0.0
    entry_depth_source: str = ""
    entry_bids: str = ""
    entry_asks: str = ""
    slippage_rs: float = 0.0
    slippage_pct: float = 0.0
    paper_trade_id: str = ""
    # V3 check at entry (for the entry alert)
    nifty_sentiment: str = ""
    v3_signal: str = ""
    # Computed levels
    target_pct: float = TARGET_PCT
    initial_sl: float = 0.0
    current_sl: float = 0.0
    target: float = 0.0
    mtm_trigger: float = 0.0
    stage1_lock: float = 0.0
    stage2_lock: float = 0.0
    stage: int = 0
    trail_activated_at: str = ""
    highest_mtm: float = 0.0

    def __post_init__(self):
        qty = self.quantity or 1
        # Initial SL = entry * (1 - 15%)
        self.initial_sl = round(self.entry_price * (1 - SL_PCT), 2)
        self.current_sl = self.initial_sl
        if self.trade_no == 1:
            self.target_pct = TARGET_PCT
            self.target = round(self.entry_price * (1 + TARGET_PCT), 2)
            self.mtm_trigger = round(
                self.entry_price + MTM_PROFIT_TRIGGER_INR / qty, 2
            )
        else:
            # Trade 2 target: always the selected extended target
            # (user choice). Dropdown value 0.25 / 0.30 / 0.35 / 0.40.
            self.target_pct = TRADE2_EXTENDED_TARGET
            self.target = round(self.entry_price * (1 + self.target_pct), 2)
            self.stage1_lock = round(
                self.entry_price
                + (MTM_PROFIT_TRIGGER_INR + self.slippage_buffer) / qty,
                2,
            )
            self.stage2_lock = round(
                self.entry_price
                + (self.recovery_amount + self.slippage_buffer) / qty,
                2,
            )
            self.stage = 0

    @property
    def trail_trigger(self) -> float:
        """Journal field: stage 1 lock for Trade 2."""
        return self.stage1_lock if self.trade_no == 2 else self.mtm_trigger

    def evaluate(self, best_bid: float, force_exit: bool = False) -> str:
        """
        Decide HOLD or an exit reason for the current best bid.
        Reasons: EOD_EXIT, MTM_PROFIT, TARGET, INITIAL_SL, TRAIL_SL, HOLD.
        Trade 2 stage changes move current_sl up only (never down).
        """
        qty = self.quantity or 1
        # Round to paise so the Rs 1,100 boundary is exact (no float drift)
        mtm = round((best_bid - self.entry_price) * qty, 2)
        if mtm > self.highest_mtm:
            self.highest_mtm = mtm

        # 0. Forced exit (15:15 always; 14:45 for Trade 2)
        if force_exit:
            return "EOD_EXIT"

        # ── Trade 1 ───────────────────────────────────────────────────────────
        if self.trade_no == 1:
            if mtm >= MTM_PROFIT_TRIGGER_INR:
                return "MTM_PROFIT"
            if best_bid >= self.target:
                return "TARGET"
            if best_bid <= self.initial_sl:
                return "INITIAL_SL"
            return "HOLD"

        # ── Trade 2 ───────────────────────────────────────────────────────────
        # 1. Target
        if best_bid >= self.target:
            return "TARGET"

        stage_before = self.stage

        # 2. Stage 2 check (BEFORE Stage 1), only if stage < 2
        if (
            self.stage < 2
            and self.recovery_amount > 0
            and best_bid >= self.stage2_lock
        ):
            self.current_sl = max(self.current_sl, self.stage2_lock)
            self.stage = 2
        # 3. Stage 1 lock, only if stage < 1
        elif self.stage < 1 and best_bid >= self.stage1_lock:
            self.current_sl = max(self.current_sl, self.stage1_lock)
            self.stage = 1

        if self.stage != stage_before:
            self.trail_activated_at = (
                datetime.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S")
            )

        # 4. SL check: staged SL uses strict "<", initial SL uses "<="
        if self.stage >= 1:
            if best_bid < self.current_sl:
                return "TRAIL_SL"
        else:
            if best_bid <= self.initial_sl:
                return "INITIAL_SL"
        return "HOLD"
