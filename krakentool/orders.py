# krakentool — Kraken Spot WebSocket API v2 market-data consumer.
# Copyright (C) 2026 aifintech-do
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Spot order checks for the trade page.

The browser writes one JSON request and runs this module. Fields are
checked again here, then passed as an argument list to the ``kraken``
CLI. A place or cancel runs only when ``confirm`` is JSON true. The
API secret is never read into the result.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import reduce
from typing import Any, Callable, Mapping

from krakentool.assets import asset_class
from krakentool.history import to_v2_symbol

OrderRunner = Callable[[list[str]], tuple[int, str, str]]

_PAIR = re.compile(r"^[A-Z0-9]{2,12}/[A-Z0-9]{2,12}$")
_NUM = re.compile(r"^(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,10})?$")
_TXID = re.compile(r"^[A-Z0-9]{6}-[A-Z0-9]{5}-[A-Z0-9]{6}$")
_WORKSPACE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
_SIDES = {"buy", "sell"}
_TYPES = {
    "limit",
    "market",
    "iceberg",
    "stop-loss",
    "take-profit",
    "stop-loss-limit",
    "take-profit-limit",
    "trailing-stop",
    "trailing-stop-limit",
}
_PRICE2_TYPES = {"stop-loss-limit", "take-profit-limit", "trailing-stop-limit"}
_TRIGGER_TYPES = {
    "stop-loss",
    "take-profit",
    "stop-loss-limit",
    "take-profit-limit",
    "trailing-stop",
    "trailing-stop-limit",
}
_TRAIL = re.compile(r"^\+(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,10})?%?$")
_OFFSET = re.compile(r"^[+-](?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,10})?%?$")
_TRIGGERS = {"last", "index"}
_HIDDEN = {"token", "secret", "api_key", "api-key", "apikey", "password"}


class OrderError(ValueError):
    """The request was refused, or Kraken rejected it."""


def account_label() -> dict[str, str]:
    name = os.environ.get("KRAKEN_WORKSPACE", "").strip()
    if name in ("", "default"):
        return {"account": "live", "accountLabel": "Live Kraken account"}
    if _WORKSPACE.fullmatch(name):
        return {"account": "workspace", "accountLabel": f"Workspace {name}"}
    return {"account": "workspace", "accountLabel": "Kraken workspace"}


def kraken_executable() -> str:
    override = os.environ.get("KRAKENTOOL_KRAKEN", "").strip()
    if override:
        if os.path.isfile(override) and os.access(override, os.X_OK):
            return override
        raise OrderError("KRAKENTOOL_KRAKEN is not an executable")
    found = shutil.which("kraken")
    if found:
        return found
    fallback = "/home/vijay/.cargo/bin/kraken"
    if os.path.isfile(fallback) and os.access(fallback, os.X_OK):
        return fallback
    raise OrderError("kraken CLI was not found on PATH")


