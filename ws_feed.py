# ─── ws_feed.py ───────────────────────────────────────────────────────────────
# Live 5-level bid/ask depth from the Upstox V3 WebSocket feed.
#   - URL:  wss://api.upstox.com/v3/feed/market-data-feed
#   - Auth: Authorization: Bearer <token> header
#   - Mode: "full"  (LTP + 5 market-level quotes)
#   - Messages are protobuf (FeedResponse). Decoded here without extra libs.
# The feed runs in a background thread and keeps the latest depth per key.
# A snapshot is only returned when it is newer than max_age seconds.
import json
import logging
import ssl
import struct
import threading
import time
import uuid

import websocket

from config import UPSTOX_TOKEN

WS_URL = "wss://api.upstox.com/v3/feed/market-data-feed"


# ── Protobuf wire decoding (FeedResponse) ─────────────────────────────────────
# Schema: com.upstox.marketdatafeederv3udapi.rpc.proto
def _varint(buf: bytes, i: int):
    result = 0
    shift = 0
    while True:
        if i >= len(buf):
            raise ValueError("truncated varint")
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, i
        shift += 7
        if shift > 70:
            raise ValueError("varint too long")


def _iter_fields(buf: bytes):
    """Yield (field_number, wire_type, value) for one protobuf message."""
    i = 0
    n = len(buf)
    while i < n:
        tag, i = _varint(buf, i)
        field = tag >> 3
        wire = tag & 7
        if wire == 0:
            val, i = _varint(buf, i)
        elif wire == 1:
            if i + 8 > n:
                raise ValueError("truncated fixed64")
            val = struct.unpack_from("<d", buf, i)[0]
            i += 8
        elif wire == 2:
            ln, i = _varint(buf, i)
            if i + ln > n:
                raise ValueError("truncated bytes")
            val = buf[i:i + ln]
            i += ln
        elif wire == 5:
            if i + 4 > n:
                raise ValueError("truncated fixed32")
            val = struct.unpack_from("<f", buf, i)[0]
            i += 4
        else:
            raise ValueError(f"unsupported wire type {wire}")
        yield field, wire, val


def _parse_ltpc(buf: bytes):
    ltp = 0.0
    ltt = 0
    ltq = 0
    cp = 0.0
    for field, wire, val in _iter_fields(buf):
        if field == 1 and wire == 1:
            ltp = float(val)
        elif field == 2 and wire == 0:
            ltt = int(val)
        elif field == 3 and wire == 0:
            ltq = int(val)
        elif field == 4 and wire == 1:
            cp = float(val)
    return ltp, ltt, ltq, cp


def _parse_quote(buf: bytes):
    bid_q = 0
    bid_p = 0.0
    ask_q = 0
    ask_p = 0.0
    for field, wire, val in _iter_fields(buf):
        if field == 1 and wire == 0:
            bid_q = int(val)
        elif field == 2 and wire == 1:
            bid_p = float(val)
        elif field == 3 and wire == 0:
            ask_q = int(val)
        elif field == 4 and wire == 1:
            ask_p = float(val)
    return bid_p, bid_q, ask_p, ask_q


def _parse_market_ff(buf: bytes):
    """MarketFullFeed: field 1 LTPC, field 2 MarketLevel."""
    ltp = 0.0
    ltt = 0
    quotes = []
    for field, wire, val in _iter_fields(buf):
        if field == 1 and wire == 2:
            ltp, ltt, _, _ = _parse_ltpc(val)
        elif field == 2 and wire == 2:
            for f2, w2, v2 in _iter_fields(val):
                if f2 == 1 and w2 == 2:
                    quotes.append(_parse_quote(v2))
    return ltp, ltt, quotes


