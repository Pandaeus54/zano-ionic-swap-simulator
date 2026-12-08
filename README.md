# Zano Ionic Swap Simulator

Simulasi pre-trade untuk Zano Trade (Ionic Swaps): sebelum wallet
dihubungkan, tool ini menghitung berapa sebenarnya biaya satu swap,
di harga efektif berapa, dan seberapa besar ia memakan buku.

Jawaban yang diberikannya, untuk satu pair dan satu jumlah:

- fill-walk: offer mana saja yang terambil, di harga berapa, dan
  offer mana yang dilewati karena min_per_apply_amount
- harga efektif, price impact vs best ask/bid dan vs last rate pair,
  depth share, total biaya atau proceeds
- status buku (CROSSED atau spread normal), jumlah offer instant vs
  manual, umur offer dan peringatan staleness
- fee: hanya network fee flat 0,01 ZANO, plus pernyataan jujur bahwa
  tidak ada fee Trade yang ditemukan di sumber publik

Tool ini read-only penuh: tidak mengeksekusi swap, tidak connect
wallet, tidak meminta seed atau private key, tidak mint apa pun.
Data berasal dari API publik Zano Trade (`https://api.trade.zano.org`).

## Instalasi

Stdlib-only Python, tanpa dependensi.

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/swap-sim simulate 643 100
```

Atau tanpa instalasi:

```bash
PYTHONPATH=src python3 -m zano_ionic_swap_simulator simulate 643 100
```

## Perintah

```bash
swap-sim simulate <pair> <amount> [--side buy|sell] [--json] [--report]
swap-sim pairs [--whitelisted] [--search TEXT]
swap-sim book <pair>
swap-sim history [--limit N]
swap-sim report [--pair 643]
```

`pair` bisa berupa id numerik (`643`) atau `first/second`
(`fusd/zano`). Ticker di Trade bertabrakan: ada empat pair berbeda
yang semuanya bernama `fusd/zano` (asset id berbeda), jadi bila
ticker cocok lebih dari satu pair, tool MENOLAK dan menampilkan
kandidatnya; pakai id pair. `amount` adalah jumlah FIRST currency
(mis. 100 = 100 fUSD pada pair fusd/zano). Sisi default `buy`
(membeli first currency dengan second, mengambil asks).

Exit code: 0 sukses, 1 DEGRADED (API Trade tidak menjawab atau
berubah bentuk; tidak ada data basi yang disajikan sebagai segar),
2 kesalahan pemakaian (jumlah tidak valid, pair tidak dikenal,
ticker ambigu).

## Contoh

```bash
$ swap-sim simulate 643 100
SIMULASI SWAP: BELI 100.000000 (fusd/zano)
pair id: 643 | quote: 2026-12-08T06:39:46 UTC / 2026-12-08T13:39:46 WIB
last rate pair: 0.413546 zano/fusd (last-trade, basi sejak 2026-12-08T06:35:21Z)
STATUS BUKU: CROSSED (best bid 0.600000 di atas best ask 0.267900, selisih 0.332100 zano/fusd, spread -76.53%)
buku: 6 ask (depth 1569.395900 fusd, 0 instant) | 36 bid (depth 577.600200 fusd, 0 instant) | offer tertua 411.5 jam

FILL-WALK (4 leg):
  #3679918 1.000000 fusd @ 0.270000 zano/fusd (umur 141.9 jam, basi, manual) oleh decryptr
  #3681194 69.155200 fusd @ 0.391732 zano/fusd (umur 42.3 jam, basi, manual) oleh marketmaker777
  #3680734 0.010000 fusd @ 0.397000 zano/fusd (umur 85.1 jam, basi, manual) oleh onuryrtc
  #3681164 29.834800 fusd @ 0.476200 zano/fusd (umur 48.0 jam, basi, manual) oleh levifeldman
  DILEWATI #3679508 @ 0.267900: take 100.000000 di bawah min_per_apply_amount 250.000000