def normalize_order(raw: Mapping[str, Any]) -> dict[str, str]:
    pair = _text(raw.get("pair")).upper()
    side = _text(raw.get("side")).lower()
    ordertype = _text(raw.get("ordertype") or "limit").lower()
    volume = _text(raw.get("volume"))
    price = _text(raw.get("price"))
    price2 = _text(raw.get("price2"))
    displayvol = _text(raw.get("displayvol"))
    trigger = _text(raw.get("trigger") or "last").lower()
    if not _PAIR.fullmatch(pair):
        raise OrderError("Pair must look like DOGE/USD")
    if side not in _SIDES:
        raise OrderError("Side must be buy or sell")
    if ordertype not in _TYPES:
        raise OrderError("Type is not a supported spot order type")
    if not _positive(volume):
        raise OrderError("Volume must be a positive number")
    if ordertype == "market":
        price = ""
        price2 = ""
        displayvol = ""
        trigger = ""
    elif ordertype in {"trailing-stop", "trailing-stop-limit"}:
        if not _positive_trail(price):
            raise OrderError("Trailing stop must be a positive offset such as +500 or +2%")
        displayvol = ""
    else:
        if not _positive(price):
            raise OrderError("Price must be a positive number")
        if ordertype != "iceberg":
            displayvol = ""
    if ordertype in _PRICE2_TYPES:
        if ordertype == "trailing-stop-limit":
            if not _OFFSET.fullmatch(price2):
                raise OrderError("Limit offset must look like +0, -100, or -1%")
        elif not _positive(price2):
            raise OrderError("Limit price must be a positive number")
    else:
        price2 = ""
    if ordertype == "iceberg":
        if not _positive(displayvol):
            raise OrderError("Display volume must be a positive number")
        shown = Decimal(displayvol)
        total = Decimal(volume)
        if shown >= total:
            raise OrderError("Display volume must be smaller than the order volume")
        if shown * 15 < total:
            raise OrderError("Display volume must be at least 1/15 of the order volume")
    if ordertype in _TRIGGER_TYPES:
        if trigger not in _TRIGGERS:
            raise OrderError("Trigger must be last or index")
    else:
        trigger = ""
    return {
        "pair": pair,
        "side": side,
        "ordertype": ordertype,
        "volume": volume,
        "price": price,
        "price2": price2,
        "displayvol": displayvol,
        "trigger": trigger,
    }


def order_argv(binary: str, spec: Mapping[str, str], *, validate: bool) -> list[str]:
    cmd = [
        binary,
        "-o",
        "json",
        "--log-format",
        "compact",
        "order",
        spec["side"],
        spec["pair"],
        spec["volume"],
        "--type",
        spec["ordertype"],
    ]
    if spec["ordertype"] != "market":
        cmd.append("--price=" + spec["price"])
    if spec.get("price2"):
        cmd.append("--price2=" + spec["price2"])
    if spec.get("displayvol"):
        cmd.append("--displayvol=" + spec["displayvol"])
    if spec.get("trigger"):
        cmd.extend(["--trigger", spec["trigger"]])
    cmd.append("--validate" if validate else "--yes")
    return cmd


def quote(pair: str, *, runner: OrderRunner, binary: str) -> dict[str, Any]:
    symbol = _text(pair).upper()
    if not _PAIR.fullmatch(symbol):
        raise OrderError("Pair must look like DOGE/USD")
    body = _invoke(runner, [binary, "-o", "json", "--log-format", "compact", "ticker", symbol])
    book = _ticker_book(body, symbol)
    return {
        **account_label(),
        "pair": symbol,
        "last": book.get("last_price"),
        "bid": book.get("bid_price"),
        "ask": book.get("ask_price"),
    }


def week_range(pair: str, *, runner: OrderRunner, binary: str) -> dict[str, Any]:
    symbol = _text(pair).upper()
    if not _PAIR.fullmatch(symbol):
        raise OrderError("Pair must look like DOGE/USD")
    body = _invoke(runner, [binary, "-o", "json", "--log-format", "compact", "ohlc", symbol, "--interval", "1440"])
    candles = body.get("candles")
    if not isinstance(candles, list) or not candles:
        raise OrderError("Kraken returned no daily candles")
    timed = reduce(_keep_candle, candles, [])
    if not timed:
        raise OrderError("Kraken returned no daily candles")
    end = reduce(lambda latest, item: item[0] if item[0] > latest else latest, timed, timed[0][0])
    start = end - 52 * 7 * 86400
    low, high, days = reduce(lambda state, item: _fold_week(state, item, start), timed, (None, None, 0))
    if low is None or high is None:
        raise OrderError("Kraken returned no daily candles")
    kind = asset_class(symbol)
    bars = [
        {
            "time": stamp,
            "sym": symbol,
            "asset": kind,
            "open": row.get("open"),
            "high": row.get("high"),
            "low": row.get("low"),
            "close": row.get("close"),
            "vwap": row.get("vwap"),
            "volume": row.get("volume"),
            "n": row.get("count"),
        }
        for stamp, row in timed
    ]
    return {
        **account_label(),
        "pair": symbol,
        "low": _trim(low),
        "high": _trim(high),
        "days": days,
        "candles": bars,
    }


