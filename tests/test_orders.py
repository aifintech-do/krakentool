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

import json
import os
import unittest
from typing import Any

from krakentool.orders import OrderError, dispatch, normalize_order, order_argv

LIMIT = {
    "pair": "doge/usd",
    "side": "buy",
    "ordertype": "limit",
    "volume": "50",
    "price": "0.02",
}


def scripted(replies: dict[str, tuple[int, str]]) -> tuple[list[list[str]], Any]:
    calls: list[list[str]] = []

    def run(argv: list[str]) -> tuple[int, str, str]:
        calls.append(argv)
        key = argv[5] if len(argv) > 5 else ""
        if "--validate" in argv:
            key = "validate"
        elif "ticker" in argv:
            key = "ticker"
        elif "ohlc" in argv:
            key = "ohlc"
        elif "volume" in argv:
            key = "volume"
        elif "open-orders" in argv:
            key = "open"
        elif "cancel" in argv:
            key = "cancel"
        elif "--yes" in argv:
            key = "place"
        code, out = replies.get(key, (0, "{}"))
        return code, out, ""

    return calls, run


class NormalizeTests(unittest.TestCase):
    def test_limit_buy_is_normalized(self) -> None:
        spec = normalize_order(LIMIT)
        self.assertEqual(spec["pair"], "DOGE/USD")
        self.assertEqual(spec["side"], "buy")
        self.assertEqual(spec["price"], "0.02")

    def test_shell_metacharacters_are_rejected(self) -> None:
        dirty = dict(LIMIT)
        dirty["pair"] = "DOGE/USD;rm -rf /"
        with self.assertRaises(OrderError):
            normalize_order(dirty)

    def test_market_drops_the_price(self) -> None:
        raw = dict(LIMIT)
        raw["ordertype"] = "market"
        raw["price"] = "0.02"
        self.assertEqual(normalize_order(raw)["price"], "")

    def test_zero_volume_is_rejected(self) -> None:
        raw = dict(LIMIT)
        raw["volume"] = "0"
        with self.assertRaises(OrderError):
            normalize_order(raw)


class ArgvTests(unittest.TestCase):
    def test_check_validates_and_place_confirms(self) -> None:
        spec = normalize_order(LIMIT)
        check = order_argv("kraken", spec, validate=True)
        place = order_argv("kraken", spec, validate=False)
        self.assertIn("--validate", check)
        self.assertNotIn("--yes", check)
        self.assertIn("--yes", place)
        self.assertNotIn("--validate", place)
        self.assertNotIn("--verbose", place)
        self.assertEqual(place[5:11], ["order", "buy", "DOGE/USD", "50", "--type", "limit"])
        self.assertEqual(place[-2:], ["--price=0.02", "--yes"])

    def test_market_argv_has_no_price(self) -> None:
        raw = dict(LIMIT)
        raw["ordertype"] = "market"
        argv = order_argv("kraken", normalize_order(raw), validate=False)
        self.assertNotIn("--price", argv)
        self.assertIn("--type", argv)
        self.assertEqual(argv[argv.index("--type") + 1], "market")

    def test_stop_loss_limit_sends_both_prices(self) -> None:
        raw = dict(LIMIT)
        raw["ordertype"] = "stop-loss-limit"
        raw["price"] = "0.03"
        raw["price2"] = "0.029"
        raw["trigger"] = "index"
        argv = order_argv("kraken", normalize_order(raw), validate=True)
        self.assertEqual(argv[argv.index("--type") + 1], "stop-loss-limit")
        self.assertIn("--price=0.03", argv)
        self.assertIn("--price2=0.029", argv)
        self.assertEqual(argv[argv.index("--trigger") + 1], "index")
        self.assertIn("--validate", argv)

    def test_trailing_stop_requires_a_relative_offset(self) -> None:
        raw = dict(LIMIT)
        raw["ordertype"] = "trailing-stop"
        raw["price"] = "500"
        with self.assertRaises(OrderError):
            normalize_order(raw)
        raw["price"] = "+2%"
        raw["price2"] = "-1%"
        spec = normalize_order(raw)
        self.assertEqual(spec["price"], "+2%")
        self.assertEqual(spec["price2"], "")
        argv = order_argv("kraken", spec, validate=True)
        self.assertIn("--price=+2%", argv)
        self.assertFalse(any(item.startswith("--price2") for item in argv))

    def test_trailing_limit_offset_stays_one_argument(self) -> None:
        raw = dict(LIMIT)
        raw["ordertype"] = "trailing-stop-limit"
        raw["price"] = "+2%"
        raw["price2"] = "-1%"
        argv = order_argv("kraken", normalize_order(raw), validate=True)
        self.assertIn("--price=+2%", argv)
        self.assertIn("--price2=-1%", argv)
        self.assertNotIn("-1%", argv)

    def test_iceberg_requires_a_display_volume(self) -> None:
        raw = dict(LIMIT)
        raw["ordertype"] = "iceberg"
        with self.assertRaises(OrderError):
            normalize_order(raw)
        raw["displayvol"] = "10"
        argv = order_argv("kraken", normalize_order(raw), validate=True)
        self.assertIn("--displayvol=10", argv)
        raw["displayvol"] = "1"
        with self.assertRaises(OrderError):
            normalize_order(raw)