def _parse_feed(buf: bytes):
    """Feed: field 1 LTPC, field 2 FullFeed(marketFF=1, indexFF=2)."""
    ltp = 0.0
    ltt = 0
    quotes = []
    for field, wire, val in _iter_fields(buf):
        if field == 1 and wire == 2:
            ltp, ltt, _, _ = _parse_ltpc(val)
        elif field == 2 and wire == 2:
            for f2, w2, v2 in _iter_fields(val):
                if f2 == 1 and w2 == 2:
                    ltp2, ltt2, q2 = _parse_market_ff(v2)
                    ltp = ltp2 or ltp
                    ltt = ltt2 or ltt
                    quotes.extend(q2)
    bids = []
    asks = []
    for bid_p, bid_q, ask_p, ask_q in quotes:
        if bid_p > 0 and bid_q > 0:
            bids.append((bid_p, bid_q))
        if ask_p > 0 and ask_q > 0:
            asks.append((ask_p, ask_q))
    bids.sort(key=lambda x: x[0], reverse=True)
    asks.sort(key=lambda x: x[0])
    return {"ltp": ltp, "ltt": ltt, "bids": bids, "asks": asks}


def decode_feed_response(buf: bytes) -> dict:
    """Decode a FeedResponse message. Returns {instrument_key: feed_dict}."""
    feeds = {}
    for field, wire, val in _iter_fields(buf):
        if field != 2 or wire != 2:
            continue
        key = ""
        feed_bytes = b""
        for f2, w2, v2 in _iter_fields(val):
            if f2 == 1 and w2 == 2:
                key = v2.decode("utf-8", "ignore")
            elif f2 == 2 and w2 == 2:
                feed_bytes = v2
        if not key or not feed_bytes:
            continue
        info = _parse_feed(feed_bytes)
        if info.get("bids") or info.get("asks"):
            feeds[key] = info
    return feeds


