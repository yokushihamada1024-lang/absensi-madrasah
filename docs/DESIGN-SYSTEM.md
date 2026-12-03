# Design System — Absensi Madrasah

Pegangan tampilan untuk **PWA Guru** (`web/teacher`) dan **Admin Web** (`web/admin`).
Halaman atau fitur baru **wajib** memakai token dan komponen di sini. Jangan menulis warna hex, bayangan, atau radius baru di CSS halaman.

- Sumber kebenaran kode: `web/shared/base.css` (token + komponen bersama), `web/admin/styles.css` (back-office + mode malam), `web/teacher/styles.css` (kiosk).
- Helper JS: `web/shared/fx.js` (`act`, `icon`, `bars`, `loadingBlock`, `busy`, `khatam`, `moneyInput`, `countUp`, `enter`) dan `web/shared/format.js` (`el`, `clear`).
- Setelah mengubah `web/shared/`, jalankan `python -m scripts.build_web`. Langkah ini menyalin `shared/` ke `web/teacher/shared` dan `web/admin/shared`. Dev server hanya menyalin saat start.

## 1. Asal referensi

Desain diambil dari tiga arsip referensi di `design-reference/`. Folder ini hanya ada lokal: sekitar 240 MB, tidak di-commit, dan diabaikan git.

| Arsip | Yang diambil | Dipakai di |
|---|---|---|
| `2m-sembako-pos.rar` | Pola back-office: sidebar terang, item aktif = latar tipis + bilah kiri, tabel padat, kartu statistik ber-ikon, tombol aksi pill dengan lingkaran ikon | Admin |
| `web2m-kiosk.rar` | Pola kiosk/sentuh: tombol & input besar (≥48px), chip bulat dengan tanda centang, hero berwarna dengan CTA besar, kartu lembut | PWA Guru |
| `web2-asett.rar` | Referensi pembanding (tidak diambil pola khusus) | — |

Palet referensi **tidak** dipakai. Palet proyek adalah **teal tua + terakota** (dipilih pemilik proyek, Desember 2026).

## 2. Prinsip

1. **Teal = aksi & navigasi, terakota = aksen hangat.** Terakota hanya untuk badge, rona glow, dan sorotan kecil. Jangan pakai terakota untuk tombol utama.
2. **Hijau, kuning, dan merah hanya untuk status** (`--ok`, `--warn`, `--err`). Warna merek bukan salah satunya, jadi tidak pernah bentrok.
3. **Latar pasir** (`--canvas`) dengan kartu putih, bukan latar putih polos.
4. **Gerak hanya menjawab aksi pengguna:** tekan, buka, simpan, ditambah satu momen sukses. Satu-satunya gerak ambient adalah halo di tombol Scan. `prefers-reduced-motion` dihormati.
5. **Loading memakai loader bars (gelombang), tanpa skeleton.** Keputusan pemilik proyek. Kelas `.skel` masih ada di CSS tapi jangan dipakai.
6. **Glow terakota harus tipis** (alpha ≤ .32). Kalau lebih tebal, warnanya jadi cokelat keruh di atas teal.
7. Sasaran sentuh minimal **48px** di PWA Guru dan minimal **34px** di Admin.

## 3. Token

Semua token ada di `:root` di `web/shared/base.css`.

### Warna — terang

| Token | Nilai | Pakai untuk |
|---|---|---|
| `--brand` | `#0e5e6f` | Tombol utama, link, ikon aktif |
| `--brand-600` | `#0b4d5b` | Hover tombol utama, `theme-color`, latar hero |
| `--brand-700` | `#093f4a` | Teks di atas `--brand-50`, hover link |
| `--brand-100` | `#d3e8ec` | Seleksi teks, garis aksen tipis |
| `--brand-50` | `#eaf4f6` | Latar item aktif, chip terpilih, pill info |
| `--accent` | `#c8553d` | Badge hitungan (mis. Susulan), aksen kecil |
| `--accent-600` | `#a9432e` | Hover aksen |
| `--accent-300` | `#eca592` | Garis halo Scan, logo di layar boot |
| `--accent-50` | `#fbede8` | Latar aksen lembut |
| `--ink` | `#16282d` | Angka besar, permukaan gelap |
| `--canvas` | `#f6f3ee` | Latar halaman (pasir) |
| `--surface` / `--surface-2` | `#ffffff` / `#faf8f4` | Kartu / panel sekunder, stat |
| `--text` / `--muted` / `--faint` | `#1b2b30` / `#5f6b6c` / `#8b9493` | Teks utama / sekunder / paling redup |
| `--line` / `--line-strong` | `#e8e2d8` / `#d6cec0` | Garis pemisah / tepi input & chip |
| `--hover-row` | `#f8f5ef` | Hover baris tabel |
| `--on-brand` | `#ffffff` | Teks di atas `--brand` |
| `--ok` `--ok-soft` `--ok-line` | `#1d7a4a` `#e4f3ea` `#bfe2cd` | Hadir, sukses, disetujui |
| `--warn` `--warn-soft` `--warn-line` | `#9a5b00` `#fff1d6` `#f1d79f` | Telat, menunggu |
| `--err` `--err-soft` `--err-line` | `#b42318` `#fdeceb` `#f5c6c1` | Gagal, tolak, hapus |

