"""Static HTML report for the Zano Ionic Swap Simulator.

`write_report` renders data/report.html from one live pair book:
a client-side simulation box (same fill-walk math as the CLI,
re-implemented in JavaScript), the ask/bid ladder, precomputed demo
tables (buy 100, sell 100, buy 300 for pair 643), and a "how to
read the Trade book" section.

Privacy: the embedded book keeps only order id, type, price, left,
min_per_apply_amount, alias, createdAt and isInstant. Maker wallet
addresses are stripped before embedding, exactly like in receipts.
The embedded JSON escapes "</" as "<\\/" so it cannot break out of
the script tag.
"""

import html
import json
from datetime import datetime, timezone

from zano_ionic_swap_simulator.simulate import (
    EXECUTION_NOTE,
    FEE_NOTE,
    age_hours,
    age_label,
    build_book,
    parse_order,
    simulate_receipt,
)

__all__ = ["JS_WALK", "build_report_html", "write_report"]

JS_WALK = """function walk(offers, amount) {
  var remaining = amount, legs = [], skipped = [];
  for (var i = 0; i < offers.length; i++) {
    if (remaining <= 0) break;
    var o = offers[i];
    var take = Math.min(parseFloat(o.left), remaining);
    if (o.min_apply !== null && take < parseFloat(o.min_apply)) {
      skipped.push({id: o.id, price: o.price, left: o.left,
                    min_apply: o.min_apply, would_take: take});
      continue;
    }
    legs.push({id: o.id, price: o.price, take: take, alias: o.alias,
               instant: o.isInstant, created: o.created});
    remaining -= take;
  }
  return {legs: legs, skipped: skipped, unfilled: remaining};
}
function fmt(n) { return Number(n).toFixed(6); }
function ageHours(created, nowMs) {
  return (nowMs - Date.parse(created)) / 3600000;
}
function ageLabel(h) {
  if (h >= 168) return 'sangat basi';
  if (h >= 24) return 'basi';
  return 'segar';
}
function simulate() {
  var amount = parseFloat(document.getElementById('amount').value);
  var side = document.getElementById('side').value;
  var out = document.getElementById('result');
  if (!(amount > 0)) { out.textContent = 'Jumlah harus lebih dari 0.'; return; }
  var offers = (side === 'buy' ? BOOK.asks : BOOK.bids).slice();
  var res = walk(offers, amount);
  var total = 0;
  res.legs.forEach(function (l) { total += parseFloat(l.price) * l.take; });
  var filled = amount - res.unfilled;
  var eff = filled > 0 ? total / filled : null;
  var best = offers.length ? parseFloat(offers[0].price) : null;
  var depth = 0;
  offers.forEach(function (o) { depth += parseFloat(o.left); });
  var nowMs = Date.now();
  var lines = [];
  lines.push((side === 'buy' ? 'BELI ' : 'JUAL ') + amount + ' ' + BOOK.first
    + ' di pair ' + BOOK.pair_id + ' (' + BOOK.pair_name + ')');
  if (res.legs.length === 0) {
    lines.push('TIDAK BISA DISIMULASIKAN: tidak ada offer di sisi ini '
      + 'atau semua offer terhalang min_per_apply_amount.');
  } else {
    res.legs.forEach(function (l) {
      lines.push('#' + l.id + ' ' + fmt(l.take) + ' ' + BOOK.first + ' @ '
        + l.price + ' (' + ageLabel(ageHours(l.created, nowMs)) + ', '
        + (l.instant ? 'instant' : 'manual') + ') oleh ' + l.alias);
    });
    res.skipped.forEach(function (s) {
      lines.push('DILEWATI #' + s.id + ' @ ' + s.price
        + ': take ' + fmt(s.would_take) + ' di bawah min_per_apply_amount '
        + s.min_apply);
    });
    lines.push('Total ' + (side === 'buy' ? 'biaya' : 'diterima') + ': '
      + fmt(total) + ' ' + BOOK.second + ' | harga efektif: '
      + (eff === null ? '-' : fmt(eff)) + ' ' + BOOK.second + '/' + BOOK.first);
    lines.push('Terisi: ' + fmt(filled) + ' dari ' + amount
      + ' (tidak terisi: ' + fmt(res.unfilled) + ') | depth share: '
      + (depth > 0 ? (amount / depth * 100).toFixed(2) : '0.00') + '%');
    if (best !== null && eff !== null) {
      lines.push('Price impact vs ' + (side === 'buy' ? 'best ask' : 'best bid')
        + ' ' + best + ': ' + ((eff / best - 1) * 100).toFixed(2) + '%');
    }
    if (res.legs.every(function (l) { return !l.instant; })) {
      lines.push('PERINGATAN: tidak ada counterparty instant di buku ini.');
    }
  }
  lines.push('Fee: 0.010000 ZANO. ' + BOOK.fee_note);
  lines.push(BOOK.execution_note);
  out.textContent = lines.join('\\n');
}
"""


