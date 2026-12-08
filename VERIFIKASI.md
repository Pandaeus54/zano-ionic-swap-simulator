# VERIFIKASI: Zano Ionic Swap Simulator v0.1.0

- Tanggal: 8 Desember 2026
- Workdir: `~/workspace/zano-quest/zano-ionic-swap-simulator/`
- Spike acuan: `~/workspace/zano-quest/ionic-swap-simulator-spike/SPIKE-RESULT.md`
  (verdict GO-CONDITIONAL, 9 kondisi bagian 10, desain bagian 9)

## 1. Unit test: 53/53 lolos

```bash
cd ~/workspace/zano-quest/zano-ionic-swap-simulator
PYTHONPATH=src python3 -m unittest discover -s tests
# Ran 53 tests in 0.140s - OK
```

Test tidak menyentuh jaringan: semua data live berasal dari fixture
snapshot pair 643 ronde 1 (8 Des 2026, 42 order) di `tests/fixtures/`.
Cakupan:

- Fill-walk: demo A (beli 100), B (jual 100), C (beli 300) dengan
  angka persis spike; batas min_apply (take sama dengan minimum
  boleh, di bawah minimum dilewati); buku tidak cukup dalam
  (unfilled tercatat).
- Buku: deteksi crossed (-76,53%), best ask/bid, depth total,
  instant 0/0, umur tertua 411,2 jam, spread normal sintetis,
  buku kosong (746), buku satu sisi (179).
- Staleness: ambang 24 jam / 7 hari; peringatan basi pada demo A,
  sangat basi pada demo C, peringatan 0 instant.
- Receipt: semua key hadir; tidak ada alamat wallet maker di teks
  maupun JSON; fee 0,01 ZANO + pernyataan tidak ada fee Trade;
  determinisme snapshot (dua receipt identik).
- Resolusi pair: id, ticker tunggal, ticker ambigu `fusd/zano`
  (4 kandidat, ditolak), ticker tidak dikenal, format salah,
  case-insensitive.
- Fetch (curl dimock): sukses, retry lalu sukses, semua retry gagal
  (8x), 4xx hard fail tanpa retry, success=false hard fail, bentuk
  berubah (field `data` hilang), JSON tidak bisa di-parse lalu retry.
- CLI (fetch dimock): output `--json` valid, jumlah tidak valid
  exit 2, ticker ambigu exit 2, history roundtrip, perintah tidak
  dikenal exit 2, `pairs --whitelisted`.
- Report: demo A/B/C di HTML, tidak ada alamat, em/en dash 0,
  escape `</script>` (embedded JSON tidak mengandung `</` mentah),
  matematika JS diuji lewat Node dan sama dengan Python pada demo
  A/B/C (total 41,571589 / 33,642792 / 86,439856).

Dua kegagalan saat penulisan test diperbaiki dan dicatat di sini
agar tidak terulang: (1) `mock.patch.object` dipanggil dengan
string target (harus `mock.patch`); (2) ekspektasi staleness demo A
salah: leg demo A tertua 141,6 jam (peringatan 24 jam), offer
411 jam justru dilewati min_apply; peringatan 7 hari baru muncul
pada demo C. Keduanya kesalahan test, bukan cacat kode.

## 2. Ronde live 1: simulate beli 100 (pair 643)

```bash
.venv/bin/swap-sim simulate 643 100
# quote 2026-12-08T06:39:46Z (13:39:46 WIB)
# last rate 0.413546 (last-trade, basi sejak 2026-12-08T06:35:21Z)
# CROSSED, best bid 0.6 di atas best ask 0.2679, spread -76.53%
# buku: 6 ask (depth 1569.3959), 36 bid (depth 577.6002), 0 instant
# fill 4 leg, 1 dilewati min_apply (#3679508 @ 0.2679)
# total biaya 41.571589 ZANO | efektif 0.415716 | +55.18% vs best ask
# +0.52% vs last rate | depth share 6.37%
```

Sama persis dengan demo A spike (biaya, efektif, impact, depth,
jumlah leg, offer yang dilewati). Buku tidak berubah sejak spike:
42 order, best ask/bid sama, offer tertua 411,5 jam (411,2 jam
pada spike, selisih wajar 20 menit).

## 3. Ronde live 2: simulate jual 100 dan beli 300 (pair 643)

```bash
.venv/bin/swap-sim simulate 643 100 --side sell
# 30 leg | total diterima 33.642792 ZANO | efektif 0.336428
# -43.93% vs best bid | depth share 17.31%

.venv/bin/swap-sim simulate 643 300
# 3 leg | total biaya 86.439856 ZANO | efektif 0.288133
# +7.55% vs best ask | vs last rate -30.33%
```

Keduanya sama persis dengan demo B dan C spike.

## 4. Ronde live 3: buku kosong, ticker ambigu, exit code

```bash
.venv/bin/swap-sim simulate 746 10
# TIDAK BISA DISIMULASIKAN. Tidak ada offer jual di pair ini.
# Coba pair 643 (fusd/zano). Exit 0 (jawaban valid, bukan gagal).

.venv/bin/swap-sim simulate fusd/zano 100
# ERROR: 'fusd/zano' matches 4 pairs (ticker collision); use a pair id.
# Candidates: 643, 709, 805, 886 (dengan asset id masing-masing).
# Exit 2.

.venv/bin/swap-sim simulate 643 abc
# ERROR: amount must be a number. Exit 2.
```