### Warna — mode malam (hanya Admin)

`web/admin/theme.js` memasang `data-theme="dark|light"` di `<html>`. Pilihannya Otomatis / Terang / Gelap, dan disimpan di localStorage dengan kunci `admin-theme`. Token gelap ada di `:root[data-theme="dark"]` di `web/admin/styles.css`, dengan nilai seperti: `--brand #4fb3c4`, `--accent #e57a62`, `--canvas #0c1a1e`, `--surface #12252a`, `--text #e3ecee`.

PWA Guru **hanya mode terang**.

Aturan untuk mode malam:
- Selalu pakai token. Warna yang di-hardcode tidak ikut berubah.
- Pengecualian yang disengaja ada pada permukaan yang **selalu gelap**: layar boot, hero, panel login, dan banner. Bagian ini memakai hex tetap: `#093f4a`, `#0b4d5b`, glow `rgba(200,85,61,.22–.32)`, dan `#eca592`. Alasannya, `--brand-700` berubah menjadi terang di mode malam.

### Tipografi

- Font: **Plus Jakarta Sans** (variable 200–800), di-host sendiri di `web/shared/fonts/` (lisensi OFL, tercatat di `web/VENDOR.md`). CSP `font-src 'self'` melarang CDN font.
- Judul `h1` memakai berat 800 dengan `letter-spacing: -0.02em` sampai `-0.03em`. `h2`/`h3` memakai berat 700.
- Ukuran dasar: Admin 15px, Guru 16px.
- Angka (uang, jam, hitungan) memakai `font-variant-numeric: tabular-nums` (kelas `.num`).

### Radius, bayangan, gerak

| Token | Nilai |
|---|---|
| `--r-xs` `--r-sm` `--r-md` `--r-lg` `--r-xl` | 8 / 12 / 14 / 20 / 28px. Kontrol < kartu < panel hero |
| `--shadow-1` / `--shadow-2` / `--shadow-3` | Kartu diam / melayang (toast, banner) / dialog. Warna dari `--shadow-rgb` |
| `--ring` | Fokus keyboard (`:focus-visible`) |
| `--ease-out`, `--ease-spring` | Kurva gerak standar / pantul kecil |
| `--dur-1` `--dur-2` `--dur-3` | 120 / 200 / 340ms |

## 4. Komponen

### Tombol

| Kelas / helper | Bentuk | Kapan |
|---|---|---|
| `.btn` | Persegi bulat, teal | Aksi utama form (Simpan, Masuk) |
| `.btn-ghost` | Putih bertepi | Aksi sekunder |
| `.btn-danger` | Merah | Aksi merusak di dialog konfirmasi |
| `.btn-link` | Teks | Navigasi ringan ("‹ Beranda") |
| `.btn-sm` / `.btn-lg` / `.btn-xl` (Guru) | Ukuran | — |
| `act(icon, label, {variant, size})` → `.btn-act` | Pill dengan lingkaran ikon di kiri | Aksi per-item: tabel, kartu, toolbar |

Varian `act`:
- `primary`: teal, untuk aksi positif utama, mis. Setujui.
- `soft` (default): abu.
- `danger`: merah lembut, mis. Tolak atau Void.
- `ok`: hijau lembut.
- `ghost`: transparan.

Ukuran: `sm` (34px, untuk tabel), default (40px), `lg` (48px).

**`act` di dalam sel tabel** diatur khusus di `web/admin/styles.css`:
- Tombol berjajar tanpa wrap, dengan lebar minimum 120px sehingga pasangan berlabel pendek sama lebar.
- Label diletakkan **tepat di tengah tombol**, sedangkan ikon tetap di kiri.
- Tidak ada bayangan hover, karena bayangan akan terpotong tepi tabel.
- Saat hover, ikon hanya membesar (`scale(1.08)`), tanpa berputar.

Pakai `busy(btn, true)` saat menunggu API. Fungsi ini menampilkan bars di dalam tombol dan menonaktifkannya.

### Status & pesan

