"""Command-line interface for the Zano Ionic Swap Simulator.

Commands:
  simulate <pair> <amount> [--side buy|sell] [--json] [--report]
      simulate one hypothetical swap against the live public book.
      pair is a numeric id (643) or "first/second" (fusd/zano);
      ticker pairs that collide are rejected, use the pair id.
  pairs [--whitelisted] [--search TEXT]
      list pairs with rate (labeled last-trade) and volume; order
      counts are fetched when the result set is small (20 or fewer).
  book <pair>
      show the ask/bid ladder with age, alias and instant/manual.
  history [--limit N]
      show stored simulation rounds from data/history.jsonl.
  report [--pair 643]
      fetch the live book and write the static data/report.html.

Exit codes: 0 success, 1 DEGRADED (the Trade API did not answer or
changed shape; no stale data is shown as fresh), 2 usage error
(bad amount, unknown pair, ambiguous ticker).

Read-only: no wallet, no sign-in, no swap execution, no purchase.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from zano_ionic_swap_simulator import __version__
from zano_ionic_swap_simulator import fetch as fetch_mod
from zano_ionic_swap_simulator.report import write_report
from zano_ionic_swap_simulator.simulate import (
    age_hours,
    age_label,
    build_book,
    format_receipt_text,
    parse_order,
    receipt_to_jsonable,
    simulate_receipt,
)

__all__ = ["main"]


def _data_dir(args):
    """Resolve the data directory: explicit flag, else ./data."""
    if args.data_dir is not None:
        return args.data_dir
    return os.path.join(os.getcwd(), "data")


def _now():
    return datetime.now(timezone.utc)


def _load_history(path):
    entries = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
    return entries


def _append_history(path, receipt):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    entry = receipt_to_jsonable(receipt)
    entry["recorded_at_utc"] = _now().isoformat()
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
    return entry


def _fetch_pair_and_book(pair_spec):
    """Resolve a pair spec and fetch its live book. Returns (pair, orders)."""
    try:
        pair = fetch_mod.resolve_pair(pair_spec)
    except fetch_mod.PairNotFoundError as exc:
        print("ERROR: %s" % exc)
        raise SystemExit(2)
    except fetch_mod.AmbiguousPairError as exc:
        print("ERROR: %s" % exc)
        raise SystemExit(2)
    try:
        orders = fetch_mod.get_orders(pair["id"])
    except fetch_mod.FetchError as exc:
        print("DEGRADED: Trade API did not answer: %s" % exc)
        print("No stale data is shown as fresh. Try again later.")
        raise SystemExit(1)
    return pair, orders


def _parse_amount(text):
    try:
        amount = Decimal(str(text))
    except InvalidOperation:
        print("ERROR: amount must be a number, got %r" % text)
        raise SystemExit(2)
    if amount <= 0:
        print("ERROR: amount must be greater than 0, got %s" % text)
        raise SystemExit(2)
    return amount


def cmd_simulate(args):
    """Simulate one swap against the live book."""
    amount = _parse_amount(args.amount)
    pair, orders = _fetch_pair_and_book(args.pair)
    now = _now()
    try:
        receipt = simulate_receipt(pair, orders, amount, args.side, now)
    except ValueError as exc:
        print("DEGRADED: Trade API changed shape: %s" % exc)
        print("No stale data is shown as fresh.")
        return 1
    _append_history(
        os.path.join(_data_dir(args), "history.jsonl"), receipt
    )
    if args.json:
        print(json.dumps(receipt_to_jsonable(receipt), indent=2))
    else:
        print(format_receipt_text(receipt))
    if args.report:
        out = os.path.join(_data_dir(args), "report.html")
        os.makedirs(_data_dir(args), exist_ok=True)
        write_report(pair, orders, out, now)
        print("report written: %s" % out)
    return 0


def cmd_pairs(args):
    """List pairs, with order counts for small result sets."""
    try:
        if args.whitelisted:
            pairs = fetch_mod.list_pairs(whitelisted_only=True)
        elif args.search:
            pairs = fetch_mod.list_pairs(search_text=args.search)
        else:
            pairs = fetch_mod.list_pairs()
    except fetch_mod.FetchError as exc:
        print("DEGRADED: Trade API did not answer: %s" % exc)
        print("No stale data is shown as fresh. Try again later.")
        return 1
    pairs.sort(key=lambda p: p.get("id", 0))
    show_counts = len(pairs) <= 20
    counts = {}
    if show_counts:
        for pair in pairs:
            try:
                counts[pair["id"]] = len(fetch_mod.get_orders(pair["id"]))
            except fetch_mod.FetchError as exc:
                print(
                    "DEGRADED: could not fetch orders for pair %s: %s"
                    % (pair["id"], exc)
                )
                return 1
    print(
        "%-6s %-16s %-18s %-8s %s"
        % ("id", "pair", "last rate", "vol 24h", "orders")
    )
    for pair in pairs:
        first = (pair.get("first_currency") or {}).get("code", "?")
        second = (pair.get("second_currency") or {}).get("code", "?")
        rate = pair.get("rate")
        rate_text = "%.6f" % float(rate) if rate is not None else "-"
        print(
            "%-6s %-16s %-18s %-8s %s"
            % (
                pair.get("id"),
                "%s/%s" % (first, second),
                rate_text,
                pair.get("volume"),
                counts.get(pair["id"], "-"),
            )
        )
    print(
        "Note: rates are last-trade rates, not market prices. "
        "Order counts are shown only for result sets of 20 or fewer; "
        "use --whitelisted or --search to narrow the list."
        if not show_counts
        else "Rates are last-trade rates, not market prices."
    )
    return 0


def cmd_book(args):
    """Show the ask/bid ladder for one pair."""
    pair, orders = _fetch_pair_and_book(args.pair)
    now = _now()
    parsed = [parse_order(raw) for raw in orders]
    for order in parsed:
        order["age_hours"] = age_hours(order["created"], now)
    book = build_book(parsed, now)
    first = (pair.get("first_currency") or {}).get("code", "?")
    second = (pair.get("second_currency") or {}).get("code", "?")
    print(
        "pair %s (%s/%s) | last rate %s (last-trade) | quote %s UTC"
        % (pair.get("id"), first, second, pair.get("rate"), now.isoformat())
    )
    if book["crossed"]:
        print(
            "STATUS BUKU: CROSSED (best bid %s di atas best ask %s, "
            "spread %.2f%%)"
            % (
                book["best_bid"],
                book["best_ask"],
                book["spread_pct"],
            )
        )
    else:
        if book["spread_pct"] is None:
            print("spread: tidak ada (buku tidak punya kedua sisi)")
        else:
            print(
                "spread: %.2f%% (best ask %s, best bid %s)"
                % (
                    book["spread_pct"],
                    book["best_ask"],
                    book["best_bid"],
                )
            )
    print(
        "asks: %d (depth %s %s, %d instant) | bids: %d (depth %s %s, "
        "%d instant)"
        % (
            book["ask_count"],
            book["ask_depth"],
            first,
            book["instant_asks"],
            book["bid_count"],
            book["bid_depth"],
            first,
            book["instant_bids"],
        )
    )
    print("")
    print("ASKS (termurah dulu):")
    for order in book["asks"]:
        label, _level = age_label(order["age_hours"])
        print(
            "  #%s %s %s @ %s %s/%s | min_apply %s | %.1f jam (%s) | %s | %s"
            % (
                order["id"],
                order["left"],
                first,
                order["price"],
                second,
                first,
                order["min_apply"]
                if order["min_apply"] is not None
                else "-",
                order["age_hours"] if order["age_hours"] is not None else 0.0,
                label,
                "instant" if order["is_instant"] else "manual",
                order["alias"],
            )
        )
    print("BIDS (termahal dulu):")
    for order in book["bids"]:
        label, _level = age_label(order["age_hours"])
        print(
            "  #%s %s %s @ %s %s/%s | min_apply %s | %.1f jam (%s) | %s | %s"
            % (
                order["id"],
                order["left"],
                first,
                order["price"],
                second,
                first,
                order["min_apply"]
                if order["min_apply"] is not None
                else "-",
                order["age_hours"] if order["age_hours"] is not None else 0.0,
                label,
                "instant" if order["is_instant"] else "manual",
                order["alias"],
            )
        )
    return 0


def cmd_history(args):
    """Show stored simulation rounds."""
    path = os.path.join(_data_dir(args), "history.jsonl")
    entries = _load_history(path)
    if not entries:
        print("No simulations recorded yet (history is empty).")
        return 0
    for entry in entries[-args.limit:]:
        print(
            "%s | %s %s %s | filled %.6f | total %.6f %s | "
            "eff %.6f | %s"
            % (
                entry.get("recorded_at_utc", "?"),
                entry.get("side"),
                entry.get("requested"),
                entry.get("pair_name"),
                entry.get("filled", 0.0),
                entry.get("total", 0.0),
                entry.get("second", {}).get("code", ""),
                entry.get("effective_price") or 0.0,
                "OK" if entry.get("can_simulate") else "TIDAK BISA",
            )
        )
    return 0


def cmd_report(args):
    """Fetch the live book and write the static HTML report."""
    pair, orders = _fetch_pair_and_book(args.pair)
    now = _now()
    out = os.path.join(_data_dir(args), "report.html")
    os.makedirs(_data_dir(args), exist_ok=True)
    write_report(pair, orders, out, now)
    print("report written: %s" % out)
    return 0


def build_parser():
    """Build the argument parser."""
    parser = argparse.ArgumentParser(
        prog="swap-sim",
        description=(
            "Zano Ionic Swap Simulator v%s: pre-trade simulation "
            "against the public Zano Trade book. Read-only." % __version__
        ),
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--data-dir",
        default=None,
        help="data directory for history.jsonl and report.html (default ./data)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sim = sub.add_parser(
        "simulate", help="simulate one swap against the live book"
    )
    sim.add_argument("pair", help="pair id (643) or first/second (fusd/zano)")
    sim.add_argument("amount", help="amount of FIRST currency")
    sim.add_argument(
        "--side", choices=["buy", "sell"], default="buy",
        help="buy first currency (take asks) or sell it (take bids)",
    )
    sim.add_argument("--json", action="store_true", help="machine JSON output")
    sim.add_argument(
        "--report", action="store_true",
        help="also write data/report.html from this book",
    )
    sim.set_defaults(func=cmd_simulate)

    pairs = sub.add_parser("pairs", help="list pairs")
    pairs.add_argument(
        "--whitelisted", action="store_true",
        help="only whitelisted pairs",
    )
    pairs.add_argument("--search", default=None, help="search text (ticker)")
    pairs.set_defaults(func=cmd_pairs)

    book = sub.add_parser("book", help="show the ask/bid ladder")
    book.add_argument("pair", help="pair id (643) or first/second (fusd/zano)")
    book.set_defaults(func=cmd_book)

    history = sub.add_parser("history", help="show stored simulations")
    history.add_argument(
        "--limit", type=int, default=20, help="entries to show (default 20)"
    )
    history.set_defaults(func=cmd_history)

    report = sub.add_parser("report", help="write the static HTML report")
    report.add_argument(
        "--pair", default="643", help="pair id or first/second (default 643)"
    )
    report.set_defaults(func=cmd_report)
    return parser


def main(argv=None):
    """Entry point. Returns an exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SystemExit as exc:
        return int(exc.code or 0)
    except fetch_mod.FetchError as exc:
        print("DEGRADED: Trade API did not answer: %s" % exc)
        print("No stale data is shown as fresh. Try again later.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
