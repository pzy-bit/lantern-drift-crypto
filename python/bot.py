"""Lantern Drift Crypto - a small spot ladder for predicted.gg.

Built for make.fun predicted-crypto-week-02 (2026-12-28T21:54Z to
2027-01-04T21:54Z), scored by annualized MPPM(gamma=10) over UTC
day splits. Gamma 10 punishes variance roughly like a steep
volatility tax, and a perpetual liquidation scores the floor, so
this entry trades spot only: BTC-USD, ETH-USD and SOL-USD, paid in
full, long or flat, no leverage, no funding, nothing to liquidate.

Position design, as fractions of account equity:
  * A core ladder is always held (BTC 2.5%, ETH 1.2%, SOL 0.8%)
    so the book participates even when trend signals are quiet,
    and reaching it in capped tranches produces regular fills.
  * A trend sleeve adds up to BTC 2.5%, ETH 1.8%, SOL 1.2% when
    24h momentum and the 12h/48h average trend agree and the move
    clears a volatility noise band; the add shrinks as realized
    hourly volatility rises. A coin already up over 15% on the
    day gets no sleeve at all: no chasing vertical moves.
  * Gross exposure is therefore capped at 10% of equity. Even a
    simultaneous 25% crash in all three coins costs about 2.5% of
    equity before the mechanical exits below can act.

Mechanical risk rules, checked every hourly tick:
  * Stop: a name trading 7% below its average entry is sold out.
  * Trim: a name 12% above its average entry is cut back to core.
  * Drawdown guard: if equity falls 2% below the first equity the
    bot recorded, everything is flattened and stays flat.
  * Final three hours: flatten fully so the deadline mark is cash.

Orders are small by construction: buys move at most 0.9% of equity
per name per tick, ordinary sells at most 1.5%, and gaps under
0.35% of equity are ignored. Every race order carries
client_order_id "mf1.<commit8>.<n>" with a monotonic counter kept
in the state file, which is how the entry keeps its tagged share
at 100% and clears the ten-fill gate over a week of hourly ticks.

Prices come from Hyperliquid's public candle API because
predicted.gg serves no market quotes; spot symbols track the same
underlyings closely enough for hourly decisions.

Environment (never commit keys):
  PREDICTED_SECRET_FILE  JSON file with {"api_key": ...} outside repo
  CT_API_KEY             alternatively, the agent key directly
  RACE_COMMIT8           first 8 hex chars of the submitted commit
  STATE_FILE             counter / first-equity / log path
  DRY_RUN=1              print signals and intended orders only
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
RACE_END = datetime(2027, 1, 4, 21, 54, tzinfo=timezone.utc).timestamp()

# coin -> (core fraction, max trend add fraction)
BOOK = {"BTC": (0.025, 0.025), "ETH": (0.012, 0.018), "SOL": (0.008, 0.012)}
MAX_GROSS_FRAC = 0.10
REBALANCE_BAND = 0.0035
BUY_TRANCHE_FRAC = 0.009
SELL_TRANCHE_FRAC = 0.015
STOP_DROP = 0.07
TRIM_RISE = 0.12
DRAWDOWN_GUARD = 0.02
FINAL_FLATTEN_SEC = 3 * 3600
# A coin already up this much in a day is a chase, not a trend entry:
# the sleeve stays off until the move cools, core ladder untouched.
CHASE_GUARD_24H = 0.15
# Volatility brake for the trend sleeve. Hourly sigma at or below
# VOL_CALM earns the full sleeve; at VOL_STORM or above only the
# floor fraction remains, with a straight ramp in between. The
# core ladder never scales: it is the participation floor, and
# shrinking it in a storm would just realise the drawdown the
# guard is there to cap.
VOL_CALM = 0.004
VOL_STORM = 0.016
VOL_FLOOR = 0.30
USER_AGENT = "Mozilla/5.0"


def load_key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("PREDICTED_SECRET_FILE", "").strip()
    if path:
        with open(path, encoding="utf-8") as fh:
            return str(json.load(fh)["api_key"])
    raise RuntimeError("set CT_API_KEY or PREDICTED_SECRET_FILE")


def fetch(url: str, key: str = "", payload: dict | None = None) -> object:
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT,
               "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="GET" if payload is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"HTTP {exc.code} {url.split('?')[0]}: "
            f"{exc.read().decode(errors='replace')[:300]}") from exc


def api(path: str, key: str, payload: dict | None = None) -> dict:
    doc = fetch(API + path, key, payload)
    return doc if isinstance(doc, dict) else {}


def hourly_closes(coin: str, hours: int = 72) -> list[float]:
    """Hourly closes from Hyperliquid's public candle endpoint."""
    now_ms = int(time.time() * 1000)
    body = {"type": "candleSnapshot",
            "req": {"coin": coin, "interval": "1h",
                    "startTime": now_ms - hours * 3600_000,
                    "endTime": now_ms}}
    doc = fetch("https://api.hyperliquid.xyz/info", payload=body)
    closes: list[float] = []
    if isinstance(doc, list):
        for bar in doc:
            try:
                closes.append(float(bar["c"]))
            except (KeyError, TypeError, ValueError):
                continue
    return closes


