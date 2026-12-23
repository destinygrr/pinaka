# ─── main.py ──────────────────────────────────────────────────────────────────
# Main entry point for the GitHub Actions trading bot.
# Source logic from:
#   useStrategyBot.ts    → polling loop, state machine, warmup
#   tenantManager.ts     → handleMarketTick, entry/exit evaluation
#   useTradeExecution.ts → evaluateAndEnter, evaluateAndExit
#
# Session: 9:00 AM IST warmup → 9:15 AM IST active → 3:15 PM IST EOD exit

import time
import logging
import datetime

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
    DEFAULT_INITIAL_PAPER_BALANCE,
    IST_TIMEZONE,
    WARMUP_START_H, WARMUP_START_M,
    MARKET_OPEN_H, MARKET_OPEN_M,
    MARKET_CLOSE_H, MARKET_CLOSE_M,
)
from market_service import (
    fetch_market_for_symbols,
    fetch_global_market_data,
    fetch_symbol_sentiment,
)
from indicators import compute_all_indicators
from strategy_engine import get_final_signal, should_exit, run_hard_stop_checks
from order_gateway import OrderGateway
from synthetic_calculators import get_lot_size_for_symbol
from alerts.telegram import (
    alert_warmup_complete,
    alert_signal_found,
    alert_entry,
    alert_exit,
    alert_daily_limit,
    alert_hard_stop,
    alert_error,
    alert_eod_summary,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)

IST = pytz.timezone(IST_TIMEZONE)

# ── Strategy config dict (matches StrategyConfig type from types.ts) ───────────
STRATEGY_CONFIG = {
    "underlyingMode": UNDERLYING_MODE,
    "multiSymbolExecutionMode": MULTI_SYMBOL_EXECUTION_MODE,
    "strongThreshold": STRONG_THRESHOLD,
    "moderateThreshold": MODERATE_THRESHOLD,
    "strongGap": STRONG_GAP,
    "moderateGap": MODERATE_GAP,
    "maxProfitPct": MAX_PROFIT_PCT,
    "maxLossPct": MAX_LOSS_PCT,
    "maxTradesPerDay": MAX_TRADES_PER_DAY,
    "lastEntryTime": LAST_ENTRY_TIME,
    "pollingIntervalSec": POLLING_INTERVAL_SEC,
    "minConfidence": MIN_CONFIDENCE,
    "otmSkip": OTM_SKIP,
    "executionMode": EXECUTION_MODE,
    "tradeType": TRADE_TYPE,
    "brentCrudeExtremeThreshold": BRENT_CRUDE_EXTREME_THRESHOLD,
    "brentCrudeOverhangThreshold": BRENT_CRUDE_OVERHANG_THRESHOLD,
    "exitCooldownSec": EXIT_COOLDOWN_SEC,
}


def get_ist_now() -> datetime.datetime:
    return datetime.datetime.now(IST)


def is_after_cutoff(now_ist: datetime.datetime) -> bool:
    """Source: tenantManager.ts → afterCutoff = isAfterCutoff(lastEntryTime)"""
    lh, lm = map(int, LAST_ENTRY_TIME.split(":"))
    return now_ist.hour > lh or (now_ist.hour == lh and now_ist.minute >= lm)


def is_market_open(now_ist: datetime.datetime) -> bool:
    after_open = (now_ist.hour > MARKET_OPEN_H or
                  (now_ist.hour == MARKET_OPEN_H and now_ist.minute >= MARKET_OPEN_M))
    before_close = (now_ist.hour < MARKET_CLOSE_H or
                    (now_ist.hour == MARKET_CLOSE_H and now_ist.minute < MARKET_CLOSE_M))
    return after_open and before_close


def wait_until_warmup():
    """Wait until 9:00 AM IST if started early."""
    while True:
        now = get_ist_now()
        if now.hour > WARMUP_START_H or (now.hour == WARMUP_START_H and now.minute >= WARMUP_START_M):
            return
        wait_secs = max(1, (WARMUP_START_H * 3600 + WARMUP_START_M * 60) - (now.hour * 3600 + now.minute * 60 + now.second))
        logging.info(f"Waiting {wait_secs}s for warmup start (9:00 AM IST)")
        time.sleep(min(wait_secs, 30))


