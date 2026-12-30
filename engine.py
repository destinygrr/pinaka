# ─── engine.py ───────────────────────────────────────────────────────────────
# Paper trading engine. Rules: REPO_LOGIC_NOTES.
#   - Entry: BUY at ask-depth VWAP (spread filter max 1%)        -> paper_broker
#   - Exit : SELL at bid-depth VWAP, checked against best bid     -> paper_broker
#   - Trade 1 / Trade 2 states, recovery trail, stop day          -> risk.py
#   - Charges once per day + fallback                             -> cost_model.py
#   - Journal CSV, Friday report, 30-session report               -> journal.py
#   - Telegram alerts + CSV upload                                -> telegram_paper.py
#
# Timing (IST): market 09:15–15:15, entries until 15:00,
#               Trade 2 forced exit 14:45, Trade 1/2 EOD exit 15:15.
import datetime
import logging
import time

import pytz

from config import (
    UPSTOX_TOKEN,
    PAPER_TRADE,
    EXECUTION_MODE,
    UNDERLYING_MODE,
    MULTI_SYMBOL_EXECUTION_MODE,
    STRONG_THRESHOLD,
    MODERATE_THRESHOLD,
    STRONG_GAP,
    MODERATE_GAP,
    MAX_PROFIT_PCT,
    MAX_LOSS_PCT,
    MAX_TRADES_PER_DAY,
    LAST_ENTRY_TIME,
    POLLING_INTERVAL_SEC,
    MIN_CONFIDENCE,
    OTM_SKIP,
    TRADE_TYPE,
    BRENT_CRUDE_EXTREME_THRESHOLD,
    BRENT_CRUDE_OVERHANG_THRESHOLD,
    EXIT_COOLDOWN_SEC,
    IST_TIMEZONE,
    WARMUP_START_H, WARMUP_START_M,
    MARKET_OPEN_H,  MARKET_OPEN_M,
    MARKET_CLOSE_H, MARKET_CLOSE_M,
    UNDERLYING_INSTRUMENT_KEYS,
    MAX_TRADES_DAY,
    TARGET_PCT,
    SL_PCT,
    MTM_PROFIT_TRIGGER_INR,
    MAX_SPREAD_PCT,
    MAX_DAILY_LOSS,
    TRADE2_EXTENDED_TARGET,
    TRADE2_EXIT_H, TRADE2_EXIT_M,
    SIGNAL_CHECK_INTERVAL_SEC,
    MONITOR_INTERVAL_SEC,
    WS_STALE_SEC,
    WS_FALLBACK_POLL_SEC,
    WS_FIRST_TICK_WAIT_SEC,
    ORDER_DELAY_MS,
    EXPIRY_DAY_ENTRY_H, EXPIRY_DAY_ENTRY_M,
    LOTS,
    STARTING_CAPITAL,
    BLOCK_REPEAT_SIGNAL,
    ALLOW_REENTRY,
    validate_config,
)
from market_service import (
    fetch_market_for_symbols,
    fetch_global_market_data,
    fetch_symbol_sentiment,
    fetch_candles_intraday,
    fetch_option_contracts,
    fetch_option_chain,
)
from indicators import compute_all_indicators
from strategy_engine import get_final_signal, run_hard_stop_checks
from synthetic_calculators import (
    pick_best_option_contract,
    get_lot_size_for_symbol,
)
from market_data import MarketData, MarketDepthError
from ws_feed import MarketFeed
from paper_broker import (
    PaperBroker, SpreadTooWide, InsufficientLiquidity, round_paise, format_levels,
)
from cost_model import cost_model
from v3_sentiment import evaluate_nifty_sentiment_from_advance_count
from risk import Position
from order_gateway import OrderGateway
from instruments import resolve_instrument
import journal
import telegram_paper as tg

IST = pytz.timezone(IST_TIMEZONE)

STRATEGY_CONFIG = {
    "underlyingMode":              UNDERLYING_MODE,
    "multiSymbolExecutionMode":    MULTI_SYMBOL_EXECUTION_MODE,
    "strongThreshold":             STRONG_THRESHOLD,
    "moderateThreshold":           MODERATE_THRESHOLD,
    "strongGap":                   STRONG_GAP,
    "moderateGap":                 MODERATE_GAP,
    "maxProfitPct":                MAX_PROFIT_PCT,
    "maxLossPct":                  MAX_LOSS_PCT,
    "maxTradesPerDay":             MAX_TRADES_PER_DAY,
    "lastEntryTime":               LAST_ENTRY_TIME,
    "pollingIntervalSec":          POLLING_INTERVAL_SEC,
    "minConfidence":               MIN_CONFIDENCE,
    "otmSkip":                     OTM_SKIP,
    "executionMode":               EXECUTION_MODE,
    "tradeType":                   TRADE_TYPE,
    "brentCrudeExtremeThreshold":  BRENT_CRUDE_EXTREME_THRESHOLD,
    "brentCrudeOverhangThreshold": BRENT_CRUDE_OVERHANG_THRESHOLD,
    "exitCooldownSec":             EXIT_COOLDOWN_SEC,
}