def check(raw: Mapping[str, Any], *, runner: OrderRunner, binary: str) -> dict[str, Any]:
    spec = normalize_order(raw)
    preview = _invoke(runner, order_argv(binary, spec, validate=True))
    try:
        quoted = quote(spec["pair"], runner=runner, binary=binary)
    except OrderError:
        quoted = {**account_label(), "pair": spec["pair"]}
    venue = preview.get("venue") if isinstance(preview.get("venue"), dict) else {}
    descr = venue.get("descr") if isinstance(venue.get("descr"), dict) else {}
    summary = descr.get("order") if isinstance(descr.get("order"), str) else ""
    cost, fee = _transaction_cost(spec, quoted, runner=runner, binary=binary)
    return {
        **account_label(),
        "summary": summary,
        "notional": _notional(spec),
        "cost": cost,
        "fee": fee,
        "note": _resting_note(spec, quoted),
        "preview": _scrub(preview),
        "quote": {
            "last": quoted.get("last"),
            "bid": quoted.get("bid"),
            "ask": quoted.get("ask"),
        },
    }


def place(raw: Mapping[str, Any], *, runner: OrderRunner, binary: str) -> dict[str, Any]:
    if raw.get("confirm") is not True:
        raise OrderError("Confirm the order before it is sent")
    spec = normalize_order(raw)
    body = _invoke(runner, order_argv(binary, spec, validate=False))
    return {**account_label(), **_scrub(body)}


def open_orders(*, runner: OrderRunner, binary: str) -> dict[str, Any]:
    body = _invoke(runner, [binary, "-o", "json", "--log-format", "compact", "open-orders"])
    rows = _open_rows(body)
    markets: dict[str, str] = {}
    fees: dict[str, tuple[str, str]] = {}
    for row in rows:
        symbol = _quote_pair(row.get("pair", ""))
        if symbol and symbol not in markets:
            markets[symbol] = _last_price(symbol, runner=runner, binary=binary)
        if symbol and symbol not in fees:
            fees[symbol] = _maker_fee(symbol, runner=runner, binary=binary)
        row["market"] = markets.get(symbol, "")
        row["distance"] = _distance_pct(row.get("price", ""), row["market"])
        rate, minimum = fees.get(symbol, ("", ""))
        currency = symbol.split("/", 1)[1] if "/" in symbol else ""
        row["cost"], row["fee"] = _cost_and_fee(row.get("price", ""), row.get("volume", ""), rate, minimum, currency)
    return {**account_label(), "orders": rows}


def cancel(raw: Mapping[str, Any], *, runner: OrderRunner, binary: str) -> dict[str, Any]:
    if raw.get("confirm") is not True:
        raise OrderError("Confirm the cancel before it is sent")
    txid = _text(raw.get("txid")).upper()
    if not _TXID.fullmatch(txid):
        raise OrderError("Order id is not a Kraken transaction id")
    argv = [binary, "-o", "json", "--log-format", "compact", "order", "cancel", txid, "--yes"]
    body = _invoke(runner, argv)
    return {**account_label(), "txid": txid, **_scrub(body)}


def dispatch(
    raw: Mapping[str, Any],
    *,
    runner: OrderRunner | None = None,
    binary: str | None = None,
) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise OrderError("Expected an order request")
    action = _text(raw.get("action")).lower()
    run = runner or default_runner
    exe = binary or kraken_executable()
    if action == "quote":
        return quote(_text(raw.get("pair")), runner=run, binary=exe)
    if action == "range":
        return week_range(_text(raw.get("pair")), runner=run, binary=exe)
    if action == "check":
        return check(raw, runner=run, binary=exe)
    if action == "place":
        return place(raw, runner=run, binary=exe)
    if action == "open":
        return open_orders(runner=run, binary=exe)
    if action == "cancel":
        return cancel(raw, runner=run, binary=exe)
    raise OrderError("Unknown order action")