def wait_until_market_open():
    """Wait until 9:15 AM IST."""
    while True:
        now = get_ist_now()
        if now.hour > MARKET_OPEN_H or (now.hour == MARKET_OPEN_H and now.minute >= MARKET_OPEN_M):
            return
        logging.info(f"Warmup: waiting for market open at 9:15 AM IST (now {now.strftime('%H:%M:%S')})")
        time.sleep(10)


def run_warmup(order_gateway: OrderGateway, user_id: str):
    """
    Source: useStrategyBot.ts warmup phase description.
    9:00–9:15 IST: validate token, pre-fetch candles, init state, send ready alert.
    """
    logging.info("=== WARMUP PHASE 9:00–9:15 AM IST ===")

    # Validate token
    if not UPSTOX_TOKEN:
        msg = "UPSTOX_TOKEN not set in secrets"
        logging.error(msg)
        alert_error(msg)
        raise SystemExit(1)

    # Init paper account
    account = order_gateway.get_or_create_paper_account(user_id)
    logging.info(f"Paper balance: ₹{account['balance']/100:.2f}")

    # Pre-fetch candles to verify API connectivity
    logging.info("Pre-fetching candles to verify Upstox connectivity...")
    from market_service import fetch_candles_intraday
    from config import UNDERLYING_INSTRUMENT_KEYS
    test_candles = fetch_candles_intraday(
        UPSTOX_TOKEN,
        UNDERLYING_INSTRUMENT_KEYS.get("NIFTY 50", "NSE_INDEX|Nifty 50"),
        "1minute",
    )
    if test_candles:
        logging.info(f"Warmup: {len(test_candles)} candles pre-fetched OK")
    else:
        logging.warning("Warmup: candle pre-fetch returned empty — API may not be ready yet")

    wait_until_market_open()
    alert_warmup_complete()
    logging.info("=== WARMUP COMPLETE — ENTERING ACTIVE LOOP ===")


def compute_pnl_pct(position: dict, current_price: float) -> float:
    entry_price = position.get("entryPrice", 0)
    if entry_price == 0:
        return 0.0
    trade_type = position.get("tradeType", "buying")
    if trade_type == "selling":
        return (entry_price - current_price) / entry_price * 100
    return (current_price - entry_price) / entry_price * 100