def _sanitize_orders(raw_orders):
    """Strip everything a report must not show (maker addresses)."""
    out = []
    for raw in raw_orders:
        order = parse_order(raw)
        out.append(
            {
                "id": order["id"],
                "type": order["type"],
                "price": str(order["price"]),
                "left": str(order["left"]),
                "min_apply": (
                    None if order["min_apply"] is None else str(order["min_apply"])
                ),
                "alias": order["alias"],
                "created": raw.get("createdAt"),
                "isInstant": order["is_instant"],
            }
        )
    return out


def _ladder_rows(orders, first, now):
    rows = []
    for order in orders:
        label, _level = age_label(order["age_hours"])
        rows.append(
            "<tr><td>#%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td>%s</td><td>%.1f jam (%s)</td><td>%s</td></tr>"
            % (
                order["id"],
                order["price"],
                order["left"],
                order["min_apply"] if order["min_apply"] is not None else "-",
                order["alias"],
                order["age_hours"] if order["age_hours"] is not None else 0.0,
                label,
                "instant" if order["is_instant"] else "manual",
            )
        )
    return "\n".join(rows)


def _demo_table(receipt, title):
    first = receipt["first"]["code"]
    second = receipt["second"]["code"]
    if not receipt["can_simulate"]:
        return "<h3>%s</h3><p>Tidak bisa disimulasikan.</p>" % html.escape(title)
    rows = []
    for leg in receipt["legs"]:
        label, _level = age_label(leg["age_hours"])
        rows.append(
            "<tr><td>#%s</td><td>%.6f</td><td>%s</td><td>%.1f jam (%s)</td>"
            "<td>%s</td><td>%s</td></tr>"
            % (
                leg["order_id"],
                float(leg["take"]),
                leg["price"],
                leg["age_hours"] if leg["age_hours"] is not None else 0.0,
                label,
                "instant" if leg["is_instant"] else "manual",
                html.escape(leg["alias"]),
            )
        )
    skipped = ""
    for skip in receipt["skipped"]:
        skipped += (
            "<p>Dilewati #%s @ %s: %s</p>"
            % (skip["order_id"], skip["price"], html.escape(skip["reason"]))
        )
    verb = "biaya" if receipt["side"] == "buy" else "diterima"
    return (
        "<h3>%s</h3>"
        "<table><tr><th>Order</th><th>Jumlah (%s)</th><th>Harga (%s/%s)</th>"
        "<th>Umur</th><th>Jenis</th><th>Maker</th></tr>%s</table>%s"
        "<p>Total %s: <b>%.6f %s</b> | harga efektif: <b>%.6f %s/%s</b> | "
        "price impact vs %s: <b>%+.2f%%</b> | vs last rate: <b>%+.2f%%</b> | "
        "depth share: <b>%.2f%%</b></p>"
        % (
            html.escape(title),
            first,
            second,
            first,
            "\n".join(rows),
            skipped,
            verb,
            float(receipt["total"]),
            second,
            float(receipt["effective_price"]),
            second,
            first,
            "best ask" if receipt["side"] == "buy" else "best bid",
            receipt["impact_vs_best_pct"] or 0.0,
            receipt["impact_vs_last_rate_pct"] or 0.0,
            receipt["depth_share_pct"] or 0.0,
        )
    )