def default_runner(argv: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            env=os.environ.copy(),
        )
    except subprocess.TimeoutExpired as exc:
        raise OrderError("Kraken did not answer in time") from exc
    except OSError as exc:
        raise OrderError("Could not run the kraken CLI") from exc
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        _emit(False, error="expected one request file")
        return 0
    try:
        raw = json.loads(open(args[0], encoding="utf-8").read())
    except (OSError, json.JSONDecodeError):
        _emit(False, error="the order request could not be read")
        return 0
    if not isinstance(raw, dict):
        _emit(False, error="expected an order request")
        return 0
    try:
        result = dispatch(raw)
    except OrderError as exc:
        _emit(False, error=str(exc))
        return 0
    except Exception:
        _emit(False, error="the order command failed")
        return 0
    _emit(True, result=_scrub(result))
    return 0


def _emit(ok: bool, **payload: Any) -> None:
    body: dict[str, Any] = {"ok": ok}
    body.update(payload)
    print(json.dumps(_scrub(body), separators=(",", ":")))


def _invoke(runner: OrderRunner, argv: list[str]) -> dict[str, Any]:
    code, out, _err = runner(argv)
    text = (out or "").strip()
    try:
        body = json.loads(text) if text else {}
    except json.JSONDecodeError:
        body = {}
    if not isinstance(body, dict):
        raise OrderError("Kraken returned an unexpected result")
    if code != 0 or _failed(body):
        raise OrderError(_error_message(body) or "Kraken rejected the request")
    return body


def _failed(body: Mapping[str, Any]) -> bool:
    err = body.get("error")
    if err in (None, "", [], {}):
        return False
    return True


def _error_message(body: Mapping[str, Any]) -> str:
    message = body.get("message")
    if isinstance(message, str) and message.strip():
        return _safe(message)
    err = body.get("error")
    if isinstance(err, str):
        return _safe(err)
    if isinstance(err, list):
        parts = [item for item in err if isinstance(item, str) and item.strip()]
        return _safe("; ".join(parts))
    if isinstance(err, dict):
        for key in ("message", "error", "reason"):
            value = err.get(key)
            if isinstance(value, str) and value.strip():
                return _safe(value)
    for key in ("message", "reason"):
        value = body.get(key)
        if isinstance(value, str) and value.strip():
            return _safe(value)
    return ""


def _safe(text: str) -> str:
    clean = " ".join(text.split())
    lower = clean.lower()
    if any(word in lower for word in ("secret", "api_key", "api-key", "token")):
        return "Kraken rejected the request"
    return clean[:240]


def _ticker_book(body: Mapping[str, Any], pair: str) -> Mapping[str, Any]:
    book = body.get(pair)
    if isinstance(book, dict):
        return book
    for value in body.values():
        if isinstance(value, dict) and "last_price" in value:
            return value
    return {}


def _open_rows(body: Mapping[str, Any]) -> list[dict[str, Any]]:
    opened = body.get("open")
    if not isinstance(opened, dict):
        return []
    rows: list[dict[str, Any]] = []
    for txid, row in opened.items():
        if not isinstance(row, dict):
            continue
        ident = _text(txid).upper()
        descr = row.get("descr") if isinstance(row.get("descr"), dict) else {}
        text = descr.get("order") if isinstance(descr.get("order"), str) else ""
        pair = descr.get("pair") if isinstance(descr.get("pair"), str) else ""
        side = descr.get("side") if isinstance(descr.get("side"), str) else ""
        ordertype = descr.get("ordertype") if isinstance(descr.get("ordertype"), str) else ""
        status = row.get("status") if isinstance(row.get("status"), str) else "open"
        rows.append(
            {
                "txid": ident,
                "text": text,
                "pair": pair,
                "side": side,
                "ordertype": ordertype,
                "price": _as_text(descr.get("price", "")),
                "volume": _as_text(row.get("vol", row.get("volume", ""))),
                "filled": _as_text(row.get("vol_exec", row.get("volume_executed", "0"))),
                "status": status,
                "time": _order_time(row.get("opentm", row.get("time"))),
                "cancelable": bool(_TXID.fullmatch(ident)),
            }
        )
    return rows


