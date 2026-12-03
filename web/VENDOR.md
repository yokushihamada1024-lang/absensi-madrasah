# Library pihak ketiga (di-vendor, tidak dimuat dari CDN)

| Library | Versi | Lisensi | Lokasi | Sumber | SHA-256 |
|---|---|---|---|---|---|
| qr-scanner (Nimiq) | 1.4.2 | MIT | `web/teacher/vendor/qr-scanner/` (`qr-scanner.min.js`, `qr-scanner-worker.min.js`, `LICENSE`) | npm `qr-scanner@1.4.2` | `0564e4cf…5484` (main), `f4d8445f…0d14` (worker) |
| Leaflet | 1.9.4 | BSD-2-Clause | `web/admin/vendor/leaflet/` (`leaflet.js`, `leaflet.css`, `images/`, `LICENSE`) | npm `leaflet@1.9.4` | `db49d009…641a` |
| Plus Jakarta Sans (variable, wght 200–800) | 5.3.0 | SIL OFL 1.1 | `web/shared/fonts/` (`jakarta-latin.woff2`, `jakarta-latin-ext.woff2`, `OFL.txt`) | npm `@fontsource-variable/plus-jakarta-sans@5.3.0` (`files/*-wght-normal.woff2`) | `153fc85b…5e79` (latin), `38e3b8fd…703f` (latin-ext) |

Catatan:
- PWA guru memakai `BarcodeDetector` bawaan browser bila tersedia (Android Chrome); `qr-scanner` hanya dipakai sebagai decoder cadangan (mis. iPhone Safari). Worker qr-scanner dibuat dari blob URL, sehingga CSP PWA memuat `worker-src blob:`.
- Tile peta admin diambil dari `https://tile.openstreetmap.org` (gambar saja) dengan atribusi "© OpenStreetMap contributors".
- Untuk memperbarui: `npm pack <paket>@<versi>`, ekstrak, salin file yang sama, perbarui tabel ini.