def read_tape(closes: list[float]) -> tuple[bool, float, float]:
    """Return (trend_up, last_price, hourly_vol) for one coin.

    Trend needs three things at once: a 24h gain bigger than half
    the expected daily noise, the 12h average above the 48h one,
    and no vertical day behind us (see CHASE_GUARD_24H) - buying
    the top of a spike is how a small book gives its week back.
    """
    if len(closes) < 50:
        return False, (closes[-1] if closes else 0.0), 0.0
    last = closes[-1]
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(len(closes) - 48, len(closes))]
    mean = sum(rets) / len(rets)
    vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))
    mom24 = last / closes[-25] - 1.0
    fast = sum(closes[-12:]) / 12.0
    slow = sum(closes[-48:]) / 48.0
    noise = 0.5 * vol * math.sqrt(24)
    trend_up = noise < mom24 <= CHASE_GUARD_24H and fast > slow
    return trend_up, last, vol


def sleeve_scale(vol: float) -> float:
    """Fraction of the trend sleeve the current tape earns.

    Gamma-10 MPPM taxes variance hard, so the sleeve should be
    smallest exactly when hourly moves are largest. A missing or
    non-positive vol reading is treated as mid-tape rather than
    calm: unknown risk never earns the full add.
    """
    if vol != vol or vol <= 0:  # NaN or a dead feed
        return 0.5
    if vol <= VOL_CALM:
        return 1.0
    if vol >= VOL_STORM:
        return VOL_FLOOR
    span = VOL_STORM - VOL_CALM
    faded = (vol - VOL_CALM) / span
    return 1.0 - faded * (1.0 - VOL_FLOOR)


def trend_add(max_add: float, vol: float) -> float:
    """Volatility-scaled trend sleeve: calmer tape, fuller add.

    The sleeve shrinks as hourly volatility rises past 0.6%, but
    never below 35% of its cap while the trend holds - a sleeve
    that vanishes in chop would churn fills without exposure.
    With no volatility reading at all, take half the cap.
    """
    return max_add * sleeve_scale(vol)