- `.pill` + `-ok` / `-late` / `-err` / `-info` / `-open` / `-idle`: status satu kata di tabel dan kartu.
- `.alert` + `-ok` / `-warn` / `-err`: pesan di atas konten (mis. "1 pengajuan menunggu keputusan Anda").
- `.toast`: hasil aksi singkat. Admin menampilkannya di kanan bawah.
- `.banner-offline`: bilah merah di atas.
- `.banner-slow` ("Server sedang bangun"): **pill melayang di bawah tengah** dengan `pointer-events: none`, supaya tidak menggeser atau menutupi konten.
- `.nav-badge`: hitungan terakota di menu sidebar.

### Loading

- `.boot`: layar pembuka teal gelap dengan logo khatam (#eca592) dan bars. Ditutup oleh `dismissBoot()`.
- `loadingBlock("Memuat…")` → `.loading`: bars teal dengan teks, di tengah area konten.
- `bars()`: loader gelombang kecil, untuk inline atau di dalam tombol.
- **Tanpa skeleton.**

### Form

- Input dan select setinggi 52px di Guru, lebih ringkas di Admin. Fokus ditandai dengan `--ring`.
- `moneyInput()`: Rupiah dengan pemisah ribuan otomatis.
- `.switch`: toggle on/off.
- `.chip` (Guru): pilihan besar 2 kolom dengan tanda centang. State dipegang lewat `aria-pressed`.

### Admin (back-office)

- **Sidebar terang** (`.nav`): item aktif memakai latar `--brand-50` dan bilah kiri `inset 3px 0 0 var(--brand)`. `.nav-foot` berisi avatar, pemilih tema (`.theme-switch`), dan tombol Keluar.
- **Halaman**: `h1` + `p.muted` deskripsi → `.tabs` / `.toolbar` → `.card` / `.table-wrap`.
- **Tabel**: header sticky dengan huruf kecil tebal (`.76rem`), baris dengan hover `--hover-row`. Kolom aksi memakai `th.actions` / `td.actions` (rata tengah, lebar menyesuaikan isi).
- **Kartu stat** (`.stat`, `.stat-ico`, `.tone-*`) dan **ringkasan** (`.summary`, `.sum-main` teal dengan glow).

### Guru (kiosk)

- Satu kolom, maksimal 560px, dengan dukungan safe-area.
- **Hero** teal (`#0b4d5b`) dengan glow putih di kiri atas dan rona terakota tipis di kanan bawah. Sudut bawahnya membulat `--r-xl`.
- **Tombol Scan** (`.scan-cta`):
  - Bintang khatam berwarna krem (`#f3ebdf` / `#fffdf9`) dengan ikon teal.
  - Halo garis tipis `#eca592` berputar pelan (60 detik).
  - Krem dipilih supaya tidak bentrok dengan hero teal.
- `.card`, `.timeline`, `.stats`, `.date-chip`, `.save-bar` (bilah simpan sticky di bawah), `.receipt` / `.badge` (momen sukses).

### Ikon

`icon(name)` dari `fx.js` menghasilkan SVG garis 24×24 dengan `stroke: currentColor` dan stroke-width 1.8. Untuk ikon baru, tambahkan path ke objek `ICONS` di `fx.js` dengan gaya garis yang sama. Jangan memakai font ikon atau library eksternal.

## 5. Batasan teknis (dijaga test)

- **CSP**: `style-src 'self'`, `script-src 'self'`, `font-src 'self'`. Artinya tidak boleh ada `<style>` atau `<script>` inline, atribut `style="…"` di HTML, atau CDN.
- **DOM dibangun dengan `el()`**. `innerHTML` dilarang.
- Aset baru (font, library) dicatat di `web/VENDOR.md` beserta hash-nya.
- Bila daftar file shell PWA berubah, naikkan versi cache service worker (`web/teacher/sw.js`, saat ini `absensi-guru-shell-v6`).

## 6. Checklist halaman atau fitur baru

- [ ] Warna, bayangan, dan radius hanya memakai token. Cek tampilannya di mode malam Admin.
- [ ] Aksi per-item memakai `act()`, aksi form memakai `.btn`.
- [ ] Status memakai `.pill-*`, pesan memakai `.alert-*` atau toast.
- [ ] Loading memakai `loadingBlock` / `bars` / `busy`, tanpa skeleton.
- [ ] Sasaran sentuh minimal 48px di Guru. Fokus keyboard terlihat (`--ring`).
- [ ] Tidak ada inline style atau script. DOM dibangun dengan `el()`.
- [ ] Bila mengubah `web/shared/`, jalankan `python -m scripts.build_web`. Lalu jalankan `pytest`.