def get_ist_now() -> datetime.datetime:
    return datetime.datetime.now(IST)


def _candle_close(candle) -> float:
    if isinstance(candle, dict):
        return float(candle.get("close", 0) or 0)
    if isinstance(candle, (list, tuple)) and len(candle) > 4:
        return float(candle[4] or 0)
    return 0.0


def _candle_time(candle) -> str:
    if isinstance(candle, dict):
        return str(candle.get("time") or candle.get("timestamp") or "")
    if isinstance(candle, (list, tuple)) and candle:
        return str(candle[0] or "")
    return ""


def latest_candle_close(candles) -> float:
    if not candles:
        return 0.0
    try:
        latest = max(candles, key=_candle_time)
    except Exception:
        latest = candles[-1]
    return _candle_close(latest)


def select_atm_contract(chain: list, direction: str, spot: float, otm_skip: int = 0):
    """Pick the nearest (ATM) strike to the live spot price.
    Returns the same dict as pick_best_option_contract, or None.
    """
    if not chain or not spot:
        return None
    sorted_chain = sorted(
        chain, key=lambda x: float(x.get("strike_price", 0) or 0)
    )
    if not sorted_chain:
        return None
    nearest_idx = min(
        range(len(sorted_chain)),
        key=lambda i: (
            abs(float(sorted_chain[i].get("strike_price", 0) or 0) - spot),
            float(sorted_chain[i].get("strike_price", 0) or 0),
        ),
    )
    if direction == "CE":
        candidates = [nearest_idx + otm_skip]
    else:
        candidates = [nearest_idx - otm_skip]
    # If the nearest row lacks this option, try the next nearest rows.
    candidates += sorted(
        range(len(sorted_chain)),
        key=lambda i: abs(
            float(sorted_chain[i].get("strike_price", 0) or 0) - spot
        ),
    )
    for idx in candidates:
        if idx < 0 or idx >= len(sorted_chain):
            continue
        row = sorted_chain[idx]
        opt = row.get("call_options" if direction == "CE" else "put_options", {})
        if not opt or not opt.get("instrument_key"):
            continue
        price = opt.get("market_data", {}).get("ltp", 0)
        return {
            "strike": row.get("strike_price"),
            "instrumentKey": opt.get("instrument_key"),
            "tradingSymbol": opt.get("trading_symbol") or f"{direction}_{row.get('strike_price')}",
            "price": price,
            "lotSize": get_lot_size_for_symbol("NIFTY 50"),
        }
    return None


def _entry_time_ok(now: datetime.datetime, expiry_day: bool = False) -> bool:
    lh, lm = map(int, LAST_ENTRY_TIME.split(":"))
    if expiry_day:
        oh, om = EXPIRY_DAY_ENTRY_H, EXPIRY_DAY_ENTRY_M
    else:
        oh, om = MARKET_OPEN_H, MARKET_OPEN_M
    opened = (now.hour, now.minute) >= (oh, om)
    before_cutoff = (now.hour, now.minute) < (lh, lm)
    return opened and before_cutoff


def _before_last_entry(now: datetime.datetime) -> bool:
    lh, lm = map(int, LAST_ENTRY_TIME.split(":"))
    return (now.hour, now.minute) < (lh, lm)


