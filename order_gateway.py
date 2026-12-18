# ─── order_gateway.py ─────────────────────────────────────────────────────────
# Source: app/core/src/services/orderGateway.ts
# 1:1 port. No additions.

import requests
import logging
import time
import random
import string
from typing import Optional

from config import (
    DEFAULT_INITIAL_PAPER_BALANCE,
    UPSTOX_API_BASE,
)


class OrderGateway:
    """
    Source: orderGateway.ts
    Handles paper and live order placement and exit.
    """

    def __init__(self, upstox_api_base_url: str = UPSTOX_API_BASE):
        self.upstox_api_base_url = upstox_api_base_url
        # paper_accounts: {userId: PaperAccount dict}
        self._paper_accounts: dict = {}
        # paper_trades: {tradeId: PaperTradeRecord dict}
        self._paper_trades: dict = {}

    def get_or_create_paper_account(self, user_id: str) -> dict:
        """Source: orderGateway.ts → getOrCreatePaperAccount"""
        if user_id not in self._paper_accounts:
            self._paper_accounts[user_id] = {
                "id": f"paper_acc_{user_id}",
                "userId": user_id,
                "balance": DEFAULT_INITIAL_PAPER_BALANCE,
                "currency": "INR",
                "updatedAt": __import__("datetime").datetime.utcnow().isoformat(),
            }
        return self._paper_accounts[user_id]

    def reset_paper_account(self, user_id: str) -> dict:
        """Source: orderGateway.ts → resetPaperAccount"""
        account = {
            "id": f"paper_acc_{user_id}",
            "userId": user_id,
            "balance": DEFAULT_INITIAL_PAPER_BALANCE,
            "currency": "INR",
            "updatedAt": __import__("datetime").datetime.utcnow().isoformat(),
        }
        self._paper_accounts[user_id] = account
        # Cancel open trades for this user
        for trade_id, trade in self._paper_trades.items():
            if trade.get("accountId") == account["id"] and trade.get("status") == "OPEN":
                trade["status"] = "CANCELLED"
                trade["closedAt"] = __import__("datetime").datetime.utcnow().isoformat()
        return account

    def get_paper_trades(self, user_id: str) -> list:
        """Source: orderGateway.ts → getPaperTrades"""
        account = self.get_or_create_paper_account(user_id)
        return [t for t in self._paper_trades.values() if t.get("accountId") == account["id"]]

    def place_order(self, req: dict) -> dict:
        """
        Source: orderGateway.ts → placeOrder
        req keys: userId, executionMode, token, instrumentKey, direction,
                  quantity, price, tradeType, underlyingSymbol
        """
        if req.get("executionMode") == "paper":
            return self._place_paper_order(req)
        return self._place_live_upstox_order(req)

    def exit_order(self, req: dict) -> dict:
        """
        Source: orderGateway.ts → exitOrder
        req keys: userId, executionMode, token, position, exitPrice, reason
        """
        if req.get("executionMode") == "paper":
            return self._exit_paper_order(req)
        return self._exit_live_upstox_order(req)

    def _place_paper_order(self, req: dict) -> dict:
        """
        Source: orderGateway.ts → placePaperOrder
        0.1% simulated market slippage.
        Balance in PAISE.
        """
        import datetime
        account = self.get_or_create_paper_account(req["userId"])
        trade_type = req.get("tradeType", "buying")

        # 0.1% slippage — Source: orderGateway.ts exact
        slippage_multiplier = 1.001 if trade_type == "buying" else 0.999
        filled_price = round(req["price"] * slippage_multiplier * 100) / 100
        entry_value_paise = round(filled_price * req["quantity"] * 100)

        if trade_type == "buying" and account["balance"] < entry_value_paise:
            return {
                "success": False, "tradeId": "", "filledPrice": 0, "quantity": 0,
                "error": (
                    f"Insufficient paper balance: "
                    f"₹{account['balance']/100:.2f} required ₹{entry_value_paise/100:.2f}"
                ),
            }

        rand_suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=5))
        trade_id = f"paper_tr_{int(time.time() * 1000)}_{rand_suffix}"

        record = {
            "id": trade_id,
            "accountId": account["id"],
            "status": "OPEN",
            "instrumentKey": req["instrumentKey"],
            "direction": req["direction"],
            "quantity": req["quantity"],
            "entryPrice": round(filled_price * 100),   # paise
            "entryValue": entry_value_paise,
            "openedAt": datetime.datetime.utcnow().isoformat(),
            "metadata": {
                "tradeType": trade_type,
                "underlyingSymbol": req.get("underlyingSymbol"),
            },
        }
        self._paper_trades[trade_id] = record

        logging.info(
            f"[PAPER] BUY {req['direction']} {req['instrumentKey']} "
            f"qty={req['quantity']} filled={filled_price}"
        )

        return {
            "success": True,
            "tradeId": trade_id,
            "filledPrice": filled_price,
            "quantity": req["quantity"],
        }

    def _exit_paper_order(self, req: dict) -> dict:
        """
        Source: orderGateway.ts → exitPaperOrder
        0.1% simulated exit slippage.
        PnL credited back to balance in PAISE.
        """
        import datetime
        account = self.get_or_create_paper_account(req["userId"])
        position = req["position"]
        trade_type = position.get("tradeType", "buying")

        # 0.1% exit slippage — Source: orderGateway.ts exact
        slippage_multiplier = 0.999 if trade_type == "buying" else 1.001
        filled_exit_price = round(req["exitPrice"] * slippage_multiplier * 100) / 100

        is_selling = trade_type == "selling"
        entry_price = position["entryPrice"]
        pnl_per_unit = (
            (entry_price - filled_exit_price) if is_selling
            else (filled_exit_price - entry_price)
        )
        realized_pnl_paise = round(pnl_per_unit * position["quantity"] * 100)

        account["balance"] += realized_pnl_paise
        account["updatedAt"] = datetime.datetime.utcnow().isoformat()

        paper_trade_id = position.get("paperTradeId")
        if paper_trade_id and paper_trade_id in self._paper_trades:
            record = self._paper_trades[paper_trade_id]
            record["status"] = "CLOSED"
            record["exitPrice"] = round(filled_exit_price * 100)
            record["exitValue"] = round(filled_exit_price * position["quantity"] * 100)
            record["realizedPnl"] = realized_pnl_paise
            record["closedAt"] = datetime.datetime.utcnow().isoformat()
            record["metadata"] = {**(record.get("metadata") or {}), "exitReason": req.get("reason", "")}

        logging.info(
            f"[PAPER] EXIT {position.get('instrumentKey')} "
            f"filled={filled_exit_price} pnl={realized_pnl_paise/100:.2f}"
        )

        return {
            "success": True,
            "tradeId": paper_trade_id or f"exit_{int(time.time()*1000)}",
            "filledPrice": filled_exit_price,
            "quantity": position["quantity"],
        }

    def _place_live_upstox_order(self, req: dict) -> dict:
        """
        Source: orderGateway.ts → placeLiveUpstoxOrder
        Exact payload structure from source.
        """
        if not req.get("token"):
            return {"success": False, "tradeId": "", "filledPrice": 0, "quantity": 0,
                    "error": "Missing Upstox access token"}
        payload = {
            "instrument_token": req["instrumentKey"],
            "quantity": req["quantity"],
            "transaction_type": "BUY" if req.get("tradeType") == "buying" else "SELL",
            "order_type": "MARKET",
            "product": "I",
            "validity": "DAY",
            "price": 0,
            "trigger_price": 0,
            "disclosed_quantity": 0,
            "is_amo": False,
            "tag": f"algo-v5-{req.get('userId','')[:8]}",
        }
        try:
            resp = requests.post(
                f"{self.upstox_api_base_url}/order/place",
                headers={
                    "Authorization": f"Bearer {req['token']}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=10,
            )
            data = resp.json()
            if not resp.ok or data.get("status") == "error":
                error_msg = (
                    data.get("message")
                    or (data.get("errors") or [{}])[0].get("message")
                    or "Upstox order failed"
                )
                return {"success": False, "tradeId": "", "filledPrice": 0, "quantity": 0,
                        "error": error_msg}
            return {
                "success": True,
                "tradeId": data.get("data", {}).get("order_id") or f"upstox_{int(time.time()*1000)}",
                "filledPrice": req["price"],
                "quantity": req["quantity"],
            }
        except Exception as e:
            return {"success": False, "tradeId": "", "filledPrice": 0, "quantity": 0,
                    "error": str(e)}

    def _exit_live_upstox_order(self, req: dict) -> dict:
        """
        Source: orderGateway.ts → exitLiveUpstoxOrder
        Exact payload structure from source.
        """
        if not req.get("token"):
            return {"success": False, "tradeId": "", "filledPrice": 0, "quantity": 0,
                    "error": "Missing Upstox access token"}
        position = req["position"]
        opposite_transaction = "BUY" if position.get("tradeType") == "selling" else "SELL"
        payload = {
            "instrument_token": position["instrumentKey"],
            "quantity": position["quantity"],
            "transaction_type": opposite_transaction,
            "order_type": "MARKET",
            "product": "I",
            "validity": "DAY",
            "price": 0,
            "trigger_price": 0,
            "disclosed_quantity": 0,
            "is_amo": False,
            "tag": f"exit-{req.get('reason','')[:10]}",
        }
        try:
            resp = requests.post(
                f"{self.upstox_api_base_url}/order/place",
                headers={
                    "Authorization": f"Bearer {req['token']}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=10,
            )
            data = resp.json()
            if not resp.ok or data.get("status") == "error":
                return {"success": False, "tradeId": "", "filledPrice": 0, "quantity": 0,
                        "error": data.get("message") or "Failed to square off live position"}
            return {
                "success": True,
                "tradeId": data.get("data", {}).get("order_id") or f"exit_upstox_{int(time.time()*1000)}",
                "filledPrice": req["exitPrice"],
                "quantity": position["quantity"],
            }
        except Exception as e:
            return {"success": False, "tradeId": "", "filledPrice": 0, "quantity": 0,
                    "error": str(e)}