def _quote_pair(pair: str) -> str:
    text = _text(pair).upper()
    if not text:
        return ""
    try:
        symbol = text if "/" in text else to_v2_symbol(text)
    except ValueError:
        return ""
    if "/" not in symbol:
        return ""
    base, quote_ccy = symbol.split("/", 1)
    if base == "XDG":
        base = "DOGE"
    return f"{base}/{quote_ccy}"


def _last_price(symbol: str, *, runner: OrderRunner, binary: str) -> str:
    try:
        quoted = quote(symbol, runner=runner, binary=binary)
    except OrderError:
        return ""
    return _as_text(quoted.get("last"))


def _distance_pct(limit: str, market: str) -> str:
    price = _decimal(limit)
    last = _decimal(market)
    if price is None or last is None:
        return ""
    pct = (price - last) / last * Decimal(100)
    text = format(pct, ".2f")
    if pct > 0:
        return "+" + text
    return text


def _maker_fee(symbol: str, *, runner: OrderRunner, binary: str) -> tuple[str, str]:
    try:
        body = _invoke(runner, [binary, "-o", "json", "--log-format", "compact", "volume", "--pair", symbol])
    except OrderError:
        return "", ""
    return _fee_entry(body.get("fees_maker"))


def _taker_fee(symbol: str, *, runner: OrderRunner, binary: str) -> tuple[str, str]:
    try:
        body = _invoke(runner, [binary, "-o", "json", "--log-format", "compact", "volume", "--pair", symbol])
    except OrderError:
        return "", ""
    return _fee_entry(body.get("fees"))


def _fee_entry(block: Any) -> tuple[str, str]:
    if not isinstance(block, dict) or not block:
        return "", ""
    row = next(iter(block.values()))
    if not isinstance(row, dict):
        return "", ""
    return _as_text(row.get("fee")), _as_text(row.get("minfee"))


def _transaction_cost(
    spec: Mapping[str, str],
    quoted: Mapping[str, Any],
    *,
    runner: OrderRunner,
    binary: str,
) -> tuple[str, str]:
    currency = spec["pair"].split("/", 1)[1]
    kind = spec["ordertype"]
    if kind in {"market", "stop-loss", "take-profit", "trailing-stop"}:
        price = _as_text(quoted.get("ask") if spec["side"] == "buy" else quoted.get("bid"))
        rate, minimum = _taker_fee(spec["pair"], runner=runner, binary=binary)
    elif kind in {"stop-loss-limit", "take-profit-limit"}:
        price = spec["price2"]
        rate, minimum = _maker_fee(spec["pair"], runner=runner, binary=binary)
    elif kind == "trailing-stop-limit":
        price = _as_text(quoted.get("last"))
        rate, minimum = _maker_fee(spec["pair"], runner=runner, binary=binary)
    else:
        price = spec["price"]
        crosses = _crosses(spec, quoted)
        if crosses:
            rate, minimum = _taker_fee(spec["pair"], runner=runner, binary=binary)
        else:
            rate, minimum = _maker_fee(spec["pair"], runner=runner, binary=binary)
    return _cost_and_fee(price, spec["volume"], rate, minimum, currency)


def _crosses(spec: Mapping[str, str], quoted: Mapping[str, Any]) -> bool:
    price = _decimal(spec["price"])
    if price is None:
        return False
    if spec["side"] == "buy":
        ask = _decimal(quoted.get("ask"))
        return ask is not None and price >= ask
    bid = _decimal(quoted.get("bid"))
    return bid is not None and price <= bid


def _cost_and_fee(price: str, volume: str, rate: str, minimum: str, currency: str) -> tuple[str, str]:
    px = _decimal(price)
    qty = _decimal(volume)
    if px is None or qty is None or not currency:
        return "", ""
    notional = px * qty
    cost = f"{_trim(notional)} {currency}"
    fee_rate = _decimal(rate)
    if fee_rate is None:
        return cost, ""
    fee = notional * fee_rate / Decimal(100)
    floor = _fee_floor(minimum)
    if floor is not None and fee < floor:
        fee = floor
    return cost, f"{_trim(fee)} {currency}"