def run_tick(
    order_gateway: OrderGateway,
    user_id: str,
    bot_state: dict,
) -> None:
    """
    Source: useStrategyBot.ts → tick() + tenantManager.ts → handleMarketTick()
    One full polling cycle.
    """
    now_ist = get_ist_now()
    after_cutoff = is_after_cutoff(now_ist)
    config = STRATEGY_CONFIG

    target_symbols = [UNDERLYING_MODE]  # user confirmed: NIFTY 50 only

    logging.info(
        f"TICK state={bot_state['state']} "
        f"trades={bot_state['tradesCountToday']} "
        f"time={now_ist.strftime('%H:%M:%S')}"
    )

    # ── Fetch market data for all symbols ─────────────────────────────────────
    # Source: useStrategyBot.ts → fetchMarketForSymbols (shared breadth + global)
    market_map = fetch_market_for_symbols(UPSTOX_TOKEN, target_symbols)
    primary_market = market_map.get(UNDERLYING_MODE)

    if not primary_market or not primary_market.get("candles"):
        logging.warning("No candle data — skipping tick")
        return

    # ── Fetch global market data (VIX, FII, DII, News) ───────────────────────
    # Source: useStrategyBot.ts → fetchGlobalMarketData
    global_data = fetch_global_market_data(
        UPSTOX_TOKEN,
        primary_market.get("optionChain", []),
        target_symbols,
    )

    # ── Per-symbol: indicators + VRD + signal ─────────────────────────────────
    # Source: useStrategyBot.ts → Promise.all(targetSymbols.map(async (sym) => {...}))
    symbol_signals = {}
    symbol_indicators = {}
    symbol_vrds = {}
    symbol_hard_stops = {}

    for sym in target_symbols:
        sym_market = market_map.get(sym)
        if not sym_market or not sym_market.get("candles"):
            continue

        from config import UNDERLYING_INSTRUMENT_KEYS
        sym_indicators = compute_all_indicators(
            sym_market["candles"],
            sym_market["optionChain"],
        )

        target_instrument_key = UNDERLYING_INSTRUMENT_KEYS.get(sym, "NSE_INDEX|Nifty 50")

        sym_vrd = fetch_symbol_sentiment(
            UPSTOX_TOKEN,
            sym,
            target_instrument_key,
            sym_market["optionChain"],
            sym_indicators,
            primary_market.get("breadth"),
            primary_market.get("giftNifty"),
            global_data,
        )

        sym_signal_data = {
            "v3": sym_market.get("v3", "hold"),
            "indicators": sym_indicators,
            "vrd": sym_vrd,
            "globalIndices": sym_market.get("globalIndices", []),
        }

        sym_signal = get_final_signal(sym_signal_data, config)
        symbol_signals[sym] = sym_signal
        symbol_indicators[sym] = sym_indicators
        symbol_vrds[sym] = sym_vrd
        symbol_hard_stops[sym] = run_hard_stop_checks(sym_vrd)

        logging.info(
            f"[{sym}] bull={sym_signal['bullScore']} bear={sym_signal['bearScore']} "
            f"→ {sym_signal['signal']} ({sym_signal['confidence']})"
        )

    primary_vrd = symbol_vrds.get(UNDERLYING_MODE)
    if primary_vrd:
        ad = primary_vrd.get("advancesDeclines") or {}
        logging.info(
            f"mmi={( primary_vrd.get('mmi') or {}).get('score')} "
            f"vix={primary_vrd.get('vix')} "
            f"pe={( primary_vrd.get('niftyPe') or {}).get('pe')} "
            f"A/D={ad.get('advances')}↑{ad.get('declines')}↓"
        )

    primary_hard_stop = symbol_hard_stops.get(UNDERLYING_MODE) or {
        "blocked": False, "blockedDirection": "NONE", "reasons": []
    }

    # Hard stop — block ALL new entries if BOTH directions blocked
    if primary_hard_stop.get("blocked") and primary_hard_stop.get("blockedDirection") == "BOTH":
        has_open = any(v is not None for v in bot_state["positions"].values())
        if not has_open:
            logging.warning(f"HARD STOP: {primary_hard_stop['reasons']}")
            alert_hard_stop(primary_hard_stop["reasons"])
            bot_state["state"] = "STOPPED"
            return

    # ── EOD: square off all open positions ────────────────────────────────────
    # Source: tenantManager.ts → afterCutoff → manualExit
    if after_cutoff:
        logging.info("After cutoff — running EOD square-off")
        for sym in list(bot_state["positions"].keys()):
            pos = bot_state["positions"].get(sym)
            if pos:
                _exit_position(order_gateway, bot_state, user_id, sym, pos,
                               pos.get("currentPrice", pos["entryPrice"]),
                               "15:15 EOD Cutoff Square-off", primary_market)
        bot_state["state"] = "STOPPED"
        return

    # ── 1. Supervise active positions ─────────────────────────────────────────
    # Source: tenantManager.ts → handleMarketTick → position supervision block
    for sym in list(bot_state["positions"].keys()):
        pos = bot_state["positions"].get(sym)
        if not pos:
            continue

        sym_market = market_map.get(sym)
        option_chain = (sym_market or {}).get("optionChain", [])

        # Update current price from option chain
        opt_row = next(
            (r for r in option_chain
             if r.get("call_options", {}).get("instrument_key") == pos["instrumentKey"]
             or r.get("put_options", {}).get("instrument_key") == pos["instrumentKey"]),
            None,
        )
        if opt_row:
            if pos["direction"] == "CE":
                current_price = opt_row.get("call_options", {}).get("market_data", {}).get("ltp", pos.get("currentPrice", pos["entryPrice"]))
            else:
                current_price = opt_row.get("put_options", {}).get("market_data", {}).get("ltp", pos.get("currentPrice", pos["entryPrice"]))
        else:
            current_price = pos.get("currentPrice", pos["entryPrice"])

        pos["currentPrice"] = current_price

        # Track peakFavorablePrice — Source: tenantManager.ts exact
        if not pos.get("peakFavorablePrice"):
            pos["peakFavorablePrice"] = current_price
        else:
            if pos.get("tradeType") == "selling":
                pos["peakFavorablePrice"] = min(pos["peakFavorablePrice"], current_price)
            else:
                pos["peakFavorablePrice"] = max(pos["peakFavorablePrice"], current_price)

        # Unrealized PnL
        pnl_per_unit = (
            (pos["entryPrice"] - current_price) if pos.get("tradeType") == "selling"
            else (current_price - pos["entryPrice"])
        )
        pos["unrealizedPnl"] = round(pnl_per_unit * pos["quantity"] * 100) / 100

        # Hard stop check on active position
        # Source: tenantManager.ts → runHardStopChecks(position, signalData, config)
        sym_indicators = symbol_indicators.get(sym)
        if sym_indicators:
            sig_data_for_exit = {
                "v3": (sym_market or {}).get("v3", "hold"),
                "indicators": sym_indicators,
                "vrd": symbol_vrds.get(sym),
            }
            hard_stop_pos = run_hard_stop_checks(pos, sig_data_for_exit, config)
            if hard_stop_pos.get("triggered") or hard_stop_pos.get("blocked"):
                reason = (hard_stop_pos.get("reasons") or ["Hard Stop / Trailing SL"])[0]
                _exit_position(order_gateway, bot_state, user_id, sym, pos,
                               current_price, reason, primary_market)
                continue

        # shouldExit check
        # Source: useTradeExecution.ts → evaluateAndExit → shouldExit
        sym_sig_data = {
            "v3": (sym_market or {}).get("v3", "hold"),
            "indicators": symbol_indicators.get(sym, {}),
            "vrd": symbol_vrds.get(sym),
        }
        exit_decision = should_exit(pos, sym_sig_data, current_price, config)
        if exit_decision["exit"]:
            _exit_position(order_gateway, bot_state, user_id, sym, pos,
                           current_price, exit_decision["reason"], primary_market)

    # ── 2. Evaluate new entries ────────────────────────────────────────────────
    # Source: tenantManager.ts → entry block + useTradeExecution.ts → evaluateAndEnter
    if bot_state["state"] != "RUNNING" or after_cutoff:
        return

    for sym in target_symbols:
        # Daily trade count per symbol — Source: tenantManager.ts exact
        trades_count = bot_state["tradesCountPerSymbol"].get(sym, 0)
        if trades_count >= config["maxTradesPerDay"]:
            alert_daily_limit(sym, config["maxTradesPerDay"])
            continue

        # Exit cooldown per symbol — Source: tenantManager.ts + useTradeExecution.ts
        last_exit = bot_state["lastExitTimes"].get(sym, 0)
        cooldown_ms = config["exitCooldownSec"] * 1000
        if (time.time() * 1000 - last_exit) < cooldown_ms:
            logging.info(f"[{sym}] in exit cooldown — skipping")
            continue

        if bot_state["positions"].get(sym) is not None:
            continue

        sym_signal = symbol_signals.get(sym)
        if not sym_signal:
            continue

        signal = sym_signal.get("signal")
        if signal not in ("BUY_CE", "BUY_PE"):
            continue

        # Per-symbol hard stop — Source: useTradeExecution.ts exact
        sym_hard_stop = symbol_hard_stops.get(sym) or primary_hard_stop
        if sym_hard_stop.get("blocked"):
            bd = sym_hard_stop.get("blockedDirection", "NONE")
            if bd == "BOTH" or (bd == "CE" and signal == "BUY_CE") or (bd == "PE" and signal == "BUY_PE"):
                logging.warning(f"[{sym}] Entry {signal} blocked: {sym_hard_stop['reasons']}")
                continue

        sym_market = market_map.get(sym)
        if not sym_market or not sym_market.get("optionChain"):
            continue

        direction = "CE" if signal == "BUY_CE" else "PE"
        option_chain = sym_market["optionChain"]

        # Strike selection — Source: syntheticCalculators.ts → pickBestOptionContract
        from synthetic_calculators import pick_best_option_contract
        selected = pick_best_option_contract(option_chain, direction, config["otmSkip"])
        if not selected or selected["price"] <= 0:
            logging.warning(f"[{sym}] No valid strike found for {direction}")
            continue

        instrument_key = selected["instrumentKey"]
        ltp = selected["price"]

        # Quantity — Source: useTradeExecution.ts exact
        # full → lotSize * 2, half → lotSize * 1
        lot_size = (
            sym_market.get("lotSize")
            or get_lot_size_for_symbol(
                (option_chain[0].get("call_options", {}).get("trading_symbol") or sym)
            )
        )
        if sym_signal.get("positionSize") == "full":
            qty = lot_size * 2
        else:
            qty = lot_size

        # tradeType — Source: useTradeExecution.ts exact
        # For 'buying': direction = same as signal
        # For 'selling': direction = opposite of signal (not applicable here, tradeType='buying')
        trade_type = config["tradeType"]   # 'buying'

        logging.info(f"[{sym}] placing BUY {direction} {instrument_key} qty={qty} ltp={ltp}")
        alert_signal_found(sym, signal, sym_signal["confidence"], sym_signal["bullScore"], sym_signal["bearScore"])

        order_result = order_gateway.place_order({
            "userId": user_id,
            "executionMode": config["executionMode"],
            "token": UPSTOX_TOKEN if config["executionMode"] == "live" else None,
            "instrumentKey": instrument_key,
            "direction": direction,
            "quantity": qty,
            "price": ltp,
            "tradeType": trade_type,
            "underlyingSymbol": sym,
        })

        if order_result["success"]:
            new_position = {
                "instrumentKey": instrument_key,
                "direction": direction,
                "entryPrice": order_result["filledPrice"],
                "currentPrice": order_result["filledPrice"],
                "unrealizedPnl": 0,
                "quantity": order_result["quantity"],
                "lotSize": lot_size,
                "entryTime": datetime.datetime.utcnow().isoformat(),
                "tradeId": int(time.time() * 1000),
                "executionMode": config["executionMode"],
                "tradeType": trade_type,
                "paperTradeId": order_result.get("tradeId"),
                "peakFavorablePrice": order_result["filledPrice"],
                "underlyingSymbol": sym,
            }
            bot_state["positions"][sym] = new_position
            bot_state["state"] = "ORDERED"
            bot_state["tradesCountToday"] = bot_state.get("tradesCountToday", 0) + 1
            bot_state["tradesCountPerSymbol"][sym] = bot_state["tradesCountPerSymbol"].get(sym, 0) + 1

            alert_entry(sym, direction, instrument_key, order_result["filledPrice"], qty, config["executionMode"])
            logging.info(f"[{sym}] Position opened: {direction} @ {order_result['filledPrice']}")
        else:
            logging.error(f"[{sym}] Order failed: {order_result.get('error')}")