class Engine:
    def __init__(self):
        self.user_id = "default_user"
        self.order_gateway = OrderGateway()
        self.market_data = MarketData(UPSTOX_TOKEN)
        self.ws_feed = None
        self._ws_fallback_active = False
        self._last_eval_depth_at = 0.0
        self._last_rest_poll_at = 0.0
        self.position = None
        self.trade_date = self._today()
        self.daily_trades = 0
        self.profitable_exit_today = False
        self.trade1_sl_hit = False
        self.trade1_gross_loss = 0.0
        self.trade1_charges = 0.0
        self.trade1_slippage = 0.0
        self.last_closed = None              # {"strike", "direction"}
        self.last_entry_signal_id = None
        self.daily_loss_alerted = False
        self.last_signal_at = 0.0
        self.running_capital = journal.get_running_capital(STARTING_CAPITAL)
        self.is_expiry_day = False
        self.next_expiry = ""
        self._expiry_checked_date = ""

    @staticmethod
    def _today() -> str:
        return get_ist_now().strftime("%Y-%m-%d")

    def _refresh_expiry_info(self, now: datetime.datetime) -> None:
        """Check once per day if today is the NIFTY expiry day.
        On expiry day: use the next expiry and start entries at 09:30 IST.
        """
        if self._expiry_checked_date == self.trade_date:
            return
        self._expiry_checked_date = self.trade_date
        self.is_expiry_day = False
        self.next_expiry = ""
        key = UNDERLYING_INSTRUMENT_KEYS.get(UNDERLYING_MODE, "NSE_INDEX|Nifty 50")
        data = fetch_option_contracts(UPSTOX_TOKEN, key)
        expiries = sorted(data.get("expiries", []) or [])
        today = now.strftime("%Y-%m-%d")
        future = [e for e in expiries if e > today]
        if today in expiries:
            self.is_expiry_day = True
            self.next_expiry = future[0] if future else ""
            logging.info(
                f"Expiry day {today} — using next expiry "
                f"{self.next_expiry or 'N/A'} | entries start "
                f"{EXPIRY_DAY_ENTRY_H:02d}:{EXPIRY_DAY_ENTRY_M:02d} IST"
            )
        else:
            logging.info(
                f"Not an expiry day ({today}) — nearest expiry "
                f"{future[0] if future else 'N/A'}"
            )

    # ── Day state ─────────────────────────────────────────────────────────────
    def _rollover(self, now: datetime.datetime) -> None:
        logging.info(f"New trading day {now.strftime('%Y-%m-%d')} — resetting day state")
        self.trade_date = now.strftime("%Y-%m-%d")
        self.daily_trades = 0
        self.profitable_exit_today = False
        self.trade1_sl_hit = False
        self.trade1_gross_loss = 0.0
        self.trade1_charges = 0.0
        self.trade1_slippage = 0.0
        self.last_closed = None
        self.last_entry_signal_id = None
        self.daily_loss_alerted = False
        self.running_capital = journal.get_running_capital(STARTING_CAPITAL)
        self.is_expiry_day = False
        self.next_expiry = ""
        self._expiry_checked_date = ""

    def _today_pnl(self) -> float:
        return journal.get_daily_pnl(self.trade_date)

    def _can_enter(self, now: datetime.datetime) -> bool:
        """Entry gate (section 2.2). Trade 2 only after a Trade 1 SL."""
        today_pnl = self._today_pnl()
        if today_pnl <= -MAX_DAILY_LOSS:
            if not self.daily_loss_alerted:
                logging.warning(
                    f"Daily loss limit hit: today net ₹{today_pnl:.2f} "
                    f"<= -₹{MAX_DAILY_LOSS:.2f} — no new entries"
                )
                tg.daily_loss_limit(today_pnl, MAX_DAILY_LOSS)
                self.daily_loss_alerted = True
            return False
        if self.position is not None:
            return False
        if self.profitable_exit_today:
            return False
        if self.daily_trades >= MAX_TRADES_DAY:
            return False
        if self.daily_trades == 1 and not self.trade1_sl_hit:
            return False
        if not _entry_time_ok(now, self.is_expiry_day):
            return False
        return True

    def _day_done(self, now: datetime.datetime) -> bool:
        """True when no more trades are possible today (close the bot)."""
        if self.position is not None:
            return False
        if self.profitable_exit_today:
            return True
        if self.daily_trades >= MAX_TRADES_DAY:
            return True
        if self._today_pnl() <= -MAX_DAILY_LOSS:
            return True
        if not _before_last_entry(now):
            return True
        return False

    # ── Market data + signal ──────────────────────────────────────────────────
    def _build_signal(self):
        """Fetch market data and compute the PINAKA signal for the symbol."""
        symbol = UNDERLYING_MODE
        market_map = fetch_market_for_symbols(UPSTOX_TOKEN, [symbol])
        market = market_map.get(symbol)
        if not market or not market.get("candles"):
            logging.warning("No candle data — skipping signal check")
            return None
        if not market.get("optionChain"):
            logging.warning("No option chain — skipping signal check")
            return None

        # Expiry day: replace nearest-expiry chain with next-week expiry chain.
        if self.is_expiry_day:
            if not self.next_expiry:
                logging.warning("Expiry day but no next expiry found — entry skipped")
                return None
            key = UNDERLYING_INSTRUMENT_KEYS.get(symbol, "NSE_INDEX|Nifty 50")
            next_chain = fetch_option_chain(UPSTOX_TOKEN, key, self.next_expiry)
            if not next_chain:
                logging.warning(
                    f"Expiry day: next expiry {self.next_expiry} chain empty "
                    "— entry skipped"
                )
                return None
            market["optionChain"] = next_chain
            market["expiry"] = self.next_expiry
            resolved_next = resolve_instrument(
                UPSTOX_TOKEN, key, self.next_expiry, symbol
            )
            market["lotSize"] = (
                resolved_next.get("lot_size") or market.get("lotSize")
            )
            logging.info(
                f"Expiry day: using next expiry {self.next_expiry} "
                f"({len(next_chain)} strikes, lot={market['lotSize']})"
            )

        global_data = fetch_global_market_data(
            UPSTOX_TOKEN, market.get("optionChain", []), [symbol]
        )
        indicators = compute_all_indicators(
            market["candles"], market["optionChain"]
        )
        instrument_key = UNDERLYING_INSTRUMENT_KEYS.get(symbol, "NSE_INDEX|Nifty 50")
        vrd = fetch_symbol_sentiment(
            UPSTOX_TOKEN,
            symbol,
            instrument_key,
            market["optionChain"],
            indicators,
            market.get("breadth"),
            market.get("giftNifty"),
            global_data,
        )
        signal_obj = get_final_signal(
            {
                "v3":            market.get("v3", "hold"),
                "indicators":    indicators,
                "vrd":           vrd,
                "globalIndices": market.get("globalIndices", []),
            },
            STRATEGY_CONFIG,
        )
        logging.info(
            f"[{symbol}] bull={signal_obj['bullScore']} bear={signal_obj['bearScore']} "
            f"→ {signal_obj['signal']} ({signal_obj['confidence']})"
        )
        return {
            "market": market,
            "indicators": indicators,
            "vrd": vrd,
            "signal": signal_obj,
            "signal_data": {
                "v3": market.get("v3", "hold"),
                "indicators": indicators,
                "vrd": vrd,
            },
        }

    # ── Live depth: WebSocket first, REST fallback ────────────────────────────
    def _depth_from_ws(self, instrument_key: str):
        if self.ws_feed is None:
            return None
        return self.ws_feed.get_depth(instrument_key, max_age=WS_STALE_SEC)

    def _fresh_depth_any(self, instrument_key: str):
        """Depth right now: WebSocket snapshot, else REST snapshot."""
        snap = self._depth_from_ws(instrument_key)
        if snap is not None:
            if self._ws_fallback_active:
                self._ws_fallback_active = False
                logging.info("WebSocket feed recovered")
            return snap
        try:
            d = self.market_data.get_depth(instrument_key)
            d["source"] = "rest"
            return d
        except MarketDepthError as e:
            logging.warning(f"[{instrument_key}] Depth error: {e}")
            return None

    def _alert_ws_fallback(self, instrument_key: str) -> None:
        """Send one alert per silent-stream episode."""
        if self._ws_fallback_active or self.ws_feed is None:
            return
        self._ws_fallback_active = True
        age = self.ws_feed.last_tick_age(instrument_key)
        detail = "no tick received yet" if age is None else f"last tick {age:.1f}s ago"
        msg = (
            f"⚠️ PINAKA — WebSocket feed silent for {WS_STALE_SEC:.0f}s "
            f"({detail}) — using live REST snapshot"
        )
        logging.warning(msg)
        tg._send(msg)

    def _entry_depth(self, instrument_key: str):
        """Subscribe on the WebSocket, wait briefly for the first tick,
        then fall back to REST when the stream gives no data."""
        if self.ws_feed is not None:
            self.ws_feed.subscribe([instrument_key])
            deadline = time.monotonic() + WS_FIRST_TICK_WAIT_SEC
            while time.monotonic() < deadline:
                snap = self._depth_from_ws(instrument_key)
                if snap is not None:
                    if self._ws_fallback_active:
                        self._ws_fallback_active = False
                        logging.info("WebSocket feed recovered")
                    return snap
                time.sleep(0.05)
            self._alert_ws_fallback(instrument_key)
        d = self.market_data.get_depth(instrument_key)
        d["source"] = "rest"
        return d

    # ── Entry ─────────────────────────────────────────────────────────────────
    def _try_entry(self, now: datetime.datetime) -> None:
        symbol = UNDERLYING_MODE
        snap = self._build_signal()
        if not snap:
            return

        signal_obj = snap["signal"]
        signal_str = signal_obj.get("signal")
        if signal_str not in ("BUY_CE", "BUY_PE"):
            return

        # Rule: do not take a trade when confidence is STRONG.
        if str(signal_obj.get("confidence", "")).lower() == "strong":
            logging.info(
                f"[{symbol}] Signal confidence STRONG — entry skipped (rule)"
            )
            return

        # Pre-entry hard stop (VIX gate)
        pre_stop = run_hard_stop_checks(snap["vrd"])
        if pre_stop.get("blocked"):
            logging.warning(f"[{symbol}] Entry blocked: {pre_stop['reasons']}")
            return

        market = snap["market"]
        chain = market["optionChain"]
        direction = "CE" if signal_str == "BUY_CE" else "PE"
        spot_price = latest_candle_close(market.get("candles", [])) or float(
            chain[0].get("underlying_spot_price", 0) or 0
        )

        # Nearest ATM strike to the live spot (same spot shown in the alert).
        selected = select_atm_contract(chain, direction, spot_price, OTM_SKIP)
        if not selected or selected["price"] <= 0:
            selected = pick_best_option_contract(chain, direction, OTM_SKIP)
        if not selected or selected["price"] <= 0:
            logging.warning(f"[{symbol}] No valid strike found for {direction}")
            return

        instrument_key = selected["instrumentKey"]
        signal_premium = float(selected["price"])
        strike = int(selected.get("strike") or 0)
        expiry = market.get("expiry") or ""
        signal_id = f"{self.trade_date}:{signal_str}:{strike}:{expiry}"

        # Repeated signal / re-entry checks
        if BLOCK_REPEAT_SIGNAL and self.last_closed:
            if (self.last_closed.get("strike") == strike and
                    self.last_closed.get("direction") == direction):
                logging.info(
                    f"[{symbol}] Same strike+direction as last closed trade "
                    f"— blocked (BLOCK_REPEAT_SIGNAL)"
                )
                return
        if not ALLOW_REENTRY and signal_id == self.last_entry_signal_id:
            logging.info(f"[{symbol}] Same signal already traded — blocked (ALLOW_REENTRY=NO)")
            return

        # Lot size: live Upstox contract lookup
        resolved = resolve_instrument(
            UPSTOX_TOKEN,
            UNDERLYING_INSTRUMENT_KEYS.get(symbol, "NSE_INDEX|Nifty 50"),
            expiry,
            symbol,
        )
        lot_size = int(market.get("lotSize") or resolved.get("lot_size") or 65)
        expiry = expiry or resolved.get("expiry") or ""
        quantity = lot_size * LOTS
        trade_no = self.daily_trades + 1

        logging.info(
            f"[{symbol}] Entry signal {signal_str} strike={strike} "
            f"premium={signal_premium} qty={quantity} trade={trade_no}"
        )

        # Order delay: fill from the book ORDER_DELAY_MS after the trigger.
        if ORDER_DELAY_MS > 0:
            time.sleep(ORDER_DELAY_MS / 1000.0)

        # Live depth + fill
        try:
            depth = self._entry_depth(instrument_key)
        except MarketDepthError as e:
            logging.warning(f"[{symbol}] Entry skipped — depth error: {e}")
            return

        entry_source = depth.get("source", "")
        entry_bids_text = format_levels(depth.get("bids", []))
        entry_asks_text = format_levels(depth.get("asks", []))

        try:
            fill = PaperBroker.buy(depth, quantity)
        except SpreadTooWide as e:
            logging.warning(f"[{symbol}] Entry rejected — spread too wide: {e}")
            return
        except InsufficientLiquidity as e:
            logging.warning(f"[{symbol}] Entry rejected — low liquidity: {e}")
            return

        fill_price = fill["average_price"]
        paper_trade_id = ""
        if EXECUTION_MODE != "paper":
            order_result = self.order_gateway.place_order({
                "userId":        self.user_id,
                "executionMode": "live",
                "token":         UPSTOX_TOKEN,
                "instrumentKey": instrument_key,
                "direction":     direction,
                "quantity":      quantity,
                "price":         fill_price,
                "tradeType":     "buying",
                "underlyingSymbol": symbol,
            })
            if not order_result.get("success"):
                logging.error(f"[{symbol}] Live order failed: {order_result.get('error')}")
                return
            paper_trade_id = order_result.get("tradeId", "")
            fill_price = float(order_result.get("filledPrice") or fill_price)
        else:
            paper_trade_id = f"paper_{int(time.time() * 1000)}"

        # Charges: fetched once per day
        cost_model.ensure_initialized(instrument_key, quantity, fill_price, UPSTOX_TOKEN)

        slip = PaperBroker.slippage(signal_premium, fill_price)
        slippage_buffer = 0.0
        recovery_amount = 0.0
        trade1_net_loss = 0.0
        if trade_no == 2:
            trade1_net_loss = round(
                self.trade1_gross_loss + self.trade1_charges, 2
            )
            entry_slip_rs = (fill_price - signal_premium) * quantity
            t2_est_charges = cost_model.get_round_trip_charges(
                quantity, fill_price, fill_price
            )
            recovery_amount = max(
                0.0,
                self.trade1_gross_loss
                + self.trade1_charges
                + self.trade1_slippage
                + t2_est_charges
                + entry_slip_rs,
            )
            slippage_buffer = max(0.0, entry_slip_rs)
            logging.info(
                f"[{symbol}] Trade 2 recovery=₹{recovery_amount:.2f} "
                f"(T1 loss={self.trade1_gross_loss:.2f} chg={self.trade1_charges:.2f} "
                f"slip={self.trade1_slippage:.2f} t2est={t2_est_charges:.2f} "
                f"entry_slip={entry_slip_rs:.2f}) buffer=₹{slippage_buffer:.2f}"
            )

        vrd = snap["vrd"]
        breadth = market.get("breadth") or {}
        nifty_sentiment = evaluate_nifty_sentiment_from_advance_count(
            breadth.get("advances")
        )
        v3_signal = market.get("v3", "hold")
        position = Position(
            instrument_key=instrument_key,
            direction=direction,
            strike=strike,
            expiry=expiry,
            lot_size=lot_size,
            quantity=quantity,
            signal_name=signal_str,
            confidence=signal_obj.get("confidence", ""),
            total_score=max(signal_obj.get("bullScore", 0), signal_obj.get("bearScore", 0)),
            signal_premium=signal_premium,
            entry_price=fill_price,
            trade_no=trade_no,
            entry_time=now.strftime("%Y-%m-%d %H:%M:%S"),
            entry_spot=round(spot_price, 2),
            vix=float(vrd.get("vix") or 0),
            support_strike=float(vrd.get("supportWall") or 0),
            resistance_strike=float(vrd.get("resistanceWall") or 0),
            signal_id=signal_id,
            recovery_amount=round(recovery_amount, 2),
            trade1_net_loss=trade1_net_loss,
            slippage_buffer=round(slippage_buffer, 2),
            best_bid_at_entry=fill.get("best_bid", 0.0),
            best_ask_at_entry=fill.get("best_ask", 0.0),
            entry_depth_source=entry_source,
            entry_bids=entry_bids_text,
            entry_asks=entry_asks_text,
            slippage_rs=slip["slippage_rs"],
            slippage_pct=slip["slippage_pct"],
            paper_trade_id=paper_trade_id,
            nifty_sentiment=nifty_sentiment,
            v3_signal=v3_signal,
        )

        self.position = position
        self._last_eval_depth_at = float(depth.get("received_at", 0.0))
        self._last_rest_poll_at = 0.0
        self.daily_trades += 1
        self.last_entry_signal_id = signal_id
        logging.info(
            f"[{symbol}] Trade {trade_no} filled {direction} {strike} "
            f"@ ₹{fill_price} qty={quantity} SL=₹{position.initial_sl} "
            f"target=₹{position.target} ({position.target_pct * 100:.0f}%) "
            f"nifty={nifty_sentiment} v3={v3_signal}"
        )
        tg.entry_filled(position, fill, spot_price)

    # ── Monitor / exit ────────────────────────────────────────────────────────
    def _force_exit_now(self, pos: Position, now: datetime.datetime) -> bool:
        hhmm = (now.hour, now.minute)
        if hhmm >= (MARKET_CLOSE_H, MARKET_CLOSE_M):
            return True
        if pos.trade_no == 2 and hhmm >= (TRADE2_EXIT_H, TRADE2_EXIT_M):
            return True
        return False

    def _monitor(self, now: datetime.datetime) -> None:
        pos = self.position
        if pos is None:
            return

        force_exit = self._force_exit_now(pos, now)

        # Check on every WebSocket update. Fall back to REST when silent.
        depth = self._depth_from_ws(pos.instrument_key)
        if depth is not None:
            recv = float(depth.get("received_at", 0.0))
            if recv <= self._last_eval_depth_at and not force_exit:
                return
            self._last_eval_depth_at = recv
            if self._ws_fallback_active:
                self._ws_fallback_active = False
                logging.info("WebSocket feed recovered")
        else:
            self._alert_ws_fallback(pos.instrument_key)
            now_mono = time.monotonic()
            if not force_exit and now_mono - self._last_rest_poll_at < WS_FALLBACK_POLL_SEC:
                return
            self._last_rest_poll_at = now_mono
            try:
                depth = self.market_data.get_depth(pos.instrument_key)
            except MarketDepthError as e:
                logging.warning(f"[{pos.instrument_key}] Monitor depth error: {e}")
                return
            depth["source"] = "rest"

        best_bid = float(depth["best_bid"])
        stage_before = pos.stage
        reason = pos.evaluate(best_bid, force_exit=force_exit)

        if pos.trade_no == 2 and pos.stage != stage_before:
            logging.info(
                f"[{pos.instrument_key}] Trade 2 stage {pos.stage} at bid ₹{best_bid} "
                f"— SL moved to ₹{pos.current_sl}"
            )
            tg.trade2_stage(pos)

        if reason == "HOLD":
            return

        # Order delay: fill from the book ORDER_DELAY_MS after the trigger.
        if ORDER_DELAY_MS > 0:
            time.sleep(ORDER_DELAY_MS / 1000.0)
            fill_depth = self._fresh_depth_any(pos.instrument_key)
            if fill_depth is None:
                logging.warning(
                    f"[{pos.instrument_key}] Exit not filled ({reason}): "
                    f"no depth after delay — retry next tick"
                )
                return
        else:
            fill_depth = depth

        exit_source = fill_depth.get("source", "")
        exit_bids_text = format_levels(fill_depth.get("bids", []))
        exit_asks_text = format_levels(fill_depth.get("asks", []))

        # Exit fill at bid side VWAP
        try:
            exit_fill = PaperBroker.sell(fill_depth, pos.quantity)
        except InsufficientLiquidity as e:
            logging.warning(
                f"[{pos.instrument_key}] Exit not filled ({reason}): {e} — retry next tick"
            )
            return

        exit_price = exit_fill["average_price"]
        if EXECUTION_MODE != "paper":
            result = self.order_gateway.exit_order({
                "userId":        self.user_id,
                "executionMode": "live",
                "token":         UPSTOX_TOKEN,
                "position": {
                    "instrumentKey": pos.instrument_key,
                    "quantity":      pos.quantity,
                    "entryPrice":    pos.entry_price,
                    "tradeType":     "buying",
                },
                "exitPrice":     exit_price,
                "reason":        reason,
            })
            if not result.get("success"):
                logging.error(
                    f"[{pos.instrument_key}] Live exit failed: {result.get('error')} "
                    f"— retry next tick"
                )
                return
            exit_price = float(result.get("filledPrice") or exit_price)

        gross_pnl = round_paise((exit_price - pos.entry_price) * pos.quantity)
        charges = cost_model.get_round_trip_charges(
            pos.quantity, pos.entry_price, exit_price
        )
        net_pnl = round_paise(gross_pnl - charges)
        self.running_capital = round_paise(self.running_capital + net_pnl)

        # Day-state update (section 2.3 / 2.4)
        if pos.trade_no == 1:
            if reason == "INITIAL_SL":
                self.trade1_gross_loss = abs(gross_pnl)
                self.trade1_charges = charges
                self.trade1_slippage = round(
                    (pos.entry_price - pos.signal_premium) * pos.quantity, 2
                )
                self.trade1_sl_hit = True
                logging.info(
                    "Trade 1 stopped out — Trade 2 allowed "
                    f"(loss=₹{self.trade1_gross_loss:.2f} chg=₹{self.trade1_charges:.2f} "
                    f"slip=₹{self.trade1_slippage:.2f})"
                )
            else:
                self.profitable_exit_today = True
        else:
            self.profitable_exit_today = True

        self.last_closed = {"strike": pos.strike, "direction": pos.direction}

        journal.log_trade({
            "trade_date":         self.trade_date,
            "trade_no":           pos.trade_no,
            "direction":          pos.direction,
            "atm_strike":         pos.strike,
            "expiry":             pos.expiry,
            "lot_size":           pos.lot_size,
            "quantity":           pos.quantity,
            "signal_name":        pos.signal_name,
            "confidence":         pos.confidence,
            "total_score":        pos.total_score,
            "signal_premium":     pos.signal_premium,
            "best_bid_at_entry":  pos.best_bid_at_entry,
            "best_ask_at_entry":  pos.best_ask_at_entry,
            "fill_price":         pos.entry_price,
            "slippage_rs":        pos.slippage_rs,
            "slippage_pct":       pos.slippage_pct,
            "initial_sl":         pos.initial_sl,
            "target":             pos.target,
            "recovery_amount":    pos.recovery_amount,
            "trail_trigger":      pos.trail_trigger,
            "trail_activated":    (pos.trade_no == 2 and pos.stage >= 1),
            "trail_activated_at": pos.trail_activated_at,
            "highest_mtm":        round(pos.highest_mtm, 2),
            "exit_price":         exit_price,
            "exit_reason":        reason,
            "gross_pnl":          gross_pnl,
            "charges":            charges,
            "net_pnl":            net_pnl,
            "capital_deployed":   round_paise(pos.entry_price * pos.quantity),
            "entry_time":         pos.entry_time,
            "exit_time":          now.strftime("%Y-%m-%d %H:%M:%S"),
            "entry_spot":         pos.entry_spot,
            "vix":                pos.vix,
            "support_strike":     pos.support_strike,
            "resistance_strike":  pos.resistance_strike,
            "running_capital":    self.running_capital,
            "entry_depth_source": pos.entry_depth_source,
            "entry_bids":         pos.entry_bids,
            "entry_asks":         pos.entry_asks,
            "exit_depth_source":  exit_source,
            "exit_bids":          exit_bids_text,
            "exit_asks":          exit_asks_text,
        })

        logging.info(
            f"[{pos.instrument_key}] Trade {pos.trade_no} EXIT {reason} "
            f"entry=₹{pos.entry_price} exit=₹{exit_price} src={exit_source} "
            f"gross=₹{gross_pnl:.2f} charges=₹{charges:.2f} net=₹{net_pnl:.2f} "
            f"capital=₹{self.running_capital:.2f}"
        )
        tg.exited(pos, exit_price, gross_pnl, charges, net_pnl, reason,
                  self.running_capital)
        self.position = None

    # ── EOD reports ───────────────────────────────────────────────────────────
    def _eod_reports(self) -> None:
        rows = journal.get_today_rows(self.trade_date)
        tg.eod_summary(rows, self.running_capital)

        # Friday EOD CSV report + Telegram document
        weekly_stats = journal.get_weekly_stats()
        if weekly_stats is not None:
            caption = None
            try:
                path, all_stats = journal.export_weekly_report()
                caption = tg.format_stats(all_stats, "WEEKLY SUMMARY")
                if not tg.send_document(path, caption):
                    logging.warning("Weekly CSV upload failed — sending caption only")
                    tg._send(caption)
                else:
                    logging.info(f"Weekly report sent: {path}")
            except Exception as e:
                logging.warning(f"Weekly report failed: {e}")
                if caption:
                    tg._send(caption)
                else:
                    tg._send(tg.format_stats(weekly_stats, "WEEKLY SUMMARY"))

        # 30-session report
        session_num = journal.get_session_number(self.trade_date)
        if session_num >= 30:
            all_stats = journal.compute_stats(journal._read_rows())
            tg.session_report(all_stats, session_num)

        tg.stopped()

    # ── Main loop ─────────────────────────────────────────────────────────────
    def run(self) -> None:
        validate_config()
        logging.info(
            f"=== PINAKA Paper Engine Starting | Mode={'PAPER' if PAPER_TRADE else 'LIVE'} "
            f"| Trades/day=2 | Trade2 ext={TRADE2_EXTENDED_TARGET} ==="
        )
        logging.info(
            f"Settings: spread<={MAX_SPREAD_PCT}% MTM=₹{MTM_PROFIT_TRIGGER_INR:.0f} "
            f"SL={SL_PCT * 100:.0f}% target={TARGET_PCT * 100:.0f}% "
            f"max daily loss=₹{MAX_DAILY_LOSS:.0f} lots={LOTS}"
        )

        if not UPSTOX_TOKEN:
            tg._send("⛔ PINAKA — ERROR: UPSTOX_TOKEN not configured. Bot cannot start.")
            raise SystemExit(1)

        # Warmup: wait until 09:00 IST, then wait for 09:15 IST
        while True:
            now = get_ist_now()
            if now.hour > WARMUP_START_H or (
                now.hour == WARMUP_START_H and now.minute >= WARMUP_START_M
            ):
                break
            time.sleep(10)
        logging.info("Warmup: pre-fetching candles...")
        test_candles = fetch_candles_intraday(
            UPSTOX_TOKEN,
            UNDERLYING_INSTRUMENT_KEYS.get("NIFTY 50", "NSE_INDEX|Nifty 50"),
            "1minute",
        )
        logging.info(f"Warmup: {len(test_candles or [])} candles fetched")
        while True:
            now = get_ist_now()
            if now.hour > MARKET_OPEN_H or (
                now.hour == MARKET_OPEN_H and now.minute >= MARKET_OPEN_M
            ):
                break
            time.sleep(10)

        self.ws_feed = MarketFeed(UPSTOX_TOKEN)
        self.ws_feed.start()

        tg.started(self.running_capital)
        logging.info("=== ACTIVE LOOP STARTED ===")

        try:
            while True:
                now = get_ist_now()
                if now.strftime("%Y-%m-%d") != self.trade_date:
                    self._rollover(now)

                        # 0. Expiry-day check once per day
                self._refresh_expiry_info(now)

                # 1. Supervise open position every tick
                if self.position is not None:
                    self._monitor(now)

                # 2. No position open -> check new entries
                if self.position is None and not self._eod_done_pending(now):
                    if self._can_enter(now):
                        if time.time() - self.last_signal_at >= SIGNAL_CHECK_INTERVAL_SEC:
                            self.last_signal_at = time.time()
                            try:
                                self._try_entry(now)
                            except Exception as e:
                                logging.error(f"Entry error: {e}")
                    else:
                        # still run the daily-loss / gate check so alerts fire once
                        self._can_enter(now)

                # 2b. No more trades possible today -> close the bot now.
                if self._day_done(now):
                    logging.info(
                        "No more trades possible today — closing bot "
                        f"(trades={self.daily_trades}, "
                        f"profitable_exit={self.profitable_exit_today})"
                    )
                    break

                # 3. EOD: after 15:15 with no open position -> end day
                if ((now.hour, now.minute) >= (MARKET_CLOSE_H, MARKET_CLOSE_M)
                        and self.position is None):
                    break

                time.sleep(0.25 if self.position is not None else MONITOR_INTERVAL_SEC)
        except KeyboardInterrupt:
            logging.info("Bot interrupted by user")
        finally:
            if self.ws_feed is not None:
                self.ws_feed.stop()

        logging.info("=== EOD: running square-off / reports ===")
        self._eod_reports()

    @staticmethod
    def _eod_done_pending(now: datetime.datetime) -> bool:
        return (now.hour, now.minute) >= (MARKET_CLOSE_H, MARKET_CLOSE_M)


def run() -> None:
    Engine().run()
