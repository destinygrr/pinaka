# ─── journal.py ──────────────────────────────────────────────────────────────
# Trade journal CSV, session counter, stats and Friday weekly CSV report.
# Rules: REPO_LOGIC_NOTES section 5.1, 5.2.
import csv
import os
import datetime
from decimal import Decimal, ROUND_HALF_UP

from config import STARTING_CAPITAL

BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
DATA_DIR   = os.path.join(BASE_DIR, "data")
JOURNAL_PATH        = os.path.join(DATA_DIR, "trade_journal.csv")
SESSION_COUNTER_PATH = os.path.join(DATA_DIR, "session_counter.txt")

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

HEADERS = [
    "session_number", "trade_date", "trade_number_today", "trade_no",
    "direction", "atm_strike", "expiry", "lot_size", "quantity",
    "signal_name", "confidence", "total_score", "signal_premium",
    "best_bid_at_entry", "best_ask_at_entry", "fill_price",
    "slippage_rs", "slippage_pct", "initial_sl", "target",
    "recovery_amount", "trail_trigger", "trail_activated",
    "trail_activated_at", "highest_mtm", "exit_price", "exit_reason",
    "gross_pnl", "charges", "net_pnl", "capital_deployed",
    "entry_time", "exit_time", "entry_spot", "vix",
    "support_strike", "resistance_strike", "running_capital",
    "entry_depth_source", "entry_bids", "entry_asks",
    "exit_depth_source", "exit_bids", "exit_asks",
]

REPORT_EXTRA_HEADERS = [
    "cumulative_net_pnl", "peak_net_pnl", "drawdown", "cumulative_win_rate",
]


def _today_ist() -> str:
    return datetime.datetime.now(IST).strftime("%Y-%m-%d")


