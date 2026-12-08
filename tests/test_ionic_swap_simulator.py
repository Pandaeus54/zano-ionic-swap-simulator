"""Tests for the Zano Ionic Swap Simulator.

No test touches the network: all live data comes from fixtures
copied from the spike's round-1 snapshot (8 Dec 2026, pair 643).
The fixed quote time 2026-12-08 06:20 UTC matches the spike demo,
so demo numbers must reproduce exactly.
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from zano_ionic_swap_simulator import fetch as fetch_mod
from zano_ionic_swap_simulator.cli import main as cli_main
from zano_ionic_swap_simulator.report import JS_WALK, build_report_html
from zano_ionic_swap_simulator.simulate import (
    age_label,
    build_book,
    fill_walk,
    format_receipt_text,
    parse_order,
    receipt_to_jsonable,
    simulate_receipt,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
NOW = datetime(2026, 12, 8, 6, 20, 0, tzinfo=timezone.utc)


def load_fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return json.load(handle)


def load_orders(name="orders-643.json"):
    return load_fixture(name)["data"]


def load_pair():
    return load_fixture("pair-643.json")["data"]


class TestFillWalk(unittest.TestCase):
    def setUp(self):
        self.orders = [parse_order(raw) for raw in load_orders()]
        for order in self.orders:
            from zano_ionic_swap_simulator.simulate import age_hours

            order["age_hours"] = age_hours(order["created"], NOW)
        self.book = build_book(self.orders, NOW)

    def test_demo_a_buy_100_cost_and_effective(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        self.assertEqual(round(float(receipt["total"]), 6), 41.571589)
        self.assertEqual(round(float(receipt["effective_price"]), 6), 0.415716)
        self.assertEqual(float(receipt["filled"]), 100.0)
        self.assertEqual(float(receipt["unfilled"]), 0.0)

    def test_demo_a_legs(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        legs = receipt["legs"]
        self.assertEqual(len(legs), 4)
        self.assertEqual(
            [(leg["order_id"], str(leg["price"]), float(leg["take"])) for leg in legs],
            [
                (3679918, "0.27", 1.0),
                (3681194, "0.391731747398", 69.1552),
                (3680734, "0.397", 0.01),
                (3681164, "0.4762", 29.8348),
            ],
        )

    def test_demo_a_skipped_min_apply(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        self.assertEqual(len(receipt["skipped"]), 1)
        skip = receipt["skipped"][0]
        self.assertEqual(skip["order_id"], 3679508)
        self.assertEqual(str(skip["price"]), "0.2679")
        self.assertIn("min_per_apply", skip["reason"])

    def test_demo_a_impact_and_depth(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        self.assertAlmostEqual(receipt["impact_vs_best_pct"], 55.18, places=2)
        self.assertAlmostEqual(receipt["impact_vs_last_rate_pct"], 0.52, places=2)
        self.assertAlmostEqual(receipt["depth_share_pct"], 6.37, places=2)

    def test_demo_b_sell_100(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "sell", NOW)
        self.assertEqual(round(float(receipt["total"]), 6), 33.642792)
        self.assertEqual(round(float(receipt["effective_price"]), 6), 0.336428)
        self.assertEqual(len(receipt["legs"]), 30)
        self.assertAlmostEqual(receipt["impact_vs_best_pct"], -43.93, places=2)
        self.assertAlmostEqual(receipt["depth_share_pct"], 17.31, places=2)
        self.assertEqual(receipt["skipped"], [])

    def test_demo_c_buy_300_unlocks_min_apply(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 300, "buy", NOW)
        self.assertEqual(round(float(receipt["total"]), 6), 86.439856)
        self.assertEqual(round(float(receipt["effective_price"]), 6), 0.288133)
        self.assertAlmostEqual(receipt["impact_vs_best_pct"], 7.55, places=2)
        self.assertEqual(receipt["legs"][0]["order_id"], 3679508)
        self.assertEqual(float(receipt["legs"][0]["take"]), 250.0)
        self.assertEqual(receipt["skipped"], [])

    def test_unfilled_when_book_too_shallow(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 2000, "buy", NOW)
        self.assertGreater(float(receipt["unfilled"]), 0.0)
        self.assertAlmostEqual(float(receipt["filled"]), 1569.3959, places=4)
        self.assertTrue(
            any("tidak cukup dalam" in w for w in receipt["warnings"])
        )

    def test_fill_walk_exact_min_apply_boundary(self):
        offers = [
            {
                "id": 1,
                "price": Decimal("0.5"),
                "left": Decimal("10"),
                "min_apply": Decimal("10"),
                "alias": "a",
                "is_instant": False,
            },
            {
                "id": 2,
                "price": Decimal("0.6"),
                "left": Decimal("10"),
                "min_apply": None,
                "alias": "b",
                "is_instant": False,
            },
        ]
        legs, skipped, unfilled = fill_walk(offers, Decimal("10"))
        self.assertEqual(len(legs), 1)
        self.assertEqual(legs[0]["order_id"], 1)
        self.assertEqual(float(unfilled), 0.0)
        legs, skipped, unfilled = fill_walk(offers, Decimal("9"))
        self.assertEqual(legs[0]["order_id"], 2)
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["order_id"], 1)


class TestBook(unittest.TestCase):
    def setUp(self):
        self.orders = [parse_order(raw) for raw in load_orders()]
        for order in self.orders:
            from zano_ionic_swap_simulator.simulate import age_hours

            order["age_hours"] = age_hours(order["created"], NOW)
        self.book = build_book(self.orders, NOW)

    def test_crossed_detection(self):
        self.assertTrue(self.book["crossed"])
        self.assertEqual(str(self.book["crossed_by"]), "0.3321")
        self.assertAlmostEqual(self.book["spread_pct"], -76.53, places=2)

    def test_best_ask_bid(self):
        self.assertEqual(str(self.book["best_ask"]), "0.2679")
        self.assertEqual(str(self.book["best_bid"]), "0.6")

    def test_depth_totals(self):
        self.assertAlmostEqual(float(self.book["ask_depth"]), 1569.3959, places=4)
        self.assertAlmostEqual(float(self.book["bid_depth"]), 577.6, places=1)
        self.assertEqual(self.book["ask_count"], 6)
        self.assertEqual(self.book["bid_count"], 36)

    def test_instant_counts_zero(self):
        self.assertEqual(self.book["instant_asks"], 0)
        self.assertEqual(self.book["instant_bids"], 0)

    def test_oldest_age(self):
        self.assertAlmostEqual(self.book["oldest_age_hours"], 411.2, delta=0.2)

    def test_normal_spread_synthetic(self):
        orders = [
            parse_order(
                {
                    "id": 1,
                    "type": "sell",
                    "price": "0.5",
                    "left": "10",
                    "min_per_apply_amount": None,
                    "createdAt": "2026-12-08T06:00:00.000Z",
                    "user": {"alias": "a"},
                    "isInstant": True,
                }
            ),
            parse_order(
                {
                    "id": 2,
                    "type": "buy",
                    "price": "0.4",
                    "left": "10",
                    "min_per_apply_amount": None,
                    "createdAt": "2026-12-08T06:00:00.000Z",
                    "user": {"alias": "b"},
                    "isInstant": False,
                }
            ),
        ]
        book = build_book(orders, NOW)
        self.assertFalse(book["crossed"])
        self.assertAlmostEqual(book["spread_pct"], 22.22, places=2)
        self.assertEqual(book["instant_asks"], 1)

    def test_empty_book(self):
        orders = [parse_order(raw) for raw in load_orders("orders-746.json")]
        book = build_book(orders, NOW)
        self.assertEqual(book["ask_count"], 0)
        self.assertEqual(book["bid_count"], 0)
        self.assertIsNone(book["best_ask"])
        self.assertIsNone(book["best_bid"])
        self.assertFalse(book["crossed"])
        self.assertIsNone(book["oldest_age_hours"])

    def test_one_sided_book(self):
        orders = [parse_order(raw) for raw in load_orders("orders-179.json")]
        book = build_book(orders, NOW)
        self.assertEqual(book["ask_count"], 0)
        self.assertEqual(book["bid_count"], 3)


class TestStaleness(unittest.TestCase):
    def test_age_label_boundaries(self):
        self.assertEqual(age_label(0.0), ("segar", 0))
        self.assertEqual(age_label(23.9), ("segar", 0))
        self.assertEqual(age_label(24.0), ("basi", 1))
        self.assertEqual(age_label(167.9), ("basi", 1))
        self.assertEqual(age_label(168.0), ("sangat basi", 2))
        self.assertEqual(age_label(411.2), ("sangat basi", 2))
        self.assertEqual(age_label(None), ("unknown", 0))

    def test_receipt_warns_very_stale_and_no_instant(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        joined = " ".join(receipt["warnings"])
        # Demo A legs top out at 141.6 h (the 411 h offer was skipped
        # by min_apply), so the warning is the 24 h one, not the 7 day one.
        self.assertIn("24 jam", joined)
        self.assertIn("instant", joined)
        big = simulate_receipt(load_pair(), load_orders(), 300, "buy", NOW)
        joined_big = " ".join(big["warnings"])
        self.assertIn("7 hari", joined_big)

    def test_receipt_warns_crossed(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        self.assertTrue(
            any(w.startswith("Buku CROSSED") for w in receipt["warnings"])
        )


class TestReceipt(unittest.TestCase):
    def test_receipt_has_all_keys(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        for key in (
            "pair_id",
            "pair_name",
            "first",
            "second",
            "side",
            "requested",
            "filled",
            "unfilled",
            "can_simulate",
            "quote_time_utc",
            "quote_time_wib",
            "book",
            "legs",
            "skipped",
            "total",
            "effective_price",
            "impact_vs_best_pct",
            "impact_vs_last_rate_pct",
            "last_rate",
            "last_rate_label",
            "depth_share_pct",
            "fee_zano",
            "fee_note",
            "warnings",
            "execution_note",
            "sources",
        ):
            self.assertIn(key, receipt, "missing key %s" % key)
        self.assertEqual(receipt["pair_id"], 643)
        self.assertEqual(receipt["pair_name"], "fusd/zano")
        self.assertEqual(str(receipt["fee_zano"]), "0.01")
        self.assertIn("Tidak ada fee Trade", receipt["fee_note"])

    def test_receipt_no_maker_address(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        text = format_receipt_text(receipt)
        dumped = json.dumps(receipt_to_jsonable(receipt))
        address = "ZxCRWxoqUXYfQMRRxKzSGnDGwLsDLh1ux3zwiXj5yKJ9MYZHiErsVG5gtzLehUo9X7Qex61tG1vkHdW1ihGCnvYg1brzAarDk"
        self.assertNotIn(address, text)
        self.assertNotIn(address, dumped)
        self.assertNotIn("ZxCRW", text)
        self.assertNotIn("ZxCRW", dumped)

    def test_receipt_text_contains_demo_numbers(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        text = format_receipt_text(receipt)
        self.assertIn("41.571589", text)
        self.assertIn("0.415716", text)
        self.assertIn("55.18%", text)
        self.assertIn("0,01 ZANO", text)
        self.assertIn("Quote indikatif", text)

    def test_receipt_jsonable(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        plain = receipt_to_jsonable(receipt)
        dumped = json.dumps(plain)
        reloaded = json.loads(dumped)
        self.assertEqual(reloaded["pair_id"], 643)
        self.assertIsInstance(reloaded["total"], float)

    def test_snapshot_determinism(self):
        first = receipt_to_jsonable(
            simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        )
        second = receipt_to_jsonable(
            simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        )
        self.assertEqual(first, second)

    def test_cannot_simulate_empty_book(self):
        receipt = simulate_receipt(load_pair(), load_orders("orders-746.json"), 10, "buy", NOW)
        self.assertFalse(receipt["can_simulate"])
        self.assertEqual(float(receipt["filled"]), 0.0)
        self.assertTrue(any("643" in w for w in receipt["warnings"]))

    def test_cannot_simulate_one_sided_buy_but_sell_works(self):
        orders = load_orders("orders-179.json")
        buy = simulate_receipt(load_pair(), orders, 10, "buy", NOW)
        self.assertFalse(buy["can_simulate"])
        sell = simulate_receipt(load_pair(), orders, 1, "sell", NOW)
        self.assertTrue(sell["can_simulate"])
        self.assertGreater(float(sell["total"]), 0.0)

    def test_last_rate_label(self):
        receipt = simulate_receipt(load_pair(), load_orders(), 100, "buy", NOW)
        self.assertIn("last-trade", receipt["last_rate_label"])
        self.assertEqual(str(receipt["last_rate"]), "0.413545759737")


class TestPairResolution(unittest.TestCase):
    def test_resolve_by_id(self):
        with mock.patch.object(
            fetch_mod, "get_pair", return_value={"id": 643}
        ) as getter:
            pair = fetch_mod.resolve_pair("643")
        self.assertEqual(pair["id"], 643)
        getter.assert_called_once_with(643)

    def test_resolve_ticker_single_match(self):
        single = [
            {
                "id": 999,
                "first_currency": {"code": "abc", "asset_id": "aa"},
                "second_currency": {"code": "zano", "asset_id": "bb"},
            }
        ]
        with mock.patch.object(
            fetch_mod, "list_pairs", return_value=single
        ):
            pair = fetch_mod.resolve_pair("abc/zano")
        self.assertEqual(pair["id"], 999)

    def test_resolve_ticker_ambiguous_fusd_zano(self):
        found = load_fixture("pairs-search-fusd.json")["data"]
        with mock.patch.object(fetch_mod, "list_pairs", return_value=found):
            with self.assertRaises(fetch_mod.AmbiguousPairError) as ctx:
                fetch_mod.resolve_pair("fusd/zano")
        self.assertEqual(len(ctx.exception.candidates), 4)
        self.assertIn("643", str(ctx.exception))

    def test_resolve_ticker_not_found(self):
        with mock.patch.object(fetch_mod, "list_pairs", return_value=[]):
            with self.assertRaises(fetch_mod.PairNotFoundError):
                fetch_mod.resolve_pair("nope/zano")

    def test_resolve_bad_format(self):
        with self.assertRaises(fetch_mod.PairNotFoundError):
            fetch_mod.resolve_pair("fusd")
        with self.assertRaises(fetch_mod.PairNotFoundError):
            fetch_mod.resolve_pair("fusd/")

    def test_resolve_case_insensitive(self):
        single = [
            {
                "id": 999,
                "first_currency": {"code": "abc", "asset_id": "aa"},
                "second_currency": {"code": "zano", "asset_id": "bb"},
            }
        ]
        with mock.patch.object(
            fetch_mod, "list_pairs", return_value=single
        ):
            pair = fetch_mod.resolve_pair("ABC/ZANO")
        self.assertEqual(pair["id"], 999)


class TestFetch(unittest.TestCase):
    def _curl_result(self, body, status=200, returncode=0):
        proc = mock.Mock()
        proc.returncode = returncode
        proc.stdout = (body + "\n%d" % status).encode("utf-8")
        proc.stderr = b""
        return proc

    def test_post_json_success(self):
        proc = self._curl_result('{"success": true, "data": 151}')
        with mock.patch.object(
            fetch_mod.subprocess, "run", return_value=proc
        ) as run:
            with mock.patch.object(fetch_mod.time, "sleep"):
                data = fetch_mod.post_json("/api/dex/get-pairs-pages-amount", {})
        self.assertEqual(data, 151)
        self.assertEqual(run.call_count, 1)

    def test_post_json_retries_then_success(self):
        fail = self._curl_result("", status=500)
        ok = self._curl_result('{"success": true, "data": [1, 2]}')
        with mock.patch.object(
            fetch_mod.subprocess, "run", side_effect=[fail, fail, ok]
        ) as run:
            with mock.patch.object(fetch_mod.time, "sleep") as sleep:
                data = fetch_mod.post_json("/api/orders/get-page", {"pairId": 643})
        self.assertEqual(data, [1, 2])
        self.assertEqual(run.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_post_json_all_retries_fail_raises(self):
        fail = self._curl_result("", status=503)
        with mock.patch.object(
            fetch_mod.subprocess, "run", return_value=fail
        ) as run:
            with mock.patch.object(fetch_mod.time, "sleep"):
                with self.assertRaises(fetch_mod.FetchError):
                    fetch_mod.post_json("/api/dex/get-pair", {"id": 643})
        self.assertEqual(run.call_count, fetch_mod.MAX_RETRIES)

    def test_post_json_4xx_hard_fail_no_retry(self):
        bad = self._curl_result("not found", status=400)
        with mock.patch.object(
            fetch_mod.subprocess, "run", return_value=bad
        ) as run:
            with mock.patch.object(fetch_mod.time, "sleep"):
                with self.assertRaises(fetch_mod.FetchError):
                    fetch_mod.post_json("/api/dex/get-pair", {"id": 0})
        self.assertEqual(run.call_count, 1)

    def test_post_json_success_false_hard_fail(self):
        proc = self._curl_result('{"success": false, "data": null}')
        with mock.patch.object(
            fetch_mod.subprocess, "run", return_value=proc
        ) as run:
            with mock.patch.object(fetch_mod.time, "sleep"):
                with self.assertRaises(fetch_mod.FetchError):
                    fetch_mod.post_json("/api/dex/get-pair", {"id": 643})
        self.assertEqual(run.call_count, 1)

    def test_post_json_bad_shape_missing_data(self):
        proc = self._curl_result('{"success": true}')
        with mock.patch.object(
            fetch_mod.subprocess, "run", return_value=proc
        ) as run:
            with mock.patch.object(fetch_mod.time, "sleep"):
                with self.assertRaises(fetch_mod.FetchError):
                    fetch_mod.post_json("/api/dex/get-pair", {"id": 643})
        self.assertEqual(run.call_count, 1)

    def test_post_json_unparsable_json_retries(self):
        bad = self._curl_result("this is not json")
        ok = self._curl_result('{"success": true, "data": {"id": 643}}')
        with mock.patch.object(
            fetch_mod.subprocess, "run", side_effect=[bad, ok]
        ) as run:
            with mock.patch.object(fetch_mod.time, "sleep"):
                data = fetch_mod.post_json("/api/dex/get-pair", {"id": 643})
        self.assertEqual(data, {"id": 643})
        self.assertEqual(run.call_count, 2)

    def test_get_orders_shape_check(self):
        proc = self._curl_result('{"success": true, "data": {"id": 1}}')
        with mock.patch.object(
            fetch_mod.subprocess, "run", return_value=proc
        ):
            with mock.patch.object(fetch_mod.time, "sleep"):
                with self.assertRaises(fetch_mod.FetchError):
                    fetch_mod.get_orders(643)


class TestCLI(unittest.TestCase):
    def _run_cli(self, argv, data_dir):
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli_main(["--data-dir", data_dir] + argv)
        return code, out.getvalue()

    def test_cli_simulate_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                fetch_mod, "resolve_pair", return_value=load_pair()
            ), mock.patch.object(
                fetch_mod, "get_orders", return_value=load_orders()
            ), mock.patch(
                "zano_ionic_swap_simulator.cli._now", return_value=NOW
            ):
                code, out = self._run_cli(
                    ["simulate", "643", "100", "--json"], tmp
                )
            self.assertEqual(code, 0)
            parsed = json.loads(out)
            self.assertEqual(round(parsed["total"], 6), 41.571589)
            history = os.path.join(tmp, "history.jsonl")
            self.assertTrue(os.path.exists(history))
            self.assertEqual(len(open(history).readlines()), 1)

    def test_cli_simulate_bad_amount_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self._run_cli(["simulate", "643", "0"], tmp)
            self.assertEqual(code, 2)
            code, out = self._run_cli(["simulate", "643", "abc"], tmp)
            self.assertEqual(code, 2)

    def test_cli_simulate_ambiguous_exit_2(self):
        found = load_fixture("pairs-search-fusd.json")["data"]
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                fetch_mod, "list_pairs", return_value=found
            ):
                code, out = self._run_cli(["simulate", "fusd/zano", "100"], tmp)
            self.assertEqual(code, 2)
            self.assertIn("4 pairs", out)

    def test_cli_history_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                fetch_mod, "resolve_pair", return_value=load_pair()
            ), mock.patch.object(
                fetch_mod, "get_orders", return_value=load_orders()
            ), mock.patch(
                "zano_ionic_swap_simulator.cli._now", return_value=NOW
            ):
                code, _out = self._run_cli(["simulate", "643", "100"], tmp)
                self.assertEqual(code, 0)
                code, out = self._run_cli(["history"], tmp)
            self.assertEqual(code, 0)
            self.assertIn("fusd/zano", out)
            self.assertIn("41.571589", out)

    def test_cli_unknown_command_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit) as ctx:
                cli_main(["--data-dir", tmp, "bogus"])
            self.assertEqual(ctx.exception.code, 2)

    def test_cli_pairs_whitelisted(self):
        whitelisted = load_fixture("pairs-page1-whitelisted.json")["data"]
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                fetch_mod, "list_pairs", return_value=whitelisted
            ), mock.patch.object(
                fetch_mod, "get_orders", return_value=[]
            ):
                code, out = self._run_cli(["pairs", "--whitelisted"], tmp)
            self.assertEqual(code, 0)
            self.assertIn("643", out)
            self.assertIn("fusd/zano", out)


class TestReport(unittest.TestCase):
    def _html(self):
        return build_report_html(load_pair(), load_orders(), NOW)

    def test_report_html_contains_demo_numbers(self):
        page = self._html()
        for number in ("41.571589", "0.415716", "33.642792", "86.439856"):
            self.assertIn(number, page, "missing demo number %s" % number)

    def test_report_html_no_addresses(self):
        page = self._html()
        self.assertNotIn("ZxCRW", page)
        self.assertNotIn("address", page.lower())

    def test_report_html_no_em_en_dash(self):
        page = self._html()
        self.assertEqual(page.count("\u2014"), 0)
        self.assertEqual(page.count("\u2013"), 0)

    def test_report_html_script_escape(self):
        page = self._html()
        self.assertEqual(page.count("</script>"), 1)
        # The embedded BOOK JSON must never contain a raw "</" that
        # could close the script tag early.
        book_json = page.split("var BOOK = ", 1)[1].split(";\nfunction walk", 1)[0]
        self.assertNotIn("</", book_json)
        # And the escape itself works when the data does contain "</".
        escaped = json.dumps({"x": "</script>"}).replace("</", "<\\/")
        self.assertNotIn("</script>", escaped)
        self.assertIn("<\\/script>", escaped)

    def test_report_sanitize_keeps_alias_only(self):
        from zano_ionic_swap_simulator.report import _sanitize_orders

        clean = _sanitize_orders(load_orders())
        self.assertEqual(len(clean), 42)
        self.assertIn("marcel", [o["alias"] for o in clean])
        dumped = json.dumps(clean)
        self.assertNotIn("ZxCRW", dumped)
        self.assertNotIn("address", dumped)
        self.assertEqual(
            sorted(clean[0].keys()),
            ["alias", "created", "id", "isInstant", "left", "min_apply",
             "price", "type"],
        )

    def test_js_walk_matches_python(self):
        from zano_ionic_swap_simulator.report import _sanitize_orders

        book = {
            "asks": sorted(
                [o for o in _sanitize_orders(load_orders()) if o["type"] == "sell"],
                key=lambda o: float(o["price"]),
            ),
            "bids": sorted(
                [o for o in _sanitize_orders(load_orders()) if o["type"] == "buy"],
                key=lambda o: float(o["price"]),
                reverse=True,
            ),
        }
        driver = JS_WALK + """
