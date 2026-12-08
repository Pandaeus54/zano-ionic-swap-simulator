"""Simulation core for the Zano Ionic Swap Simulator.

Pure functions, no network: parse the public Trade order book, walk
it for one hypothetical swap, and build a receipt. All price math
uses Decimal so the demo numbers reproduce exactly.

Honesty rules enforced here (spike section 9, verdict conditions
1-6, 8):

- Fill-walk respects min_per_apply_amount: an offer whose take would
  fall below its minimum is SKIPPED and recorded with the reason.
- A crossed book (best bid above best ask) is reported as CROSSED,
  never as an ordinary spread.
- The only fee shown is the flat network fee of 0.01 ZANO per ionic
  swap transaction, plus the statement that no Trade fee was found in
  any public source. No coordinator percentage is ever invented.
- Offers have no expiry field in the Trade API, so staleness is
  reported from offer age: fresh under 24 h, stale from 24 h, very
  stale from 7 days.
- Every leg is labeled instant (automatic counterparty) or manual
  (the maker must come online and apply). A receipt with zero
  instant legs carries a warning.
- Maker wallet addresses NEVER enter a receipt: only the alias is
  kept. parse_order drops the address on purpose.
- The pair rate is always labeled as a last-trade rate, never as a
  market price.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

NETWORK_FEE_ZANO = Decimal("0.01")
STALE_AFTER_HOURS = 24.0
VERY_STALE_AFTER_HOURS = 168.0  # 7 days
WIB = timezone(timedelta(hours=7))

FEE_NOTE = (
    "Network fee flat 0,01 ZANO per transaksi ionic swap (dibakar). "
    "Tidak ada fee Trade yang ditemukan di sumber publik "
    "(docs/API/UI Trade, 8 Des 2026)."
)
EXECUTION_NOTE = (
    "Quote indikatif. Eksekusi butuh maker apply juga; tidak ada "
    "jaminan fill. Offer bisa berubah atau hilang sebelum kamu apply."
)
NO_INSTANT_WARNING = (
    "Tidak ada counterparty instant di buku ini: semua leg manual, "
    "maker harus online dan apply, bisa tidak pernah terjadi."
)

__all__ = [
    "NETWORK_FEE_ZANO",
    "STALE_AFTER_HOURS",
    "VERY_STALE_AFTER_HOURS",
    "FEE_NOTE",
    "EXECUTION_NOTE",
    "NO_INSTANT_WARNING",
    "parse_order",
    "parse_pair_currencies",
    "age_hours",
    "age_label",
    "build_book",
    "fill_walk",
    "simulate_receipt",
    "format_receipt_text",
    "receipt_to_jsonable",
]


def _dec(value, field, order_id):
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(
            "order %s has a bad %s value: %r" % (order_id, field, value)
        )


def _parse_time(text):
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_order(raw):
    """Normalize one raw order dict. Drops the maker address.

    Returns a dict with Decimal price/left/min_apply, alias, created
    datetime, is_instant flag, id and type. Raises ValueError when a
    required field is missing or malformed (API shape change).
    """
    order_id = raw.get("id")
    if order_id is None:
        raise ValueError("order without id: %r" % (raw,))
    if raw.get("type") not in ("buy", "sell"):
        raise ValueError("order %s has unknown type: %r" % (order_id, raw.get("type")))
    if raw.get("status") not in (None, "active"):
        raise ValueError(
            "order %s has unexpected status: %r" % (order_id, raw.get("status"))
        )
    price = _dec(raw.get("price"), "price", order_id)
    left = _dec(raw.get("left"), "left", order_id)
    min_apply_raw = raw.get("min_per_apply_amount")
    min_apply = (
        None
        if min_apply_raw is None
        else _dec(min_apply_raw, "min_per_apply_amount", order_id)
    )
    user = raw.get("user") or {}
    alias = user.get("alias") or "unknown"
    created = _parse_time(raw.get("createdAt"))
    if created is None:
        raise ValueError("order %s has no usable createdAt" % order_id)
    return {
        "id": order_id,
        "type": raw["type"],
        "price": price,
        "left": left,
        "min_apply": min_apply,
        "alias": alias,
        "created": created,
        "is_instant": bool(raw.get("isInstant")),
    }


def parse_pair_currencies(pair):
    """Extract first/second currency info from a pair dict."""
    out = {}
    for key in ("first_currency", "second_currency"):
        cur = pair.get(key) or {}
        out[key] = {
            "code": (cur.get("code") or "?").lower(),
            "name": cur.get("name") or "?",
            "asset_id": cur.get("asset_id") or "?",
        }
    return out


def age_hours(created, now):
    """Age of an offer in hours (float, one decimal)."""
    if created is None or now is None:
        return None
    return round((now - created).total_seconds() / 3600.0, 1)


def age_label(age_h):
    """Staleness label for an offer age in hours.

    Returns (label, level): 0 fresh, 1 stale, 2 very stale.
    """
    if age_h is None:
        return ("unknown", 0)
    if age_h >= VERY_STALE_AFTER_HOURS:
        return ("sangat basi", 2)
    if age_h >= STALE_AFTER_HOURS:
        return ("basi", 1)
    return ("segar", 0)


def build_book(orders, now):
    """Analyze a list of parsed orders into a book summary.

    `orders` is a list of parse_order dicts. Asks are sorted by
    ascending price, bids by descending price. Returns a dict with
    best ask/bid, depths, crossed status, instant counts and the
    oldest offer age.
    """
    asks = sorted(
        [o for o in orders if o["type"] == "sell"], key=lambda o: o["price"]
    )
    bids = sorted(
        [o for o in orders if o["type"] == "buy"],
        key=lambda o: o["price"],
        reverse=True,
    )
    best_ask = asks[0]["price"] if asks else None
    best_bid = bids[0]["price"] if bids else None
    ask_depth = sum((o["left"] for o in asks), Decimal("0"))
    bid_depth = sum((o["left"] for o in bids), Decimal("0"))
    crossed = bool(
        best_ask is not None and best_bid is not None and best_bid > best_ask
    )
    crossed_by = (best_bid - best_ask) if crossed else None
    spread_pct = None
    if best_ask is not None and best_bid is not None:
        mid = (best_ask + best_bid) / Decimal("2")
        if mid > 0:
            spread_pct = float((best_ask - best_bid) / mid * Decimal("100"))
    ages = [age_hours(o["created"], now) for o in orders]
    ages = [a for a in ages if a is not None]
    return {
        "asks": asks,
        "bids": bids,
        "ask_count": len(asks),
        "bid_count": len(bids),
        "best_ask": best_ask,
        "best_bid": best_bid,
        "ask_depth": ask_depth,
        "bid_depth": bid_depth,
        "crossed": crossed,
        "crossed_by": crossed_by,
        "spread_pct": spread_pct,
        "instant_asks": sum(1 for o in asks if o["is_instant"]),
        "instant_bids": sum(1 for o in bids if o["is_instant"]),
        "oldest_age_hours": max(ages) if ages else None,
    }


def fill_walk(offers, amount):
    """Walk sorted offers for a requested amount.

    `offers` must already be sorted in fill order (asks ascending for
    a buy, bids descending for a sell). An offer is skipped when the
    take it would get falls below its min_per_apply_amount; the skip
    is recorded with the reason. Returns (legs, skipped, unfilled)
    where legs carry order id, price, take, alias, age and instant
    flag, and unfilled is the amount the book could not cover.
    """
    remaining = Decimal(str(amount))
    legs = []
    skipped = []
    for offer in offers:
        if remaining <= 0:
            break
        take = min(offer["left"], remaining)
        if offer["min_apply"] is not None and take < offer["min_apply"]:
            skipped.append(
                {
                    "order_id": offer["id"],
                    "price": offer["price"],
                    "left": offer["left"],
                    "min_apply": offer["min_apply"],
                    "would_take": take,
                    "reason": (
                        "take %.6f di bawah min_per_apply_amount %.6f"
                        % (float(take), float(offer["min_apply"]))
                    ),
                }
            )
            continue
        legs.append(
            {
                "order_id": offer["id"],
                "price": offer["price"],
                "take": take,
                "alias": offer["alias"],
                "age_hours": offer.get("age_hours"),
                "is_instant": offer["is_instant"],
            }
        )
        remaining -= take
    return legs, skipped, remaining


def _fmt_dec(value):
    """Format a Decimal with 6 decimals, trimming trailing zeros."""
    text = format(value, ".6f")
    return text


def simulate_receipt(pair, raw_orders, amount, side, now):
    """Build the full receipt for one hypothetical swap.

    `pair` is the get-pair dict, `raw_orders` the raw orders list,
    `amount` the requested amount of FIRST currency, `side` "buy" or
    "sell", `now` an aware UTC datetime (quote time). The receipt is
    JSON-serializable except for Decimal values, which
    receipt_to_jsonable converts.
    """
    currencies = parse_pair_currencies(pair)
    first = currencies["first_currency"]
    second = currencies["second_currency"]
    orders = [parse_order(raw) for raw in raw_orders]
    for order in orders:
        order["age_hours"] = age_hours(order["created"], now)
    book = build_book(orders, now)
    amount_dec = Decimal(str(amount))
    side_offers = book["asks"] if side == "buy" else book["bids"]
    side_depth = book["ask_depth"] if side == "buy" else book["bid_depth"]
    best = book["best_ask"] if side == "buy" else book["best_bid"]
    other_best = book["best_bid"] if side == "buy" else book["best_ask"]
    legs, skipped, unfilled = fill_walk(side_offers, amount_dec)
    filled = amount_dec - unfilled
    total = sum(
        (leg["price"] * leg["take"] for leg in legs), Decimal("0")
    )
    effective = (total / filled) if filled > 0 else None
    last_rate = pair.get("rate")
    last_rate_dec = None
    if last_rate is not None:
        try:
            last_rate_dec = Decimal(str(last_rate))
        except InvalidOperation:
            last_rate_dec = None
    impact_vs_best = None
    if effective is not None and best is not None and best > 0:
        impact_vs_best = float((effective / best - Decimal("1")) * Decimal("100"))
    impact_vs_last = None
    if (
        effective is not None
        and last_rate_dec is not None
        and last_rate_dec > 0
    ):
        impact_vs_last = float(
            (effective / last_rate_dec - Decimal("1")) * Decimal("100")
        )
    depth_share = None
    if side_depth > 0:
        depth_share = float(amount_dec / side_depth * Decimal("100"))
    warnings = []
    if book["crossed"]:
        warnings.append(
            "Buku CROSSED: best bid %s di atas best ask %s (selisih %s, "
            "spread %.2f%%). Ini keadaan normal di Trade karena eksekusi "
            "butuh kedua belah pihak apply, bukan bug data."
            % (
                _fmt_dec(book["best_bid"]),
                _fmt_dec(book["best_ask"]),
                _fmt_dec(book["crossed_by"]),
                book["spread_pct"],
            )
        )
    if not legs:
        if side_offers:
            warnings.append(
                "Tidak ada leg yang bisa diambil: semua offer terhalang "
                "min_per_apply_amount untuk jumlah ini."
            )
        else:
            warnings.append(
                "Tidak bisa mensimulasikan sisi %s: tidak ada offer %s di "
                "pair ini. Coba pair 643 (fusd/zano), satu-satunya buku "
                "dua sisi saat ini."
                % (side, "jual" if side == "buy" else "beli")
            )
    else:
        if all(not leg["is_instant"] for leg in legs):
            warnings.append(NO_INSTANT_WARNING)
        stale_levels = [
            age_label(leg["age_hours"])[1] for leg in legs
        ]
        if stale_levels and max(stale_levels) == 2:
            warnings.append(
                "Ada leg yang sangat basi (umur di atas 7 hari): offer "
                "setua itu besar kemungkinan sudah tidak dijaga makernya."
            )
        elif stale_levels and max(stale_levels) == 1:
            warnings.append(
                "Ada leg yang basi (umur di atas 24 jam): re-quote sebelum "
                "apply."
            )
    if unfilled > 0 and legs:
        warnings.append(
            "Buku tidak cukup dalam: %.6f %s tidak terisi dari %.6f yang "
            "diminta."
            % (float(unfilled), first["code"], float(amount_dec))
        )
    can_simulate = bool(legs)
    last_rate_updated = pair.get("updatedAt") or pair.get("createdAt")
    receipt = {
        "pair_id": pair.get("id"),
        "pair_name": "%s/%s" % (first["code"], second["code"]),
        "first": first,
        "second": second,
        "side": side,
        "requested": amount_dec,
        "filled": filled,
        "unfilled": unfilled,
        "can_simulate": can_simulate,
        "quote_time_utc": now.astimezone(timezone.utc).isoformat(),
        "quote_time_wib": now.astimezone(WIB).isoformat(),
        "book": {
            "ask_count": book["ask_count"],
            "bid_count": book["bid_count"],
            "best_ask": book["best_ask"],
            "best_bid": book["best_bid"],
            "ask_depth": book["ask_depth"],
            "bid_depth": book["bid_depth"],
            "crossed": book["crossed"],
            "crossed_by": book["crossed_by"],
            "spread_pct": book["spread_pct"],
            "instant_asks": book["instant_asks"],
            "instant_bids": book["instant_bids"],
            "oldest_age_hours": book["oldest_age_hours"],
        },
        "legs": legs,
        "skipped": skipped,
        "total": total,
        "effective_price": effective,
        "impact_vs_best_pct": impact_vs_best,
        "impact_vs_last_rate_pct": impact_vs_last,
        "last_rate": last_rate_dec,
        "last_rate_label": (
            "last-trade, basi sejak %s" % last_rate_updated
            if last_rate_updated
            else "last-trade (tanggal tidak diketahui)"
        ),
        "depth_share_pct": depth_share,
        "fee_zano": NETWORK_FEE_ZANO,
        "fee_note": FEE_NOTE,
        "warnings": warnings,
        "execution_note": EXECUTION_NOTE,
        "sources": [
            "https://api.trade.zano.org/api/orders/get-page",
            "https://api.trade.zano.org/api/dex/get-pair",
        ],
    }
    return receipt


def _jsonable(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: _jsonable(val) for key, val in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def receipt_to_jsonable(receipt):
    """Convert a receipt to plain JSON types (Decimals become floats)."""
    return _jsonable(receipt)


def format_receipt_text(receipt):
    """Render a receipt as human-readable text (Indonesian)."""
    first = receipt["first"]["code"]
    second = receipt["second"]["code"]
    lines = []
    lines.append("SIMULASI SWAP: %s %s (%s)" % (
        "BELI" if receipt["side"] == "buy" else "JUAL",
        _fmt_dec(receipt["requested"]),
        receipt["pair_name"],
    ))
    lines.append("pair id: %s | quote: %s UTC / %s WIB" % (
        receipt["pair_id"],
        receipt["quote_time_utc"],
        receipt["quote_time_wib"],
    ))
    lines.append(
        "last rate pair: %s %s/%s (%s)"
        % (
            _fmt_dec(receipt["last_rate"])
            if receipt["last_rate"] is not None
            else "?",
            second,
            first,
            receipt["last_rate_label"],
        )
    )
    book = receipt["book"]
    if book["crossed"]:
        lines.append(
            "STATUS BUKU: CROSSED (best bid %s di atas best ask %s, "
            "selisih %s %s/%s, spread %.2f%%)"
            % (
                _fmt_dec(book["best_bid"]),
                _fmt_dec(book["best_ask"]),
                _fmt_dec(book["crossed_by"]),
                second,
                first,
                book["spread_pct"],
            )
        )
    else:
        if book["spread_pct"] is None:
            lines.append(
                "status buku: tidak ada spread "
                "(buku tidak punya kedua sisi)"
            )
        else:
            lines.append(
                "status buku: spread normal (best ask %s, best bid %s, "
                "spread %.2f%%)"
                % (
                    _fmt_dec(book["best_ask"])
                    if book["best_ask"] is not None
                    else "-",
                    _fmt_dec(book["best_bid"])
                    if book["best_bid"] is not None
                    else "-",
                    book["spread_pct"],
                )
            )
    lines.append(
        "buku: %d ask (depth %s %s, %d instant) | %d bid (depth %s %s, "
        "%d instant) | offer tertua %.1f jam"
        % (
            book["ask_count"],
            _fmt_dec(book["ask_depth"]),
            first,
            book["instant_asks"],
            book["bid_count"],
            _fmt_dec(book["bid_depth"]),
            first,
            book["instant_bids"],
            book["oldest_age_hours"]
            if book["oldest_age_hours"] is not None
            else 0.0,
        )
    )
    if not receipt["can_simulate"]:
        lines.append("")
        lines.append("TIDAK BISA DISIMULASIKAN.")
        for warning in receipt["warnings"]:
            lines.append("- " + warning)
        lines.append(receipt["execution_note"])
        return "\n".join(lines)
    lines.append("")
    lines.append("FILL-WALK (%d leg):" % len(receipt["legs"]))
    for leg in receipt["legs"]:
        label, _level = age_label(leg["age_hours"])
        lines.append(
            "  #%s %s %s @ %s %s/%s (umur %.1f jam, %s, %s) oleh %s"
            % (
                leg["order_id"],
                _fmt_dec(leg["take"]),
                first,
                _fmt_dec(leg["price"]),
                second,
                first,
                leg["age_hours"] if leg["age_hours"] is not None else 0.0,
                label,
                "instant" if leg["is_instant"] else "manual",
                leg["alias"],
            )
        )
    for skip in receipt["skipped"]:
        lines.append(
            "  DILEWATI #%s @ %s: %s"
            % (skip["order_id"], _fmt_dec(skip["price"]), skip["reason"])
        )
    lines.append("")
    verb = "biaya" if receipt["side"] == "buy" else "diterima"
    lines.append(
        "total %s: %s %s | harga efektif: %s %s/%s"
        % (
            verb,
            _fmt_dec(receipt["total"]),
            second,
            _fmt_dec(receipt["effective_price"]),
            second,
            first,
        )
    )
    lines.append(
        "terisi: %s %s dari %s diminta (tidak terisi: %s %s) | "
        "depth share: %.2f%%"
        % (
            _fmt_dec(receipt["filled"]),
            first,
            _fmt_dec(receipt["requested"]),
            _fmt_dec(receipt["unfilled"]),
            first,
            receipt["depth_share_pct"]
            if receipt["depth_share_pct"] is not None
            else 0.0,
        )
    )
    if receipt["impact_vs_best_pct"] is not None:
        lines.append(
            "price impact vs %s %s: %+.2f%% | vs last rate: %+.2f%%"
            % (
                "best ask" if receipt["side"] == "buy" else "best bid",
                _fmt_dec(
                    book["best_ask"]
                    if receipt["side"] == "buy"
                    else book["best_bid"]
                ),
                receipt["impact_vs_best_pct"],
                receipt["impact_vs_last_rate_pct"]
                if receipt["impact_vs_last_rate_pct"] is not None
                else 0.0,
            )
        )
    lines.append("fee: %s ZANO. %s" % (_fmt_dec(receipt["fee_zano"]), receipt["fee_note"]))
    lines.append("")
    for warning in receipt["warnings"]:
        lines.append("PERINGATAN: " + warning)
    lines.append(receipt["execution_note"])
    lines.append("sumber: " + ", ".join(receipt["sources"]))
    return "\n".join(lines)
