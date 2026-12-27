# ─── cost_model.py ───────────────────────────────────────────────────────────
# Charges model. Rules: REPO_LOGIC_NOTES section 3.1.
#   - Upstox charges API is called ONCE per calendar day (BUY + SELL).
#   - Rates are kept in memory for the whole day. No per-trade API call.
#   - Any failure -> fallback rates.
import datetime
import logging
import requests

from config import UPSTOX_API_BASE, UPSTOX_ACCESS_TOKEN
from paper_broker import round_paise

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

# Fallback rates (per REPO_LOGIC_NOTES section 3.1)
FALLBACK_BROKERAGE_PER_ORDER = 10.0      # Rs 10 per order (Rs 20 round trip)
FALLBACK_STT_SELL            = 0.0015    # 0.15% on SELL premium
FALLBACK_TXN                 = 0.0003553 # 0.03553% both sides
FALLBACK_STAMP_BUY           = 0.00003   # 0.003% on BUY
FALLBACK_SEBI                = 0.000001  # 0.0001% both sides
FALLBACK_IPFT                = 0.000001  # 0.0001% both sides
FALLBACK_GST                 = 0.18      # 18% on (brokerage + txn + sebi + ipft)


class CostModel:
    def __init__(self):
        self._date = None
        self._initialized = False
        self._rates = self._fallback_rates()

    @staticmethod
    def _fallback_rates() -> dict:
        return {
            "brokerage_per_order": FALLBACK_BROKERAGE_PER_ORDER,
            "stt_sell":            FALLBACK_STT_SELL,
            "txn":                 FALLBACK_TXN,
            "stamp_buy":           FALLBACK_STAMP_BUY,
            "sebi":                FALLBACK_SEBI,
            "ipft":                FALLBACK_IPFT,
            "gst_rate":            FALLBACK_GST,
            "source":              "fallback",
        }

    @staticmethod
    def _today() -> str:
        return datetime.datetime.now(IST).strftime("%Y-%m-%d")

    @staticmethod
    def _num(value) -> float:
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    def _parse_component(self, data: dict) -> dict:
        """Sum the charge fields from one charges API response."""
        charges = (data.get("data") or {}).get("charges") or data.get("charges") or {}
        taxes = charges.get("taxes") or {}
        other = charges.get("other_charges") or {}
        return {
            "brokerage": self._num(charges.get("brokerage")),
            "stt":       self._num(taxes.get("stt")),
            "stamp":     self._num(taxes.get("stamp_duty")),
            "gst":       self._num(taxes.get("gst")),
            "txn":       self._num(other.get("transaction")),
            "sebi":      self._num(other.get("sebi_turnover")),
            "ipft":      self._num(other.get("ipft")),
            "clearing":  self._num(other.get("clearing")),
        }

    def _fetch_charges(self, token: str, instrument_token: str,
                       qty: int, price: float, transaction_type: str):
        try:
            resp = requests.get(
                f"{UPSTOX_API_BASE}/charges/brokerage",
                params={
                    "instrument_token": instrument_token,
                    "quantity": qty,
                    "product": "I",
                    "transaction_type": transaction_type,
                    "price": price,
                },
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {token}",
                },
                timeout=10,
            )
            if resp.status_code != 200:
                logging.warning(
                    f"Charges API {transaction_type} HTTP {resp.status_code} — fallback"
                )
                return None
            return self._parse_component(resp.json())
        except Exception as e:
            logging.warning(f"Charges API {transaction_type} error: {e} — fallback")
            return None

    def ensure_initialized(self, instrument_token: str, qty: int,
                           price: float, token: str = None) -> None:
        """Fetch the day's charge rates once. Safe to call at every entry."""
        today = self._today()
        if self._initialized and self._date == today:
            return
        token = token if token is not None else UPSTOX_ACCESS_TOKEN
        if not token or not instrument_token or qty <= 0 or price <= 0:
            self._rates = self._fallback_rates()
            self._date = today
            self._initialized = True
            logging.info("Charges: fallback rates (missing token/instrument)")
            return

        buy = self._fetch_charges(token, instrument_token, qty, price, "BUY")
        sell = self._fetch_charges(token, instrument_token, qty, price, "SELL")
        if buy is None or sell is None:
            self._rates = self._fallback_rates()
            self._date = today
            self._initialized = True
            logging.info("Charges: fallback rates")
            return

        value = qty * price
        turnover = 2 * value
        brokerage = buy["brokerage"] + sell["brokerage"]
        stt = buy["stt"] + sell["stt"]
        stamp = buy["stamp"] + sell["stamp"]
        txn = buy["txn"] + sell["txn"]
        sebi = buy["sebi"] + sell["sebi"]
        ipft = buy["ipft"] + sell["ipft"]
        gst = buy["gst"] + sell["gst"]

        brokerage_per_order = brokerage / 2
        stt_sell = stt / value if value > 0 else 0.0
        txn_rate = txn / turnover if turnover > 0 else 0.0
        stamp_buy = stamp / value if value > 0 else 0.0
        sebi_rate = sebi / turnover if turnover > 0 else 0.0
        ipft_rate = ipft / turnover if turnover > 0 else 0.0
        gst_base = brokerage + txn + sebi + ipft
        gst_rate = gst / gst_base if gst_base > 0 else 0.0

        # Sanity guards
        ok = (
            0.0 <= gst_rate <= 0.5
            and 0.0 <= stt_sell <= 0.01
            and 0.0 <= txn_rate <= 0.01
            and 0.0 <= brokerage_per_order <= 100.0
        )
        if not ok:
            self._rates = self._fallback_rates()
            logging.warning("Charges API rates failed sanity check — fallback rates")
        else:
            self._rates = {
                "brokerage_per_order": brokerage_per_order,
                "stt_sell":            stt_sell,
                "txn":                 txn_rate,
                "stamp_buy":           stamp_buy,
                "sebi":                sebi_rate,
                "ipft":                ipft_rate,
                "gst_rate":            gst_rate,
                "source":              "upstox",
            }
            logging.info(
                f"Charges API rates loaded: brokerage/order=₹{brokerage_per_order:.2f} "
                f"STT={stt_sell:.6f} txn={txn_rate:.8f} stamp={stamp_buy:.6f} "
                f"GST={gst_rate:.4f}"
            )
        self._date = today
        self._initialized = True

    def get_round_trip_charges(self, qty: int, buy_price: float,
                               sell_price: float = None) -> float:
        """Round-trip charges for qty bought at buy_price and sold at sell_price."""
        if sell_price is None:
            sell_price = buy_price
        r = self._rates
        buy_value = qty * buy_price
        sell_value = qty * sell_price
        turnover = buy_value + sell_value

        brokerage = r["brokerage_per_order"] * 2
        stt = sell_value * r["stt_sell"]
        txn = turnover * r["txn"]
        stamp = buy_value * r["stamp_buy"]
        sebi = turnover * r["sebi"]
        ipft = turnover * r["ipft"]
        gst = (brokerage + txn + sebi + ipft) * r["gst_rate"]
        total = brokerage + stt + txn + stamp + sebi + ipft + gst
        return round_paise(total)


cost_model = CostModel()
