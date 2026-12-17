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
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping

OrderRunner = Callable[[list[str]], tuple[int, str, str]]

_PAIR = re.compile(r"^[A-Z0-9]{2,12}/[A-Z0-9]{2,12}$")
_NUM = re.compile(r"^(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,10})?$")
_TXID = re.compile(r"^[A-Z0-9]{6}-[A-Z0-9]{5}-[A-Z0-9]{6}$")
_WORKSPACE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
_SIDES = {"buy", "sell"}
_TYPES = {"limit", "market"}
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
    if not _PAIR.fullmatch(pair):
        raise OrderError("Pair must look like DOGE/USD")
    if side not in _SIDES:
        raise OrderError("Side must be buy or sell")
    if ordertype not in _TYPES:
        raise OrderError("Type must be limit or market")
    if not _positive(volume):
        raise OrderError("Volume must be a positive number")
    if ordertype == "limit":
        if not _positive(price):
            raise OrderError("Price must be a positive number")
    else:
        price = ""
    return {
        "pair": pair,
        "side": side,
        "ordertype": ordertype,
        "volume": volume,
        "price": price,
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
    if spec["ordertype"] == "limit":
        cmd.extend(["--price", spec["price"]])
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
    return {
        **account_label(),
        "summary": summary,
        "notional": _notional(spec),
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
    return {**account_label(), "orders": _open_rows(body)}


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
        status = row.get("status") if isinstance(row.get("status"), str) else "open"
        rows.append(
            {
                "txid": ident,
                "text": text,
                "pair": pair,
                "volume": _as_text(row.get("vol", row.get("volume", ""))),
                "filled": _as_text(row.get("vol_exec", row.get("volume_executed", "0"))),
                "status": status,
                "cancelable": bool(_TXID.fullmatch(ident)),
            }
        )
    return rows


def _notional(spec: Mapping[str, str]) -> str:
    if spec["ordertype"] != "limit":
        return ""
    quote_ccy = spec["pair"].split("/", 1)[1]
    amount = Decimal(spec["volume"]) * Decimal(spec["price"])
    return f"{_trim(amount)} {quote_ccy}"


def _resting_note(spec: Mapping[str, str], quoted: Mapping[str, Any]) -> str:
    if spec["ordertype"] == "market":
        touch = "ask" if spec["side"] == "buy" else "bid"
        return f"A market {spec['side']} can fill immediately at the current {touch}."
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