total biaya: 41.571589 zano | harga efektif: 0.415716 zano/fusd
terisi: 100.000000 fusd dari 100.000000 diminta (tidak terisi: 0.000000 fusd) | depth share: 6.37%
price impact vs best ask 0.267900: +55.18% | vs last rate: +0.52%
fee: 0.010000 ZANO. Network fee flat 0,01 ZANO per transaksi ionic swap (dibakar). Tidak ada fee Trade yang ditemukan di sumber publik (docs/API/UI Trade, 8 Des 2026).
```

Beli 300 fUSD justru lebih murah per unit, karena membuka kunci
offer termurah yang min_apply-nya 250:

```bash
$ swap-sim simulate 643 300
total biaya: 86.439856 zano | harga efektif: 0.288133 zano/fusd
price impact vs best ask 0.267900: +7.55% | vs last rate: -30.33%
```

Jual 100 fUSD menunjukkan best bid 0,6 hanya untuk 0,1 fUSD:

```bash
$ swap-sim simulate 643 100 --side sell
total diterima: 33.642792 zano | harga efektif: 0.336428 zano/fusd
price impact vs best bid 0.600000: -43.93% | vs last rate: -18.65%
```

Buku kosong dijawab dengan jujur, bukan dikarang:

```bash
$ swap-sim simulate 746 10
TIDAK BISA DISIMULASIKAN.
- Tidak bisa mensimulasikan sisi buy: tidak ada offer jual di pair ini. Coba pair 643 (fusd/zano), satu-satunya buku dua sisi saat ini.
```

## Aturan kejujuran

Aturan ini mengikat tool, README ini, dan report HTML:

1. Jangan pernah mengarang fee, timeout, atau tanggal kedaluwarsa
   offer. Yang tidak terverifikasi tampil sebagai "tidak
   terverifikasi" atau "unknown".
2. Rate pair selalu dilabeli "last-trade", bukan "harga pasar".
   Rate pair 643 tidak bergerak sejak 6 Des 2026.
3. Best ask/bid tidak disajikan sebagai harga yang bisa dieksekusi
   tanpa menyebut min_apply dan status instant/manual.
4. Alamat wallet maker tidak pernah tampil di receipt, report, atau
   history. Hanya alias.
5. Bila API gagal atau berubah bentuk, tool gagal jujur DEGRADED
   (exit 1), tanpa data basi sebagai segar.
6. Bila buku satu sisi atau kosong, jawab itu dengan jelas dan
   tawarkan pair lain (khususnya 643).
7. Setiap receipt membawa peringatan: "Quote indikatif. Eksekusi
   butuh maker apply juga; tidak ada jaminan fill."

## Cara membaca buku Trade

- **Crossed book.** Best bid bisa berdiri DI ATAS best ask. Ini
  bukan bug data: eksekusi butuh maker dan taker sama-sama apply
  (mutual-apply), jadi order yang bersilangan tetap berdiri. Blog
  Zano MCP memberi contoh buku pair 643 yang juga crossed.
- **Min per apply.** Sebagian offer punya jumlah minimum per apply.
  Bila sisa yang diambil di bawah minimum itu, offer dilewati.
  Inilah yang membuat best ask jadi fatamorgana pada ukuran kecil.
- **Instant vs manual.** Offer instant punya counterparty otomatis
  yang apply dengan segera. Offer manual butuh maker online dan
  apply; bisa tidak pernah terjadi. Pada 8 Des 2026, 0 dari 42
  order pair 643 adalah instant.
- **Staleness.** Offer Trade tidak punya tanggal kedaluwarsa. Yang
  ada hanya umur: segar di bawah 24 jam, basi di atas 24 jam,
  sangat basi di atas 7 hari. Buku Trade berubah dalam hitungan
  hari, bukan menit: ronde probe 14 menit tidak mengubah satu field
  pun.
- **Fee.** Tidak ada coordinator fee yang terdokumentasi atau
  teramati di docs Trade, docs Ionic Swaps, API, atau frontend
  Trade. Satu-satunya biaya yang bisa dikutip adalah network fee
  flat 0,01 ZANO per transaksi ionic swap, yang dibakar 100%.

## Data dan API

Base URL: `https://api.trade.zano.org` (POST JSON, tanpa auth).
Endpoint yang dipakai:

- `/api/dex/get-pairs-pages-amount` (total halaman pair, 6 per halaman)
- `/api/dex/get-pairs-page` (daftar pair; server MENGABAIKAN
  sortOption, urutan selalu id naik, jadi sort dilakukan client-side)
- `/api/dex/get-pair` (detail satu pair)
- `/api/orders/get-page` (semua order aktif satu pair dalam satu call)

API ini tidak terdokumentasi (tidak ada `/api/docs` atau OpenAPI
spec, keduanya 404). Transport dari VM ini rapuh (putus di tengah
respons, sesekali 403 lewat urllib sementara curl menjawab normal),
jadi tool memanggil curl sebagai subprocess dengan retry 8x dan
backoff sampai 16 detik, mengikuti pola alias-radar.

Pair 643 (fusd/zano) adalah satu-satunya buku dua sisi pada
8 Des 2026: 36 buy, 6 sell, volume 24j 0. Pair whitelisted lain
satu sisi atau kosong. Pair 746 (daix/zano) dan 747 (ethx/zano)
kosong.

## File

- `src/zano_ionic_swap_simulator/fetch.py`: curl + retry, resolusi pair
- `src/zano_ionic_swap_simulator/simulate.py`: fill-walk, analisis buku, receipt
- `src/zano_ionic_swap_simulator/report.py`: generator `data/report.html`
- `src/zano_ionic_swap_simulator/cli.py`: perintah CLI
- `tests/test_ionic_swap_simulator.py`: 53 unit test (tanpa jaringan)
- `tests/fixtures/`: snapshot live pair 643 ronde 1, 8 Des 2026
- `data/history.jsonl`: riwayat simulasi (JSONL lokal)
- `data/report.html`: laporan statis (kotak simulasi client-side,
  ladder, tabel demo, cara membaca buku Trade)

## Batasan

- API Trade tidak terdokumentasi dan bisa berubah (Trade API v2
  sedang dibangun menurut Monthly Update 24). Tool mem-pin bentuk
  respons yang diharapkan dan gagal jujur bila bentuk itu berubah.
- Buku sangat tipis dan basi: hanya 1 pair dua sisi, semua volume
  24j 0, rate basi berhari-hari, 0 offer instant pada 8 Des 2026.
  Tool menjadikan ini fitur (simulator yang jujur soal buku tipis),
  bukan kelemahan yang ditutupi.
- Satu swap dihitung dengan satu network fee 0,01 ZANO. Bila suatu
  hari Trade mengenakan fee, tool harus diverifikasi ulang sebelum
  menampilkan angka itu.

## Lisensi

MIT. Lihat `LICENSE`.