def _exit_position(
    order_gateway: OrderGateway,
    bot_state: dict,
    user_id: str,
    sym: str,
    pos: dict,
    exit_price: float,
    reason: str,
    primary_market: dict,
) -> None:
    """Exit a single position. Source: tenantManager.ts → manualExit logic."""
    config = STRATEGY_CONFIG
    result = order_gateway.exit_order({
        "userId": user_id,
        "executionMode": config["executionMode"],
        "token": UPSTOX_TOKEN if config["executionMode"] == "live" else None,
        "position": pos,
        "exitPrice": exit_price,
        "reason": reason,
    })
    if result["success"]:
        pnl_per_unit = (
            (pos["entryPrice"] - result["filledPrice"]) if pos.get("tradeType") == "selling"
            else (result["filledPrice"] - pos["entryPrice"])
        )
        total_pnl = round(pnl_per_unit * pos["quantity"], 2)
        bot_state["positions"][sym] = None
        bot_state["lastExitTimes"][sym] = int(time.time() * 1000)
        bot_state["totalRealizedPnl"] = bot_state.get("totalRealizedPnl", 0.0) + total_pnl

        has_other = any(v is not None for v in bot_state["positions"].values())
        if not has_other:
            bot_state["state"] = "RUNNING"

        alert_exit(sym, pos["direction"], reason,
                   pos["entryPrice"], result["filledPrice"], total_pnl,
                   config["executionMode"])
        logging.info(f"[{sym}] Exit: {reason} | pnl=₹{total_pnl:.2f}")
    else:
        logging.error(f"[{sym}] Exit order failed: {result.get('error')}")