class DispatchTests(unittest.TestCase):
    def test_place_without_confirm_does_not_call_kraken(self) -> None:
        calls, run = scripted({})
        raw = dict(LIMIT)
        raw["action"] = "place"
        raw["confirm"] = False
        with self.assertRaises(OrderError):
            dispatch(raw, runner=run, binary="kraken")
        self.assertEqual(calls, [])

    def test_check_quotes_and_validates(self) -> None:
        calls, run = scripted(
            {
                "validate": (
                    0,
                    json.dumps(
                        {
                            "mode": "live",
                            "status": "validated",
                            "venue": {"descr": {"order": "buy 50.00 XDGUSD @ limit 0.0200000"}},
                        }
                    ),
                ),
                "ticker": (
                    0,
                    json.dumps({"DOGE/USD": {"last_price": 0.0449, "bid_price": 0.0448, "ask_price": 0.0449}}),
                ),
            }
        )
        raw = dict(LIMIT)
        raw["action"] = "check"
        result = dispatch(raw, runner=run, binary="kraken")
        self.assertEqual(result["summary"], "buy 50.00 XDGUSD @ limit 0.0200000")
        self.assertEqual(result["notional"], "1 USD")
        self.assertIn("rests", result["note"])
        self.assertEqual(result["quote"]["last"], 0.0449)
        self.assertTrue(any("--validate" in argv for argv in calls))
        self.assertFalse(any("--yes" in argv for argv in calls))

    def test_place_sends_the_confirmed_limit(self) -> None:
        calls, run = scripted(
            {
                "place": (
                    0,
                    json.dumps(
                        {
                            "mode": "live",
                            "status": "submitted",
                            "order_id": "OVDJZC-GPEVX-YVWRXZ",
                            "token": "do-not-keep",
                        }
                    ),
                )
            }
        )
        raw = dict(LIMIT)
        raw["action"] = "place"
        raw["confirm"] = True
        result = dispatch(raw, runner=run, binary="kraken")
        self.assertEqual(result["order_id"], "OVDJZC-GPEVX-YVWRXZ")
        self.assertNotIn("token", result)
        self.assertEqual(calls[0][-1], "--yes")

    def test_open_orders_are_rows(self) -> None:
        _calls, run = scripted(
            {
                "open": (
                    0,
                    json.dumps(
                        {
                            "open": {
                                "OVDJZC-GPEVX-YVWRXZ": {
                                    "status": "open",
                                    "opentm": "1797472117.103701",
                                    "vol": "50.0",
                                    "vol_exec": "0.0",
                                    "descr": {
                                        "pair": "XDGUSD",
                                        "side": "buy",
                                        "ordertype": "limit",
                                        "price": "0.0200000",
                                        "order": "buy 50.00 XDGUSD @ limit 0.0200000",
                                    },
                                }
                            }
                        }
                    ),
                )
            }
        )
        result = dispatch({"action": "open"}, runner=run, binary="kraken")
        self.assertEqual(result["orders"][0]["txid"], "OVDJZC-GPEVX-YVWRXZ")
        self.assertTrue(result["orders"][0]["cancelable"])
        self.assertEqual(result["orders"][0]["filled"], "0.0")
        self.assertEqual(result["orders"][0]["price"], "0.0200000")
        self.assertEqual(result["orders"][0]["distance"], "")
        self.assertEqual(result["orders"][0]["time"], "2026-12-17T01:48:37.103701Z")

    def test_open_order_distance_is_percent_from_last(self) -> None:
        _calls, run = scripted(
            {
                "open": (
                    0,
                    json.dumps(
                        {
                            "open": {
                                "OVDJZC-GPEVX-YVWRXZ": {
                                    "status": "open",
                                    "vol": "50.0",
                                    "vol_exec": "0.0",
                                    "descr": {
                                        "pair": "XDGUSD",
                                        "side": "buy",
                                        "ordertype": "limit",
                                        "price": "0.02",
                                        "order": "buy 50.00 XDGUSD @ limit 0.0200000",
                                    },
                                }
                            }
                        }
                    ),
                ),
                "ticker": (
                    0,
                    json.dumps({"DOGE/USD": {"last_price": "0.04", "bid_price": "0.039", "ask_price": "0.041"}}),
                ),
            }
        )
        result = dispatch({"action": "open"}, runner=run, binary="kraken")
        self.assertEqual(result["orders"][0]["side"], "buy")
        self.assertEqual(result["orders"][0]["market"], "0.04")
        self.assertEqual(result["orders"][0]["distance"], "-50.00")
        self.assertEqual(_calls[1][6], "DOGE/USD")
        self.assertEqual(result["orders"][0]["cost"], "1 USD")
        self.assertEqual(result["orders"][0]["fee"], "")

    def test_open_order_cost_includes_the_maker_fee(self) -> None:
        _calls, run = scripted(
            {
                "open": (
                    0,
                    json.dumps(
                        {
                            "open": {
                                "OQXCGG-DJBXI-ZXJHJM": {
                                    "status": "open",
                                    "volume": "0.0001",
                                    "volume_executed": "0.0",
                                    "descr": {
                                        "pair": "XBTUSD",
                                        "side": "buy",
                                        "ordertype": "limit",
                                        "price": "40000.0",
                                        "order": "buy 0.0001 XBTUSD @ limit 40000.0",
                                    },
                                }
                            }
                        }
                    ),
                ),
                "ticker": (0, json.dumps({"BTC/USD": {"last_price": "47000", "bid_price": "46999", "ask_price": "47000"}})),
                "volume": (
                    0,
                    json.dumps(
                        {
                            "fees": {"XXBTZUSD": {"fee": "0.8000", "minfee": "0.0500"}},
                            "fees_maker": {"XXBTZUSD": {"fee": "0.4000", "minfee": "0.0000"}},
                        }
                    ),
                ),
            }
        )
        result = dispatch({"action": "open"}, runner=run, binary="kraken")
        self.assertEqual(result["orders"][0]["cost"], "4 USD")
        self.assertEqual(result["orders"][0]["fee"], "0.016 USD")
        self.assertEqual(_calls[2][5:8], ["volume", "--pair", "BTC/USD"])

    def test_cancel_requires_confirm_and_a_real_id(self) -> None:
        calls, run = scripted({"cancel": (0, json.dumps({"status": "canceled"}))})
        with self.assertRaises(OrderError):
            dispatch({"action": "cancel", "txid": "OVDJZC-GPEVX-YVWRXZ", "confirm": False}, runner=run, binary="kraken")
        self.assertEqual(calls, [])
        with self.assertRaises(OrderError):
            dispatch({"action": "cancel", "txid": "nope;rm", "confirm": True}, runner=run, binary="kraken")
        result = dispatch(
            {"action": "cancel", "txid": "ovdjzc-gpevx-yvwrxz", "confirm": True},
            runner=run,
            binary="kraken",
        )
        self.assertEqual(result["txid"], "OVDJZC-GPEVX-YVWRXZ")
        self.assertEqual(calls[0][-2:], ["OVDJZC-GPEVX-YVWRXZ", "--yes"])

    def test_week_range_uses_daily_candles(self) -> None:
        day = 86400
        end = 1_800_000_000
        calls, run = scripted(
            {
                "ohlc": (
                    0,
                    json.dumps(
                        {
                            "pair": "BTCUSD",
                            "candles": [
                                {"time": end - 400 * day, "high": "200000", "low": "1"},
                                {"time": end - 10 * day, "high": "120000", "low": "40000"},
                                {"time": end, "high": "110000", "low": "45000"},
                            ],
                        }
                    ),
                )
            }
        )
        result = dispatch({"action": "range", "pair": "btc/usd"}, runner=run, binary="kraken")
        self.assertEqual(result["pair"], "BTC/USD")
        self.assertEqual(result["low"], "40000")
        self.assertEqual(result["high"], "120000")
        self.assertEqual(result["days"], 2)
        self.assertEqual(len(result["candles"]), 3)
        self.assertEqual(result["candles"][0]["sym"], "BTC/USD")
        self.assertEqual(calls[0][5:9], ["ohlc", "BTC/USD", "--interval", "1440"])

    def test_rejection_uses_the_kraken_message(self) -> None:
        _calls, run = scripted({"ticker": (1, json.dumps({"error": "Unknown asset pair"}))})
        with self.assertRaises(OrderError) as caught:
            dispatch({"action": "quote", "pair": "DOGE/USD"}, runner=run, binary="kraken")
        self.assertIn("Unknown asset pair", str(caught.exception))

    def test_rejection_prefers_the_kraken_message(self) -> None:
        _calls, run = scripted(
            {"validate": (1, json.dumps({"error": "api", "message": "EGeneral:Invalid arguments:display volume minimum not met"}))}
        )
        raw = dict(LIMIT)
        raw["action"] = "check"
        with self.assertRaises(OrderError) as caught:
            dispatch(raw, runner=run, binary="kraken")
        self.assertIn("display volume minimum not met", str(caught.exception))

    def test_secret_text_is_not_returned(self) -> None:
        _calls, run = scripted({"ticker": (1, json.dumps({"error": "bad api_key secret"}))})
        with self.assertRaises(OrderError) as caught:
            dispatch({"action": "quote", "pair": "DOGE/USD"}, runner=run, binary="kraken")
        self.assertNotIn("secret", str(caught.exception).lower())

    def test_workspace_name_is_labeled(self) -> None:
        previous = os.environ.get("KRAKEN_WORKSPACE")
        os.environ["KRAKEN_WORKSPACE"] = "sandbox"
        try:
            _calls, run = scripted(
                {"ticker": (0, json.dumps({"DOGE/USD": {"last_price": 1, "bid_price": 1, "ask_price": 1}}))}
            )
            result = dispatch({"action": "quote", "pair": "DOGE/USD"}, runner=run, binary="kraken")
        finally:
            if previous is None:
                os.environ.pop("KRAKEN_WORKSPACE", None)
            else:
                os.environ["KRAKEN_WORKSPACE"] = previous
        self.assertEqual(result["account"], "workspace")
        self.assertEqual(result["accountLabel"], "Workspace sandbox")


if __name__ == "__main__":
    unittest.main()