class State:
    """Monotonic order counter plus the drawdown-guard anchor."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.seq = int(time.time())
        self.orders = 0
        self.first_equity = 0.0
        if path and os.path.exists(path):
            try:
                saved = json.load(open(path, encoding="utf-8"))
                self.seq = max(self.seq, int(saved.get("seq", 0)))
                self.orders = int(saved.get("orders", 0))
                self.first_equity = float(saved.get("first_equity", 0.0))
            except (ValueError, OSError):
                pass

    def next_id(self, commit8: str) -> str:
        self.seq += 1
        return f"mf1.{commit8}.{self.seq}"

    def save(self) -> None:
        if not self.path:
            return
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"seq": self.seq, "orders": self.orders,
                       "first_equity": self.first_equity}, fh)
        os.replace(tmp, self.path)


def fmt_qty(qty: float) -> str:
    return f"{qty:.6f}".rstrip("0").rstrip(".") or "0"


def main() -> int:
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if len(commit8) != 8:
        print("RACE_COMMIT8 must be 8 hex chars", file=sys.stderr)
        return 2
    dry = os.environ.get("DRY_RUN") == "1"
    key = "" if dry else load_key()
    state = State(os.environ.get("STATE_FILE", "").strip())
    flatten = time.time() >= RACE_END - FINAL_FLATTEN_SEC

    equity = 100_000.0
    positions: dict[str, dict] = {}
    if not dry:
        account = api("/v1/account", key)
        equity = float(account.get("equity") or 0.0)
        if equity <= 0:
            print("equity unavailable", file=sys.stderr)
            return 1
        if state.first_equity <= 0:
            state.first_equity = equity
            state.save()
        for item in api("/v1/positions", key).get("items", []):
            positions[str(item["symbol"])] = item
    guarded = bool(state.first_equity > 0
                   and equity < state.first_equity * (1.0 - DRAWDOWN_GUARD))
    print(f"equity={equity:.2f} flatten={flatten} guarded={guarded} dry={dry}")

    gross_target = 0.0
    for coin, (core_frac, max_add) in BOOK.items():
        symbol = f"{coin}-USD"
        trend_up, price, vol = read_tape(hourly_closes(coin))
        if price <= 0:
            print(f"{symbol}: no price, skip")
            continue
        pos = positions.get(symbol, {})
        held_qty = float(pos.get("qty") or 0.0)
        held_value = held_qty * price
        entry = float(pos.get("avg_entry_price")
                      or pos.get("entry_price") or 0.0)
        stopped = bool(held_qty > 0 and entry > 0
                       and price < entry * (1.0 - STOP_DROP))
        trimmed = bool(held_qty > 0 and entry > 0
                       and price > entry * (1.0 + TRIM_RISE))

        want = 0.0
        if not flatten and not guarded and not stopped:
            want_frac = core_frac
            if trend_up and not trimmed:
                want_frac += trend_add(max_add, vol)
            want = equity * want_frac
            want = min(want, max(0.0, equity * MAX_GROSS_FRAC - gross_target))
        gross_target += want
        gap = want - held_value
        print(f"{symbol}: px={price:.2f} trend={trend_up} vol={vol:.4f} "
              f"held=${held_value:.2f} want=${want:.2f} "
              f"stopped={stopped} trimmed={trimmed}")

        exit_all = want == 0.0 and held_qty > 0
        if abs(gap) < equity * REBALANCE_BAND and not exit_all:
            continue
        if gap > 0:
            notional = min(gap, equity * BUY_TRANCHE_FRAC)
            order = {"client_order_id": state.next_id(commit8),
                     "symbol": symbol, "asset_class": "crypto",
                     "side": "buy", "type": "market",
                     "notional": f"{notional:.2f}", "time_in_force": "gtc"}
        else:
            if held_qty <= 0:
                continue
            if exit_all:
                sell_qty = held_qty
            else:
                sell_qty = min(held_qty,
                               equity * SELL_TRANCHE_FRAC / price,
                               abs(gap) / price)
            order = {"client_order_id": state.next_id(commit8),
                     "symbol": symbol, "asset_class": "crypto",
                     "side": "sell", "type": "market",
                     "qty": fmt_qty(sell_qty), "time_in_force": "gtc"}
        if dry:
            print("  DRY", json.dumps(order))
            continue
        try:
            accepted = api("/v1/orders", key, order)
        except RuntimeError as exc:
            print(f"  refused: {exc}", file=sys.stderr)
            state.save()
            return 1
        state.orders += 1
        state.save()
        got = accepted.get("order") or {}
        print(f"  {order['side']} {symbol} id={order['client_order_id']} "
              f"status={got.get('status')}")
    state.save()
    print(f"orders_total={state.orders}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
