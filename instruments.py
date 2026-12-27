# ─── instruments.py ──────────────────────────────────────────────────────────
# Instrument / lot size lookup from live Upstox option contracts.
from market_service import fetch_option_contracts
from synthetic_calculators import resolve_contract_lot_size, get_lot_size_for_symbol


def resolve_instrument(token: str, instrument_key: str, expiry: str = None,
                       symbol: str = "NIFTY 50") -> dict:
    """
    Live Upstox contract lookup at entry time.
    Returns {lot_size, expiry, tick_size}.
    Falls back to the local lot size map when the API has no lot size.
    """
    data = fetch_option_contracts(token, instrument_key)
    contracts = data.get("data", []) or []
    expiries = data.get("expiries", []) or []
    use_expiry = expiry or (expiries[0] if expiries else None)

    lot_size = resolve_contract_lot_size(contracts, use_expiry)
    if not lot_size:
        lot_size = get_lot_size_for_symbol(symbol)

    contract = next(
        (c for c in contracts if c.get("expiry") == use_expiry),
        contracts[0] if contracts else {},
    )
    tick_size = (
        contract.get("tick_size")
        or contract.get("minimum_tick")
        or 0.05
    )
    return {
        "lot_size": int(lot_size) if lot_size else 1,
        "expiry": use_expiry or contract.get("expiry") or "",
        "tick_size": tick_size,
    }