def build_report_html(pair, raw_orders, now, demos=(( "buy", 100), ("sell", 100), ("buy", 300))):
    """Render the full static report HTML from one live pair book."""
    orders = [parse_order(raw) for raw in raw_orders]
    for order in orders:
        order["age_hours"] = age_hours(order["created"], now)
    book = build_book(orders, now)
    first = (pair.get("first_currency") or {}).get("code", "?").lower()
    second = (pair.get("second_currency") or {}).get("code", "?").lower()
    first_asset = (pair.get("first_currency") or {}).get("asset_id", "?")
    second_asset = (pair.get("second_currency") or {}).get("asset_id", "?")
    rate = pair.get("rate")
    embedded = {
        "pair_id": pair.get("id"),
        "pair_name": "%s/%s" % (first, second),
        "first": first,
        "second": second,
        "rate": rate,
        "asks": [
            o
            for o in _sanitize_orders(raw_orders)
            if o["type"] == "sell"
        ],
        "bids": [
            o
            for o in _sanitize_orders(raw_orders)
            if o["type"] == "buy"
        ],
        "fee_note": FEE_NOTE,
        "execution_note": EXECUTION_NOTE,
    }
    embedded["asks"].sort(key=lambda o: float(o["price"]))
    embedded["bids"].sort(key=lambda o: float(o["price"]), reverse=True)
    embedded_json = json.dumps(embedded).replace("</", "<\\/")
    demo_html = []
    for side, amount in demos:
        receipt = simulate_receipt(pair, raw_orders, amount, side, now)
        title = "%s %s %s" % (
            "BELI" if side == "buy" else "JUAL",
            amount,
            first.upper(),
        )
        demo_html.append(_demo_table(receipt, title))
    from datetime import timedelta

    quote_wib = now.astimezone(timezone(timedelta(hours=7)))
    crossed_text = "normal"
    if book["crossed"]:
        crossed_text = (
            "CROSSED: best bid %.6f di atas best ask %.6f (spread %.2f%%)"
            % (
                float(book["best_bid"]),
                float(book["best_ask"]),
                book["spread_pct"],
            )
        )
    page = """<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<title>Zano Ionic Swap Simulator - pair %(pair_id)s</title>
<style>
body { font-family: sans-serif; max-width: 900px; margin: 2em auto; padding: 0 1em; }
table { border-collapse: collapse; margin: 1em 0; }
td, th { border: 1px solid #999; padding: 4px 8px; text-align: left; }
pre { background: #f4f4f4; padding: 1em; white-space: pre-wrap; }
.warn { color: #8a0000; }
</style>
</head>
<body>
<h1>Zano Ionic Swap Simulator</h1>
<p>Simulasi pre-trade untuk Zano Trade (Ionic Swaps): berapa sebenarnya
biaya satu swap sebelum wallet dihubungkan. Read-only, tanpa wallet,
tanpa eksekusi.</p>
<p>Pair %(pair_id)s (%(first)s/%(second)s). First asset: %(first_asset)s.
Second asset: %(second_asset)s.</p>
<p>Last rate pair: %(rate)s %(second)s/%(first)s (last-trade, basi sejak
%(rate_updated)s). Status buku: %(crossed)s. Buku: %(ask_count)s ask
(depth %(ask_depth)s %(first)s) | %(bid_count)s bid (depth %(bid_depth)s
%(first)s). Offer instant: %(instant_asks)s ask, %(instant_bids)s bid.
Offer tertua: %(oldest)s jam.</p>
<p>Quote diambil: %(quote_utc)s UTC / %(quote_wib)s WIB. Sumber:
https://api.trade.zano.org/api/orders/get-page dan
/api/dex/get-pair.</p>

<h2>Simulasikan sendiri</h2>
<p><label>Jumlah (%(first)s): <input id="amount" type="number" value="100" min="0" step="any"></label>
<label>Sisi: <select id="side"><option value="buy">Beli %(first)s</option>
<option value="sell">Jual %(first)s</option></select></label>
<button onclick="simulate()">Simulasikan</button></p>
<pre id="result">Isi jumlah lalu tekan Simulasikan. Perhitungan memakai buku di atas
(data saat laporan ini dibuat) dan berjalan sepenuhnya di browser.</pre>

<h2>Demo dari buku live</h2>
%(demos)s

<h2>Ladder asks (jual %(first)s, termurah dulu)</h2>
<table><tr><th>Order</th><th>Harga (%(second)s/%(first)s)</th>
<th>Sisa (%(first)s)</th><th>Min apply</th><th>Maker</th>
<th>Umur</th><th>Jenis</th></tr>
%(ask_rows)s</table>

<h2>Ladder bids (beli %(first)s, termahal dulu)</h2>
<table><tr><th>Order</th><th>Harga (%(second)s/%(first)s)</th>
<th>Sisa (%(first)s)</th><th>Min apply</th><th>Maker</th>
<th>Umur</th><th>Jenis</th></tr>
%(bid_rows)s</table>

<h2>Cara membaca buku Trade</h2>
<ul>
<li><b>Crossed book:</b> best bid bisa berdiri DI ATAS best ask. Ini bukan
bug: eksekusi butuh maker dan taker sama-sama apply, jadi order yang
bersilangan tetap berdiri. Jangan hitung spread negatif sebagai spread
biasa.</li>
<li><b>Min per apply:</b> sebagian offer punya jumlah minimum per apply.
Bila sisa yang kamu ambil di bawah minimum itu, offer dilewati. Inilah
yang membuat best ask jadi fatamorgana pada ukuran kecil.</li>
<li><b>Instant vs manual:</b> offer instant punya counterparty otomatis
yang apply dengan segera. Offer manual butuh maker online dan apply;
bisa tidak pernah terjadi.</li>
<li><b>Staleness:</b> offer Trade tidak punya tanggal kedaluwarsa. Yang
ada hanya umur: segar di bawah 24 jam, basi di atas 24 jam, sangat basi
di atas 7 hari. Buku Trade berubah dalam hitungan hari, bukan menit.</li>
<li><b>Mutual-apply:</b> quote simulator adalah simulasi terhadap
standing offer, BUKAN jaminan fill. %(execution_note)s</li>
<li><b>Fee:</b> %(fee_note)s</li>
<li><b>Privasi:</b> laporan ini hanya menampilkan alias maker, bukan
alamat wallet.</li>
</ul>
<p><i>Dibuat oleh Zano Ionic Swap Simulator v0.1.0. Data dari API publik
Zano Trade, tanpa wallet dan tanpa sign-in.</i></p>
<script>
var BOOK = %(book_json)s;
%(js_walk)s
</script>
</body>
</html>
""" % {
        "pair_id": pair.get("id"),
        "first": first,
        "second": second,
        "first_asset": first_asset,
        "second_asset": second_asset,
        "rate": rate,
        "rate_updated": pair.get("updatedAt") or pair.get("createdAt") or "?",
        "crossed": crossed_text,
        "ask_count": book["ask_count"],
        "bid_count": book["bid_count"],
        "ask_depth": book["ask_depth"],
        "bid_depth": book["bid_depth"],
        "instant_asks": book["instant_asks"],
        "instant_bids": book["instant_bids"],
        "oldest": book["oldest_age_hours"],
        "quote_utc": now.astimezone(timezone.utc).isoformat(),
        "quote_wib": quote_wib.isoformat(),
        "demos": "\n".join(demo_html),
        "ask_rows": _ladder_rows(book["asks"], first, now),
        "bid_rows": _ladder_rows(book["bids"], first, now),
        "book_json": embedded_json,
        "js_walk": JS_WALK,
        "execution_note": EXECUTION_NOTE,
        "fee_note": FEE_NOTE,
    }
    return page


def write_report(pair, raw_orders, out_path, now):
    """Fetch-free report writer: renders and writes the HTML file."""
    page = build_report_html(pair, raw_orders, now)
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(page)
    return out_path