## 5. Ronde live 4: pairs, book, history, report

```bash
.venv/bin/swap-sim pairs --whitelisted
# 9 pair (lihat penyimpangan di bagian 6), 643: 42 order, rate 0.413546

.venv/bin/swap-sim book 643
# CROSSED, 6 ask / 36 bid, ladder lengkap dengan umur, alias, manual

.venv/bin/swap-sim history
# 6 entri: beli 100 (41.571589) 2x, jual 100 (33.642792), beli 300
# (86.439856), beli 10 daix/zano 2x TIDAK BISA (buku kosong)

.venv/bin/swap-sim report
# report written: data/report.html (25.121 byte)
# grep 'Zx' data/report.html: 0 (tidak ada alamat wallet)
```

Report HTML diuji lewat test Node (bagian 1): matematika JS sama
dengan CLI pada demo A/B/C.

## 6. Penyimpangan dari spike

1. **`pairs --whitelisted` mengembalikan 9 pair, bukan 6.**
   Spike (bagian 5) mencatat 6 pair whitelisted dari halaman 1.
   Tool ini memaginasi semua halaman, dan halaman 2 kini berisi
   3 pair baru: 773 bchx/zano, 774 solx/zano, 775 tonx/zano
   (semuanya 0 order, volume 0). Kemungkinan pair baru di-whitelist
   antara spike (06:18-06:32 UTC) dan ronde live ini (06:40 UTC),
   atau spike hanya membaca halaman 1. Perilaku tool sudah benar
   (paginasi penuh); pasangan 643 dan buku-nya tidak berubah.
   Bukan cacat, dicatat sebagai observasi live.
2. **Fee di receipt ditulis "0,01 ZANO" dengan koma desimal**
   (format Indonesia), mengikuti gaya dokumen EC sebelumnya.
   JSON memakai angka 0.01.
3. **`pairs` tanpa filter tidak mengambil order count.**
   Mengambil order count untuk ~906 pair butuh ~906 call; tool
   hanya mengambil count bila hasil 20 pair atau kurang, dan
   menjelaskannya di output. Perintah `pairs --whitelisted` dan
   `pairs --search` selalu menampilkan count.
4. **Simulasi pada buku kosong mengembalikan exit 0**, bukan 1:
   "tidak bisa disimulasikan" adalah jawaban yang benar, bukan
   kegagalan. DEGRADED (exit 1) hanya untuk API yang tidak menjawab
   atau berubah bentuk.

## 7. Sembilan kondisi verdict: dipatuhi

1. Fill-walk menghormati min_per_apply_amount (demo A, test batas).
2. Crossed book dideteksi dan dilaporkan (bukan spread biasa).
3. Fee hanya 0,01 ZANO + pernyataan tidak ada fee Trade.
4. Expiry diganti umur + ambang 24 jam / 7 hari + timestamp quote.
5. Label instant vs manual per leg; peringatan bila 0 instant.
6. Identifikasi pair lewat id/asset id; ticker ambigu ditolak.
7. Retry curl 8x + backoff sampai 16 detik; gagal jujur DEGRADED.
8. Alamat maker tidak masuk receipt, report, atau history.
9. Demo dan test memakai pair 643 + kasus buku kosong/satu sisi.

## 8. Cek em/en dash

```bash
python3 -c "import glob; print([(f, open(f, encoding='utf-8').read().count('\u2014'), open(f, encoding='utf-8').read().count('\u2013')) for f in glob.glob('src/**/*.py', recursive=True) + glob.glob('*.md') + glob.glob('tests/*.py')])"
# semua 0 / 0
```

## 10. Perbaikan setelah recheck konten creator (8 Des 2026, 13:44 WIB)

Recheck independen: PASS tanpa blocker, 2 temuan non-blocker.
Keduanya diperbaiki parent dan diverifikasi ulang:

1. README bagian "Batasan": bullet nyasar tentang klasifikasi tipe
   transaksi (sisa tempelan tool lain) DIHAPUS. Tool ini tidak
   mengklasifikasikan tipe transaksi.
2. Buku kosong/satu sisi: status spread yang tadinya "spread normal
   (best ask -, best bid -, spread 0.00%)" diganti "tidak ada spread
   (buku tidak punya kedua sisi)" di `simulate.py` (receipt) dan
   `cli.py` (`book`). Diverifikasi live: `book 746` dan
   `simulate 746 10` kini menampilkan kalimat baru.

Setelah perbaikan: test 53/53 tetap lolos, em/en dash 0.

- README.md, VERIFIKASI.md, CHANGELOG.md, LICENSE (MIT, baris SPDX),
  pyproject.toml, .gitignore
- src/zano_ionic_swap_simulator/__init__.py, __main__.py, cli.py,
  fetch.py, simulate.py, report.py
- tests/test_ionic_swap_simulator.py (53 test), tests/fixtures/
  (orders-643, pair-643, pairs-search-fusd, orders-746, orders-747,
  orders-179, orders-745, orders-748, pairs-page1-whitelisted)
- data/history.jsonl (6 entri live), data/report.html (25.121 byte)