# ── Feed client ───────────────────────────────────────────────────────────────
class MarketFeed:
    """Background WebSocket client that stores the latest 5-level depth."""

    def __init__(self, token: str = ""):
        self.token = token or UPSTOX_TOKEN
        self._lock = threading.Lock()
        self._depth = {}          # key -> depth dict
        self._recv_at = {}        # key -> time.monotonic() of last update
        self._subscribed = set()
        self._ws = None
        self._connected = threading.Event()
        self._stop = threading.Event()
        self._send_lock = threading.Lock()
        self._thread = None
        self.on_tick = None       # optional callback(key)

    # ── lifecycle ─────────────────────────────────────────────────────────────
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="upstox-ws", daemon=True
        )
        self._thread.start()
        logging.info("WebSocket feed starting")

    def stop(self) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        self._connected.clear()

    def is_connected(self) -> bool:
        return self._connected.is_set()

    # ── subscriptions ─────────────────────────────────────────────────────────
    def subscribe(self, keys) -> None:
        keys = [k for k in (keys or []) if k]
        new_keys = []
        with self._lock:
            for key in keys:
                if key not in self._subscribed:
                    self._subscribed.add(key)
                    new_keys.append(key)
        if new_keys:
            self._send("sub", new_keys, mode="full")

    def unsubscribe(self, keys) -> None:
        keys = [k for k in (keys or []) if k]
        drop = []
        with self._lock:
            for key in keys:
                if key in self._subscribed:
                    self._subscribed.discard(key)
                    drop.append(key)
        if drop:
            self._send("unsub", drop)

    # ── data access ───────────────────────────────────────────────────────────
    def get_depth(self, instrument_key: str, max_age: float = None):
        """Latest depth snapshot, or None when missing or older than max_age."""
        now = time.monotonic()
        with self._lock:
            key = self._resolve_key(instrument_key)
            if key is None:
                return None
            recv = self._recv_at.get(key)
            if recv is None:
                return None
            if max_age is not None and (now - recv) > max_age:
                return None
            data = self._depth[key]
            return {
                "instrument_key": instrument_key,
                "bids": list(data["bids"]),
                "asks": list(data["asks"]),
                "best_bid": data["best_bid"],
                "best_ask": data["best_ask"],
                "ltp": data["ltp"],
                "timestamp": data.get("timestamp"),
                "received_at": recv,
                "source": "websocket",
            }

    def last_tick_age(self, instrument_key: str = None):
        """Seconds since the last update for a key, or None if never updated."""
        now = time.monotonic()
        with self._lock:
            if instrument_key is not None:
                key = self._resolve_key(instrument_key)
                recv = self._recv_at.get(key) if key else None
                return None if recv is None else now - recv
            if not self._recv_at:
                return None
            return now - max(self._recv_at.values())

    def _resolve_key(self, instrument_key: str):
        if instrument_key in self._depth:
            return instrument_key
        alt = instrument_key.replace("|", ":")
        if alt in self._depth:
            return alt
        alt = instrument_key.replace(":", "|")
        if alt in self._depth:
            return alt
        return None

    # ── sender ────────────────────────────────────────────────────────────────
    def _send(self, method: str, keys, mode: str = None) -> bool:
        if not keys:
            return False
        ws = self._ws
        if ws is None or not self._connected.is_set():
            return False
        data = {"instrumentKeys": list(keys)}
        if mode:
            data["mode"] = mode
        payload = json.dumps({
            "guid": str(uuid.uuid4()),
            "method": method,
            "data": data,
        }).encode("utf-8")
        try:
            with self._send_lock:
                ws.send(payload, opcode=websocket.ABNF.OPCODE_BINARY)
            return True
        except Exception as e:
            logging.warning(f"WebSocket send failed: {e}")
            return False

    # ── callbacks ─────────────────────────────────────────────────────────────
    def _on_open(self, ws) -> None:
        self._connected.set()
        logging.info("WebSocket feed connected")
        with self._lock:
            keys = list(self._subscribed)
        if keys:
            self._send("sub", keys, mode="full")

    def _on_message(self, ws, message) -> None:
        if not isinstance(message, (bytes, bytearray)):
            logging.warning(f"WebSocket text message: {str(message)[:200]}")
            return
        try:
            feeds = decode_feed_response(bytes(message))
        except Exception as e:
            logging.warning(f"WebSocket decode error: {e}")
            return
        if not feeds:
            return
        now = time.monotonic()
        updated = []
        with self._lock:
            for key, data in feeds.items():
                bids = data["bids"]
                asks = data["asks"]
                if not bids or not asks:
                    continue
                self._depth[key] = {
                    "bids": bids,
                    "asks": asks,
                    "best_bid": bids[0][0],
                    "best_ask": asks[0][0],
                    "ltp": data.get("ltp", 0.0),
                    "timestamp": data.get("ltt"),
                }
                self._recv_at[key] = now
                updated.append(key)
        if self.on_tick and updated:
            for key in updated:
                try:
                    self.on_tick(key)
                except Exception as e:
                    logging.warning(f"WebSocket on_tick error: {e}")

    def _on_error(self, ws, error) -> None:
        logging.warning(f"WebSocket error: {error}")

    def _on_close(self, ws, code=None, reason=None) -> None:
        self._connected.clear()
        logging.warning(f"WebSocket closed (code={code}, reason={reason})")

    # ── runner ────────────────────────────────────────────────────────────────
    def _run(self) -> None:
        backoff = 2.0
        headers = {"Authorization": f"Bearer {self.token}"}
        sslopt = {"cert_reqs": ssl.CERT_NONE, "check_hostname": False}
        while not self._stop.is_set():
            ws = websocket.WebSocketApp(
                WS_URL,
                header=headers,
                on_open=self._on_open,
                on_message=self._on_message,
                on_error=self._on_error,
                on_close=self._on_close,
            )
            self._ws = ws
            try:
                ws.run_forever(
                    sslopt=sslopt,
                    ping_interval=20,
                    ping_timeout=10,
                )
            except Exception as e:
                logging.warning(f"WebSocket run error: {e}")
            self._connected.clear()
            if self._stop.is_set():
                break
            logging.warning(f"WebSocket reconnect in {backoff:.0f}s")
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 15.0)