def main():
    logging.info(f"=== Algo Trade Bot Starting | Mode={'PAPER' if PAPER_TRADE else 'LIVE'} ===")

    if not UPSTOX_TOKEN:
        alert_error("UPSTOX_TOKEN not configured. Bot cannot start.")
        raise SystemExit(1)

    user_id = "default_user"

    order_gateway = OrderGateway()

    # ── Initial bot state — Source: tenantManager.ts → getOrCreateUser ────────
    now_ist = get_ist_now()
    bot_state = {
        "userId": user_id,
        "state": "IDLE",
        "executionMode": EXECUTION_MODE,
        "positions": {"NIFTY 50": None, "BANKNIFTY": None, "FINNIFTY": None},
        "tradesCountToday": 0,
        "tradesCountPerSymbol": {},
        "lastTradeDate": now_ist.strftime("%Y-%m-%d"),
        "lastExitTimes": {},
        "totalRealizedPnl": 0.0,
        "paperBalance": DEFAULT_INITIAL_PAPER_BALANCE,
        "updatedAt": now_ist.isoformat(),
        "error": None,
    }

    # ── Wait for 9:00 AM IST warmup window ───────────────────────────────────
    wait_until_warmup()

    # ── Warmup phase 9:00–9:15 IST ───────────────────────────────────────────
    run_warmup(order_gateway, user_id)

    # ── Set state to RUNNING ──────────────────────────────────────────────────
    # Source: tenantManager.ts → startBot → state = RUNNING
    bot_state["state"] = "RUNNING"

    # ── Active polling loop 9:15 AM–3:15 PM IST ──────────────────────────────
    # Source: useStrategyBot.ts → scheduleNext → loop
    try:
        while True:
            now_ist = get_ist_now()

            # Daily rollover check — Source: tenantManager.ts exact
            current_date = now_ist.strftime("%Y-%m-%d")
            if bot_state["lastTradeDate"] != current_date:
                bot_state["lastTradeDate"] = current_date
                bot_state["tradesCountToday"] = 0
                bot_state["tradesCountPerSymbol"] = {}

            # Stop after 3:15 PM IST
            if is_after_cutoff(now_ist) and not any(
                v is not None for v in bot_state["positions"].values()
            ):
                logging.info("After 3:15 PM IST and no open positions — stopping bot")
                break

            if bot_state["state"] in ("IDLE", "STOPPED"):
                logging.info(f"Bot state={bot_state['state']} — exiting loop")
                break

            try:
                run_tick(order_gateway, user_id, bot_state)
            except Exception as e:
                msg = str(e)
                logging.error(f"Tick error: {msg}")
                alert_error(f"Tick error: {msg}")
                bot_state["error"] = msg

            # Sleep for polling interval — Source: useStrategyBot.ts → config.pollingIntervalSec
            time.sleep(POLLING_INTERVAL_SEC)

    except KeyboardInterrupt:
        logging.info("Bot interrupted by user")
    finally:
        # ── EOD Summary ───────────────────────────────────────────────────────
        account = order_gateway.get_or_create_paper_account(user_id)
        total_trades = sum(bot_state["tradesCountPerSymbol"].values())
        alert_eod_summary(total_trades, bot_state["totalRealizedPnl"], account["balance"])
        logging.info(
            f"=== Bot ended | Trades={total_trades} | "
            f"PnL=₹{bot_state['totalRealizedPnl']:.2f} | "
            f"Balance=₹{account['balance']/100:.2f} ==="
        )


if __name__ == "__main__":
    main()