var fs = require('fs');
var book = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
function run(offers, amount) {
  var res = walk(offers, amount);
  var total = 0;
  res.legs.forEach(function (l) { total += parseFloat(l.price) * l.take; });
  return {legs: res.legs.length, skipped: res.skipped.length,
          total: total, unfilled: res.unfilled};
}
console.log(JSON.stringify({
  buy100: run(book.asks, 100),
  sell100: run(book.bids, 100),
  buy300: run(book.asks, 300)
}));
"""
        with tempfile.TemporaryDirectory() as tmp:
            book_path = os.path.join(tmp, "book.json")
            driver_path = os.path.join(tmp, "driver.js")
            with open(book_path, "w", encoding="utf-8") as handle:
                json.dump(book, handle)
            with open(driver_path, "w", encoding="utf-8") as handle:
                handle.write(driver)
            proc = subprocess.run(
                ["node", driver_path, book_path],
                capture_output=True, text=True, timeout=30,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js = json.loads(proc.stdout)
        self.assertEqual(js["buy100"]["legs"], 4)
        self.assertEqual(js["buy100"]["skipped"], 1)
        self.assertAlmostEqual(js["buy100"]["total"], 41.571589, places=6)
        self.assertEqual(js["sell100"]["legs"], 30)
        self.assertAlmostEqual(js["sell100"]["total"], 33.642792, places=6)
        self.assertEqual(js["buy300"]["legs"], 3)
        self.assertAlmostEqual(js["buy300"]["total"], 86.439856, places=6)


if __name__ == "__main__":
    unittest.main()