def _fee_floor(minimum: str) -> Decimal | None:
    if not minimum:
        return None
    try:
        number = Decimal(minimum)
    except InvalidOperation:
        return None
    if not number.is_finite() or number < 0:
        return None
    return number


def _notional(spec: Mapping[str, str]) -> str:
    kind = spec["ordertype"]
    if kind in {"limit", "iceberg"}:
        price = spec["price"]
    elif kind in {"stop-loss-limit", "take-profit-limit"}:
        price = spec["price2"]
    else:
        return ""
    quote_ccy = spec["pair"].split("/", 1)[1]
    amount = Decimal(spec["volume"]) * Decimal(price)
    return f"{_trim(amount)} {quote_ccy}"


def _resting_note(spec: Mapping[str, str], quoted: Mapping[str, Any]) -> str:
    if spec["ordertype"] == "market":
        touch = "ask" if spec["side"] == "buy" else "bid"
        return f"A market {spec['side']} can fill immediately at the current {touch}."
    if spec["ordertype"] not in {"limit", "iceberg"}:
        return f"A {spec['ordertype']} order waits until its trigger, then trades."
    price = Decimal(spec["price"])
    bid = _decimal(quoted.get("bid"))
    ask = _decimal(quoted.get("ask"))
    if spec["side"] == "buy" and ask is not None:
        if price < ask:
            return "This bid is below the ask, so it rests until the market trades down to the limit."
        return "This bid is at or above the ask, so it can fill immediately."
    if spec["side"] == "sell" and bid is not None:
        if price > bid:
            return "This offer is above the bid, so it rests until the market trades up to the limit."
        return "This offer is at or below the bid, so it can fill immediately."
    return ""


def _positive_trail(value: str) -> bool:
    if not _TRAIL.fullmatch(value):
        return False
    number = value[1:-1] if value.endswith("%") else value[1:]
    try:
        return Decimal(number) > 0
    except InvalidOperation:
        return False


def _positive(value: str) -> bool:
    if not _NUM.fullmatch(value):
        return False
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    return number > 0


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None or isinstance(value, str) and not value.strip():
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    if not number.is_finite() or number <= 0:
        return None
    return number


def _order_time(value: Any) -> str:
    if value in (None, "", 0, "0"):
        return ""
    try:
        stamp = float(value)
    except (TypeError, ValueError):
        text = _text(value)
        return text
    if stamp <= 0:
        return ""
    when = datetime.fromtimestamp(stamp, timezone.utc)
    return when.strftime("%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond:06d}Z"


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, (int, float)):
        try:
            return _trim(Decimal(str(value)))
        except InvalidOperation:
            return ""
    return ""


def _trim(amount: Decimal) -> str:
    text = format(amount, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _keep_candle(timed: list[tuple[int, Mapping[str, Any]]], row: Any) -> list[tuple[int, Mapping[str, Any]]]:
    if not isinstance(row, dict):
        return timed
    stamp = _candle_time(row)
    if stamp is None:
        return timed
    timed.append((stamp, row))
    return timed


def _fold_week(
    state: tuple[Decimal | None, Decimal | None, int],
    item: tuple[int, Mapping[str, Any]],
    start: int,
) -> tuple[Decimal | None, Decimal | None, int]:
    stamp, row = item
    if stamp < start:
        return state
    low, high, days = state
    row_low = _decimal(row.get("low"))
    row_high = _decimal(row.get("high"))
    if row_low is not None:
        low = row_low if low is None or row_low < low else low
    if row_high is not None:
        high = row_high if high is None or row_high > high else high
    return low, high, days + 1


def _candle_time(row: Mapping[str, Any]) -> int | None:
    value = row.get("time")
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    return ""


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items() if str(key).lower() not in _HIDDEN}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


if __name__ == "__main__":
    raise SystemExit(main())
