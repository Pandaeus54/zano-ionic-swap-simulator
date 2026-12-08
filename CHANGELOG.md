# Changelog

## 0.1.0 - 8 Desember 2026

- Rilis pertama: Zano Ionic Swap Simulator (EC #5).
- Perintah `simulate <pair> <amount> [--side buy|sell] [--json]
  [--report]`, `pairs [--whitelisted] [--search TEXT]`,
  `book <pair>`, `history`, `report`.
- Fill-walk menghormati min_per_apply_amount, dengan offer yang
  dilewati tercatat beserta alasannya.
- Deteksi crossed book, label instant vs manual per leg, ambang
  staleness 24 jam / 7 hari, peringatan eksekusi di setiap receipt.
- Fee hanya network fee flat 0,01 ZANO + pernyataan tidak ada fee
  Trade yang ditemukan di sumber publik.
- Resolusi pair lewat id atau ticker; ticker ambigu ditolak dengan
  daftar kandidat (4x `fusd`, 2x `fusdt`).
- Transport curl subprocess + retry 8x, backoff sampai 16 detik;
  gagal jujur DEGRADED (exit 1).
- Report HTML statis dengan simulator client-side (matematika JS
  diuji sama dengan CLI lewat Node).
- 53 unit test, tanpa jaringan, fixture snapshot live pair 643
  ronde 1 (8 Des 2026). Demo A/B/C reproduksi persis angka spike:
  beli 100 = 41,571589 ZANO, jual 100 = 33,642792 ZANO,
  beli 300 = 86,439856 ZANO.