def _round2(value) -> float:
    try:
        return float(
            Decimal(str(value or 0)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        )
    except Exception:
        return 0.0


def _to_float(value, default=0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _ensure_journal() -> None:
    """Create the journal file, or migrate an old file in place."""
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(JOURNAL_PATH):
        with open(JOURNAL_PATH, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(HEADERS)
        return

    with open(JOURNAL_PATH, "r", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        current_header = next(reader, [])
        if current_header == HEADERS:
            return
        old_rows = list(csv.DictReader(f, fieldnames=current_header))

    migrated = []
    for old in old_rows:
        row = {}
        for key in HEADERS:
            if key in old and old.get(key) not in (None, ""):
                row[key] = old.get(key)
            else:
                row[key] = ""
        # Migration defaults (section 5.1)
        if row["net_pnl"] in ("", None) and row["gross_pnl"] not in ("", None):
            row["net_pnl"] = row["gross_pnl"]
        if row["charges"] in ("", None):
            row["charges"] = "0"
        if row["trade_no"] in ("", None):
            row["trade_no"] = row["trade_number_today"]
        if row["recovery_amount"] in ("", None):
            row["recovery_amount"] = "0"
        migrated.append(row)

    tmp_path = JOURNAL_PATH + ".tmp"
    with open(tmp_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADERS)
        writer.writeheader()
        for row in migrated:
            writer.writerow(row)
    os.replace(tmp_path, JOURNAL_PATH)


def _read_rows() -> list:
    _ensure_journal()
    with open(JOURNAL_PATH, "r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _row_net(row: dict) -> float:
    """Net P&L of a row. Old rows (no net_pnl) use gross_pnl."""
    net = row.get("net_pnl")
    if net not in (None, ""):
        return _to_float(net)
    return _to_float(row.get("gross_pnl"))


def get_session_number(trade_date: str = None) -> int:
    """
    Session counter: data/session_counter.txt stores "DATE,NUMBER".
    Same date -> same number. New date -> last session in CSV + 1.
    """
    _ensure_journal()
    trade_date = trade_date or _today_ist()
    if os.path.exists(SESSION_COUNTER_PATH):
        try:
            with open(SESSION_COUNTER_PATH, "r", encoding="utf-8") as f:
                parts = f.read().strip().split(",")
            if len(parts) == 2 and parts[0] == trade_date:
                return int(parts[1])
        except Exception:
            pass
    rows = _read_rows()
    last = 0
    for row in rows:
        try:
            last = max(last, int(float(row.get("session_number") or 0)))
        except (TypeError, ValueError):
            continue
    number = last + 1
    with open(SESSION_COUNTER_PATH, "w", encoding="utf-8") as f:
        f.write(f"{trade_date},{number}")
    return number


def log_trade(data: dict) -> dict:
    """
    Append one closed trade row. Called by engine.py after an exit.
    trade_number_today = count of today's rows + 1.
    Returns the full row that was written.
    """
    _ensure_journal()
    trade_date = data.get("trade_date") or _today_ist()
    rows = _read_rows()
    today_count = sum(1 for r in rows if r.get("trade_date") == trade_date)
    session_number = get_session_number(trade_date)

    row = {key: "" for key in HEADERS}
    row.update({
        "session_number":     session_number,
        "trade_date":         trade_date,
        "trade_number_today": today_count + 1,
    })
    for key, value in data.items():
        if key in row and value is not None:
            row[key] = value
    rows.append(row)

    with open(JOURNAL_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)
    return row


def get_today_rows(trade_date: str = None) -> list:
    trade_date = trade_date or _today_ist()
    return [r for r in _read_rows() if r.get("trade_date") == trade_date]


def get_running_capital(starting_capital: float = None) -> float:
    """STARTING_CAPITAL + sum of net_pnl of all journal rows."""
    base = STARTING_CAPITAL if starting_capital is None else starting_capital
    total = sum(_row_net(r) for r in _read_rows())
    return _round2(base + total)


def get_daily_pnl(trade_date: str = None) -> float:
    """Sum of net_pnl for today's rows."""
    return _round2(sum(_row_net(r) for r in get_today_rows(trade_date)))


def compute_stats(rows: list) -> dict:
    """
    Stats definitions (section 5.2):
      win = net_pnl > 0, loss = net_pnl < 0
      win_rate = wins / total * 100
      charges = gross_pnl - net_pnl
      max_drawdown = largest drop of cumulative net P&L from its running peak
      avg_rr = abs(avg win / avg loss)
    """
    total = len(rows)
    wins = [r for r in rows if _row_net(r) > 0]
    losses = [r for r in rows if _row_net(r) < 0]
    gross = sum(_to_float(r.get("gross_pnl")) for r in rows)
    net = sum(_row_net(r) for r in rows)
    charges = gross - net

    cumulative = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for r in rows:
        cumulative += _row_net(r)
        if cumulative > peak:
            peak = cumulative
        drawdown = peak - cumulative
        if drawdown > max_drawdown:
            max_drawdown = drawdown

    avg_win = (sum(_row_net(r) for r in wins) / len(wins)) if wins else 0.0
    avg_loss = (sum(_row_net(r) for r in losses) / len(losses)) if losses else 0.0
    avg_rr = abs(avg_win / avg_loss) if avg_loss else 0.0

    sessions = len({r.get("trade_date") for r in rows if r.get("trade_date")})

    return {
        "sessions":     sessions,
        "total_trades": total,
        "wins":         len(wins),
        "losses":       len(losses),
        "win_rate":     round(len(wins) / total * 100, 2) if total else 0.0,
        "gross_pnl":    _round2(gross),
        "charges":      _round2(charges),
        "net_pnl":      _round2(net),
        "max_drawdown": _round2(max_drawdown),
        "avg_rr":       round(avg_rr, 2),
    }


def get_weekly_stats() -> dict:
    """Friday only: stats over the last 5 days. Not Friday -> None."""
    today = datetime.datetime.now(IST).date()
    if today.weekday() != 4:   # Friday
        return None
    cutoff = (today - datetime.timedelta(days=5)).isoformat()
    rows = [r for r in _read_rows() if (r.get("trade_date") or "") >= cutoff]
    return compute_stats(rows)


def export_weekly_report() -> tuple:
    """
    Reads the FULL journal CSV, adds cumulative columns, writes
    data/weekly_report_<YYYY-MM-DD>.csv. Returns (path, stats of whole journal).
    """
    rows = _read_rows()
    today = _today_ist()
    path = os.path.join(DATA_DIR, f"weekly_report_{today}.csv")

    cumulative = 0.0
    peak = 0.0
    wins_so_far = 0
    extended = []
    for index, row in enumerate(rows, start=1):
        net = _row_net(row)
        cumulative += net
        if cumulative > peak:
            peak = cumulative
        if net > 0:
            wins_so_far += 1
        out = {key: row.get(key, "") for key in HEADERS}
        out["cumulative_net_pnl"]  = _round2(cumulative)
        out["peak_net_pnl"]        = _round2(peak)
        out["drawdown"]            = _round2(peak - cumulative)
        out["cumulative_win_rate"] = round(wins_so_far / index * 100, 2)
        extended.append(out)

    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADERS + REPORT_EXTRA_HEADERS)
        writer.writeheader()
        writer.writerows(extended)

    return path, compute_stats(rows)
