# BLUEPRINT — Manajemen Kelas, Murid, Tahfidz & Raport

Status: **dibangun (tahap 1–6), belum di-commit** · disusun 2026-12-03 dari diskusi dengan pemilik.
Semua keputusan di dokumen ini **sudah dikonfirmasi pemilik** (2026-12-03). Penanda "(default, dikonfirmasi)" = usulan default yang diterima pemilik tanpa perubahan.

---

## 1. Ringkasan

App sekarang hanya mencatat **kehadiran guru** (QR + geofence) dan penggajian. Ekspansi ini menambah:

1. **Murid** per kelas, dengan **level tahfidz** 1–15 sebagai status.
2. **Pendataan per sesi** oleh guru kelas: absensi murid + isian modul. Modul ditentukan oleh **(kelas, sesi)**.
3. **Modul Tahfidz** dengan logika khusus: ziyadah, minimal baris per level, auto-Maqbul & konversi, PR murajaah, mode Tajwid & Tahsin, ujian akhir bulan, kenaikan level.
4. **Modul umum** (kelas non-tahfidz): kolom isian yang disusun admin dari template.
5. **Dashboard pemantauan** — guru (desktop & HP) untuk kelasnya, admin untuk semua kelas: ranking per nilai (ujian, ziyadah, murajaah), level.
6. **Raport bulanan otomatis** (PDF per murid, ZIP per kelas) dengan alur draft → final, mirip penggajian.

Yang **tidak** berubah: arsitektur (FastAPI satu-satunya penulis data, Supabase Postgres schema `absensi` + RLS tanpa policy, 2 static site vanilla JS, Render 1 instance), absensi guru, penggajian.

---

## 2. Konsep & istilah

| Istilah | Arti |
|---|---|
| **Kelas** | Tabel `kelas` yang sudah ada. Ditambah **1 guru kelas** (`guru_user_id`). |
| **Sesi** | `session_defs` yang sudah ada (kode + jam). Di madrasah ini sesi Tahfidz hanya **1 kali sehari**. |
| **Jadwal modul** | Pemetaan `(kelas, kode sesi) → modul`. Contoh: kelas A sesi `S1` = Tahfidz, sesi `S2` = modul "Fiqih". |
| **Pertemuan kelas** | Satu baris per `(kelas, tanggal, kode sesi)` — wadah semua isian sesi itu. |
| **Mode pertemuan Tahfidz** | `setoran` (default) atau `tajwid` (Tajwid & Tahsin). Dipilih guru per pertemuan. |
| **Predikat** | Mumtaz / Jayyid / Maqbul / Rasib. |

### Konversi nilai (berlaku untuk semua kelas)

| Predikat | Bobot (untuk rata-rata) | Batas angka → predikat |
|---|---|---|
| Mumtaz | 90 | ≥ 90 |
| Jayyid | 80 | ≥ 80 |
| Maqbul | 70 | ≥ 70 |
| Rasib | 50 | < 70 |

Rata-rata dibulatkan 2 desimal, lalu dipetakan ke predikat dengan batas di atas.

---

## 3. Aturan modul Tahfidz

### 3.1 Isian per murid — mode Setoran

Di pertemuan mode Setoran, **tiap murid** punya jenis setoran yang dipilih guru (dikonfirmasi: per murid, bukan per kelas):

- **Ziyadah** (default) — hafalan baru.
- **Setoran ulang** — murid menyetor ulang hafalan lama; bagian ziyadah **diganti** "setoran murajaah", dan **nilainya masuk ke murajaah**, bukan ziyadah.

| Kolom | Ziyadah | Setoran ulang | Validasi |
|---|---|---|---|
| Kehadiran | Hadir / Sakit / Izin / Alpa | sama | wajib |
| Rentang | dari surat X ayat a → sampai surat Y ayat b (boleh lintas surat, boleh mundur seperti Juz 30) | sama (hafalan lama yang disetor ulang) | surat ∈ 114 surat, ayat ≤ jumlah ayat |
| Jumlah | **lembar · halaman · baris** | **juz · lembar · halaman · baris** | lihat §3.1.1 |
| Nilai | nilai ziyadah (Mumtaz–Rasib) | nilai setoran ulang (Mumtaz–Rasib) → **masuk murajaah** | wajib bila ada setoran |
| PR murajaah | PR1–3 **terisi otomatis** dari tugas sebelumnya; tiap PR punya jumlah **juz · lembar · halaman · baris** | sama | — |
| Nilai PR murajaah | **1 nilai gabungan** untuk PR1–3 | sama | opsional bila tidak ada PR |
| Tugas murajaah berikutnya | PR1–3 untuk pertemuan setoran berikutnya, teks bebas (mis. "An-Naba 1–20") (default, dikonfirmasi) | sama | — |
| Catatan | teks bebas | sama | — |

Murid yang tidak hadir hanya berisi kehadiran.

**Setoran ulang tidak terkena aturan minimal baris**: tidak ada auto-Maqbul, dan untuk murid itu pertemuan tersebut **dilewati** dalam aturan "besok" (§3.3), sama seperti pertemuan tajwid (dikonfirmasi).

#### 3.1.1 Takaran: juz · lembar · halaman · baris

Patokan mushaf: **15 baris = 1 halaman**, **2 halaman = 1 lembar**, **10 lembar = 1 juz**. Jadi 1 halaman = 15 baris, 1 lembar = 30 baris, 1 juz = 300 baris.

| Isian | Kolom & batas |
|---|---|
| Ziyadah | lembar (≥ 0, **tanpa batas**, tidak ada kolom juz) · halaman 0–1 · baris 0–14 |
| PR murajaah (per PR) & setoran ulang | juz (≥ 0) · lembar 0–9 · halaman 0–1 · baris 0–14 |

- Sistem menghitung **total baris** = juz×300 + lembar×30 + halaman×15 + baris. Contoh: 1 lembar 1 halaman 4 baris = 30 + 15 + 4 = **49 baris**.
- Untuk ziyadah, **total baris** inilah yang dibandingkan dengan minimal baris per level (§3.3).
- Database menyimpan total baris; tampilan selalu dipecah kembali ke juz/lembar/halaman/baris.
- Input di luar batas ditolak (mis. baris 15 → "isi 1 halaman 0 baris").
- Jumlah tidak dihitung otomatis dari ayat karena bergantung mushaf yang dipakai.

### 3.2 Mode Tajwid & Tahsin

- Isian: **absensi murid** + **2 catatan untuk sekelas**: materi tajwid & materi tahsin. **Tanpa nilai.**
- Tidak dihitung sebagai pertemuan setoran: tidak ada cek minimal baris, tidak ada auto-Maqbul, **dilewati** dalam aturan "besok".
- PR murajaah yang aktif **pindah** ke pertemuan setoran berikutnya.
- Kehadiran tetap dihitung untuk syarat naik level.
- Catatan masuk raport bagian "Materi tajwid & tahsin bulan ini" (sama untuk semua murid sekelas).

### 3.3 Minimal baris, auto-Maqbul, dan konversi

- **Minimal baris per pertemuan setoran = nomor level murid** (level 4 → 4 baris). Level yang dipakai = level murid saat pertemuan itu (disimpan sebagai `level_snapshot`).
- "Besok" = **pertemuan setoran berikutnya di kelas itu di mana murid tersebut menyetor ziyadah** (Jumat → Senin dihitung besok; pertemuan tajwid dan pertemuan saat murid itu setoran ulang dilewati). Murid yang **tidak hadir** di pertemuan setoran berikutnya tetap dihitung gagal (lihat di bawah).

Aturan untuk pertemuan ziyadah **H** dengan nilai guru `G` dan total baris `b`, minimal `m`:

1. `b ≥ m` → nilai efektif = `G`. Tidak ada kekurangan.
2. `b < m` dan `G` = Rasib → nilai efektif **Rasib**, **tidak bisa dikonversi**.
3. `b < m` dan `G` ≠ Rasib → nilai efektif **Maqbul (otomatis)**, kekurangan `d = m − b`, status *menunggu konversi*.
   - Target pertemuan setoran berikutnya **H+1** = `m' + d` (`m'` = minimal di H+1). **Kekurangan tidak menumpuk** lebih jauh.
   - Bila H+1 `b' ≥ m' + d` **dan** nilai efektif H+1 ∈ {Jayyid, Mumtaz} → nilai H **dikonversi** menjadi nilai efektif H+1.
   - Selain itu (H+1 hanya mencapai minimal, kurang lagi, Maqbul, atau Rasib) → nilai H **Maqbul final**.
   - Murid **tidak hadir** di H+1 → nilai H **Maqbul final** (dikonfirmasi).
   - H adalah pertemuan setoran terakhir bulan itu dan raport difinalisasi sebelum H+1 → H dihitung **Maqbul** (default, dikonfirmasi).

**Contoh (level 4, minimal 4):** Senin 2 baris, guru Jayyid → auto Maqbul, kurang 2, target Selasa 6.

| Selasa | Senin jadi | Selasa |
|---|---|---|
| 6 baris, Mumtaz | Mumtaz | Mumtaz |
| 6 baris, Jayyid | Jayyid | Jayyid |
| 6 baris, Maqbul | Maqbul final | Maqbul |
| 4 baris, Jayyid | Maqbul final | Jayyid |
| 3 baris, Jayyid | Maqbul final | auto Maqbul (kurang 1, target Rabu 5) |
| Senin diberi Rasib | Rasib (tetap) | — |

**Implementasi:** nilai efektif **tidak disimpan** sebagai sumber kebenaran. Yang disimpan hanya input guru (baris, nilai guru, level_snapshot); nilai efektif dihitung oleh fungsi murni `core/tahfidz.py::evaluate_setoran(rows)` atas urutan pertemuan setoran. Akibatnya koreksi data di H+1 otomatis memperbarui H. Saat raport difinalisasi, hasilnya dibekukan di snapshot.

### 3.4 PR murajaah

- Di pertemuan setoran H guru mengisi PR1–3 per murid untuk pertemuan setoran berikutnya.
- Di pertemuan setoran berikutnya, PR1–3 tampil **terisi otomatis**. Guru mengisi jumlah tiap PR (juz · lembar · halaman · baris) dan memberi 1 nilai gabungan.
- Jumlah per PR dicatat masing-masing; **di raport dijumlahkan menjadi total murajaah bulan itu** (dikonfirmasi).
- Murid tidak hadir / pertemuan berikutnya mode tajwid → PR **pindah** ke pertemuan setoran berikutnya yang dihadiri (default, dikonfirmasi).
- Bila guru mengisi PR baru padahal PR lama belum disetor, PR baru menggantikan PR lama (yang lama tercatat "tidak disetor") (default, dikonfirmasi).

### 3.5 Ujian akhir bulan (mode ujian)

Alur layar: daftar semua murid kelas → pilih murid → isi jumlah soal `n` → tiap soal isi surat & ayat awal (soal boleh pindah surat) → mulai.

Penilaian:

- Nilai awal **100**. Bobot tiap soal = **100 / n**.
- Tombol **Salah: −0,5** dan **Dikasih tahu: −1** (maksimal 3 kali per soal).
- **Dikasih tahu ke-3 → soal hancur**: potongan soal itu = **seluruh bobotnya** (100/n). Potongan salah/dikasih tahu sebelumnya di soal itu **tidak ikut dihitung**.
- Soal yang tidak hancur: potongan dibatasi maksimal sebesar bobot soal (default, dikonfirmasi).
- Nilai akhir = 100 − Σ potongan, minimum 0, dibulatkan 2 desimal → predikat.
- Kotak soal menampilkan potongan berjalan; ada tombol **Batalkan klik terakhir** untuk salah pencet.
- 1 ujian final per murid per bulan. Ujian ulang hanya bila guru/admin membuka kembali; ujian lama tetap tersimpan (tercatat di audit) (default, dikonfirmasi).

**Contoh (4 soal, bobot 25):** soal 1 = 2× salah + 1× dikasih tahu (−2); soal 2 = 1× salah lalu dikasih tahu 3× → hancur (−25); soal 3 = 1× salah (−0,5); soal 4 lancar. Nilai = 100 − 27,5 = **72,5 → Maqbul**.

### 3.6 Kenaikan level (dievaluasi akhir bulan)

Murid **naik 1 level** bila **semua** syarat terpenuhi:

1. Nilai ujian akhir bulan **≥ 80**
2. Rata-rata nilai efektif ziyadah bulan itu **≥ 80**
3. Rata-rata nilai murajaah bulan itu **≥ 80** (rumus §3.7)
4. **Alpa + Izin ≤ 2** di pertemuan Tahfidz (setoran + tajwid) bulan itu. **Sakit tidak dihitung** (default, dikonfirmasi).

Lain-lain:

- Pertemuan saat murid tidak hadir **tidak masuk** rata-rata (bukan dianggap 0) (default, dikonfirmasi).
- Murid yang sebulan penuh hanya setoran ulang tidak punya rata-rata ziyadah → syarat 2 **tidak terpenuhi** (default, dikonfirmasi).
- Tidak ada ujian → tidak naik level.
- Maksimal level 15; tidak ada turun level otomatis. Admin boleh mengubah level manual (wajib alasan, tercatat di audit) (default, dikonfirmasi).
- Level baru berlaku **saat raport bulan itu difinalisasi**; pertemuan sesudahnya memakai minimal baris level baru.

### 3.7 Rata-rata murajaah (dikonfirmasi: opsi B)

Rata-rata murajaah bulanan = **rata-rata dari dua rata-rata**:

```
rata_PR     = rata-rata bobot nilai PR murajaah (semua pertemuan setoran yang dihadiri)
rata_ulang  = rata-rata bobot nilai setoran ulang
murajaah    = (rata_PR + rata_ulang) / 2      bila keduanya ada
            = rata_PR                         bila tidak ada setoran ulang bulan itu
            = rata_ulang                      bila tidak ada nilai PR bulan itu
```

**Contoh:** 10 nilai PR rata-rata 80 + 2 setoran ulang rata-rata 90 → (80 + 90) / 2 = **85**.

Rata-rata ziyadah hanya diambil dari pertemuan jenis ziyadah.

---

## 4. Modul umum (kelas non-tahfidz)

- Admin menyusun **template** berisi kolom: `teks`, `angka`, `pilihan` (daftar opsi), `predikat` (Mumtaz–Rasib), masing-masing per murid atau per kelas, wajib/opsional.
- Template dipasang ke `(kelas, sesi)` lewat jadwal modul. Mengubah template tidak mengubah isian lama (isian menyimpan versi template).
- Kolom bertipe `predikat` dirata-rata dengan bobot 90/80/70/50 dan masuk raport.
- Bila nanti ada kelas lain dengan logika serumit Tahfidz, dibuat modul khusus baru — bukan dipaksakan lewat template.

---

## 5. Dashboard pemantauan

### 5.1 Rumus angka di dashboard

| Angka | Rumus |
|---|---|
| **Rata-rata ziyadah** | rata-rata bobot **nilai efektif** ziyadah, pertemuan setoran yang dihadiri → predikat |
| **Rata-rata murajaah** | (rata-rata nilai PR murajaah + rata-rata nilai setoran ulang) / 2, lihat §3.7 → predikat |
| **Nilai ujian** | nilai ujian akhir bulan → predikat |
| Rata-rata ujian | rata-rata nilai ujian lintas bulan (di halaman detail murid) |
| **Skor overall** (hanya untuk ranking) | 30% ujian + 30% rata-rata ziyadah + 30% rata-rata murajaah + 10% persen kehadiran |
| Kehadiran | hadir / total pertemuan Tahfidz; ditampilkan juga jumlah S/I/A |
| Status naik level | ✅ memenuhi · ⚠️ belum ujian · ❌ gagal di syarat X (disebutkan syaratnya) |

**Nilai akhir bulan = tiga nilai terpisah**: ujian, rata-rata ziyadah, rata-rata murajaah — masing-masing dengan predikatnya. **Tidak ada nilai gabungan.**

**Ranking:**
- **Overall ranking** = urut skor overall (tinggi → rendah). **Level tidak masuk bobot**: level hanya penentu akhir — bila skor overall sama persis, level tertinggi menang; bila level juga sama, peringkatnya sama (seri). Skor overall **hanya dipakai untuk urutan**, tidak tampil sebagai nilai raport — nilai akhir bulan tetap tiga nilai terpisah.
- Persen kehadiran = hadir ÷ pertemuan Tahfidz bulan itu (setoran + tajwid); pertemuan saat murid **sakit** dikeluarkan dari penyebut, sejalan dengan syarat naik level (default, dikonfirmasi).
- Murid yang belum ujian: skor overall belum dihitung, ditaruh di bawah dengan tanda "belum ujian"; sebelum ada ujian sama sekali, overall sementara memakai ziyadah 45% + murajaah 45% + kehadiran 10% (ditandai "sementara") (default, dikonfirmasi).
- 4 papan peringkat per nilai: **ujian terbaik**, **ziyadah terbaik**, **murajaah terbaik**, **level tertinggi**.
- Tabel lengkap urut bawaan overall ranking, bisa diurutkan ulang per kolom.

**Contoh:** Ahmad — ujian 91,5, ziyadah 87,0, murajaah 85,0, hadir 18/19 (94,74%) → 27,45 + 26,10 + 25,50 + 9,47 = **88,52**.

### 5.2 Guru — tampilan desktop (layar ≥ 1024 px)

Tetap di **PWA guru yang sama** (login & token sama), tetapi layoutnya responsif: di desktop muncul sidebar dan tabel lebar; di HP tetap kartu. Tidak perlu site ketiga (CORS/CSP tetap 2 origin).

```
┌─────────────┬─────────────────────────────────────────────────────────────────────────┐
│ Absen Saya  │  Kelas Tahfidz A ▾          Bulan: Desember 2026 ▾          [Mode Ujian] │
│ Kelas Saya ●│ ┌──────────┬───────────┬─────────────┬──────────────┬─────────┬─────────┐ │
│  · Hari ini │ │ 24 murid │ Hadir 93% │ Ziyadah     │ Murajaah     │ Ujian   │ Siap    │ │
│  · Dashboard│ │          │           │ 82,4 Jayyid │ 81,7 Jayyid  │ 4/24    │ naik: 9 │ │
│  · Murid    │ └──────────┴───────────┴─────────────┴──────────────┴─────────┴─────────┘ │
│  · Ujian    │ ┌ Ujian terbaik ──┐┌ Ziyadah terbaik ┐┌ Murajaah terbaik ┐┌ Level ─────┐ │
│  · Raport   │ │ 1 Ahmad   91,5  ││ 1 Fatimah 88,0  ││ 1 Fatimah  87,0  ││ 1 Zaid   9 │ │
│ Susulan     │ │ 2 Zaid    88,0  ││ 2 Ahmad   87,0  ││ 2 Zaid     86,5  ││ 2 Ahmad  8 │ │
│ Keluar      │ │ 3 Fatimah 85,0  ││ 3 Umar    86,0  ││ 3 Ahmad    85,0  ││ 3 Aisyah 8 │ │
│             │ └─────────────────┘└─────────────────┘└──────────────────┘└────────────┘ │
│             │  Overall: 🥇 Ahmad 88,52 · 🥈 Fatimah 88,00 · 🥉 Zaid 86,50
│             │  # │ Murid   │ Lv │ Hadir │ Ujian       │ Ziyadah     │ Murajaah    │ Overall │ Naik │
│             │  1 │ Ahmad   │ 8  │ 18/19 │ 91,5 Mumtaz │ 87,0 Jayyid │ 85,0 Jayyid │  88,52  │  ✅  │
│             │  2 │ Fatimah │ 7  │ 19/19 │ 85,0 Jayyid │ 88,0 Jayyid │ 87,0 Jayyid │  88,00  │  ✅  │
│             │  3 │ Zaid    │ 9  │ 17/19 │ 88,0 Jayyid │ 84,0 Jayyid │ 86,5 Jayyid │  86,50  │  ✅  │
│             │  … (klik header untuk urut ulang, klik baris → detail murid)             │
└─────────────┴─────────────────────────────────────────────────────────────────────────┘
```

Halaman guru:

| Halaman | Isi |
|---|---|
| **Hari ini** | Pilih mode (Setoran / Tajwid & Tahsin). Desktop: **tabel isian** — baris = murid, kolom = hadir, jenis (Ziyadah / Setoran ulang), dari/sampai, jumlah (lembar·halaman·baris; setoran ulang + juz), nilai, PR1–3 (terisi) + jumlah per PR, nilai murajaah, PR berikutnya. Indikator langsung: "minimal 4 · target hari ini 6 (kurang kemarin 2)", tanda ⚠️ bila di bawah target. Simpan otomatis per baris. HP: kartu per murid. |
| **Dashboard** | Seperti sketsa di atas, per bulan. |
| **Murid** | Daftar murid kelas + **detail murid**: level & riwayat naik level, grafik rata-rata ziyadah & murajaah per bulan, riwayat ujian + rata-rata ujian, kalender kehadiran, daftar setoran (ziyadah, baris vs target, nilai guru → nilai efektif + alasannya, mis. "Maqbul otomatis, dikonversi jadi Jayyid 05/12"). |
| **Ujian** | Mode ujian (§3.5), layout besar ramah layar sentuh/laptop. |
| **Raport** | Daftar raport bulan ini (draft/final), isi catatan guru per murid, pratinjau PDF. |

Guru hanya melihat & mengisi **kelas yang dia pegang**. Batas edit: guru boleh mengubah isian pertemuan sampai **H-7**; lebih lama dari itu lewat admin. **Admin bebas** mengubah kapan saja (wajib alasan, tercatat audit). Setelah raport bulan itu final, data terkunci untuk semua sampai raport dibuka kembali (dikonfirmasi).

### 5.3 Admin — pemantauan semua kelas

Menu baru **Kelas** di admin web:

1. **Ringkasan semua kelas** (kartu per kelas): guru kelas, jumlah murid, kehadiran murid bulan ini, rata-rata ziyadah & murajaah kelas, ujian selesai x/y, murid siap naik level, dan peringatan **"pertemuan hari ini belum diisi"**.
2. **Peringkat lintas kelas — hanya antar kelas Tahfidz** (top 10 overall, ujian, ziyadah, murajaah, level tertinggi). Kelas non-tahfidz tidak dibandingkan lintas kelas karena isiannya berbeda (dikonfirmasi).
3. **Drill-down kelas** = dashboard yang sama dengan guru (§5.2), mode baca; admin bisa koreksi data dengan alasan (tercatat audit).
4. **Kelola**: murid (tambah/edit/pindah kelas/nonaktif, ubah level manual), guru kelas, jadwal modul (kelas × sesi → modul), template modul umum.
5. **Raport**: pantau status draft/final tiap kelas, unduh PDF & ZIP, buka kembali raport yang sudah final bila perlu koreksi (wajib alasan, audit) (default, dikonfirmasi).

Grafik digambar sebagai **SVG buatan sendiri** (tanpa library pihak ketiga, sesuai aturan CSP proyek).

---

## 6. Raport bulanan

- **Isi PDF per murid**: identitas (nama, kelas, guru kelas, bulan), level awal → level akhir + status naik, rekap kehadiran (H/S/I/A), **nilai akhir bulan terpisah**: rata-rata ziyadah + predikat, rata-rata murajaah + predikat, total ziyadah bulan ini (lembar·halaman·baris) & rentang hafalan, total murajaah bulan ini (juz·lembar·halaman·baris; jumlah semua PR + setoran ulang), rincian rata-rata murajaah (PR & setoran ulang), nilai ujian + predikat + rincian soal, peringkat overall di kelas + peringkat per nilai, materi tajwid & tahsin bulan ini, isian modul umum (bila ada), catatan guru, tempat tanda tangan guru kelas & kepala madrasah.
- **Alur**: `draft` (dihitung langsung dari data) → guru mengisi catatan → **guru kelas memfinalisasi** (dikonfirmasi) → snapshot JSON dibekukan, level baru diterapkan, data bulan itu terkunci. "Buka kembali" (guru kelas atau admin) mengembalikan ke draft dan membatalkan kenaikan level (audit).
- Generator memakai `reportlab` seperti slip gaji (`core/slip.py`); ZIP per kelas.

---

## 7. Data (tambahan `db/schema.sql`, schema `absensi`, RLS aktif tanpa policy)

```sql
alter table absensi.kelas add column if not exists guru_user_id text references absensi.users (user_id);

create table absensi.murid (
  murid_id text primary key, nama text not null, nis text not null default '',
  kelas text not null references absensi.kelas (name),
  level integer not null default 1 check (level between 1 and 15),
  active boolean not null default true, created_at timestamptz not null
);

-- (kelas, sesi) → modul: 'tahfidz' atau 'template'
create table absensi.jadwal_modul (
  kelas text not null references absensi.kelas (name), code text not null,
  modul text not null check (modul in ('tahfidz','template')), template_id text,
  active boolean not null default true, primary key (kelas, code)
);

create table absensi.modul_template (
  template_id text primary key, nama text not null, version integer not null,
  fields_json text not null, active boolean not null default true
);

-- 1 baris per (kelas, tanggal, sesi)
create table absensi.pertemuan (
  pertemuan_id text primary key, kelas text not null, date date not null, code text not null,
  guru_user_id text not null, modul text not null, template_id text, template_version integer,
  mode text not null default 'setoran' check (mode in ('setoran','tajwid','umum')),
  catatan_tajwid text not null default '', catatan_tahsin text not null default '',
  kelas_values_json text not null default '', created_at timestamptz not null, updated_at timestamptz not null,
  unique (kelas, date, code)
);

create table absensi.absensi_murid (
  pertemuan_id text not null references absensi.pertemuan, murid_id text not null references absensi.murid,
  status text not null check (status in ('H','S','I','A')), catatan text not null default '',
  primary key (pertemuan_id, murid_id)
);

create table absensi.setoran (
  pertemuan_id text not null references absensi.pertemuan, murid_id text not null references absensi.murid,
  date date not null, level_snapshot integer not null,
  dari_surat integer, dari_ayat integer, sampai_surat integer, sampai_ayat integer,
  jenis text not null default 'ziyadah' check (jenis in ('ziyadah','ulang')),
  baris integer not null default 0 check (baris >= 0),        -- total baris (juz×300 + lembar×30 + halaman×15 + baris)
  nilai_setoran text check (nilai_setoran in ('mumtaz','jayyid','maqbul','rasib')),  -- ziyadah → rata ziyadah; ulang → rata murajaah
  nilai_murajaah text check (nilai_murajaah in ('mumtaz','jayyid','maqbul','rasib')), -- nilai gabungan PR1–3
  catatan text not null default '', primary key (pertemuan_id, murid_id)
);

create table absensi.murajaah_pr (
  pr_id text primary key, murid_id text not null references absensi.murid,
  slot integer not null check (slot between 1 and 3), isi text not null,
  assigned_pertemuan_id text not null, status text not null check (status in ('aktif','disetor','diganti')),
  disetor_pertemuan_id text, disetor_baris integer check (disetor_baris >= 0)  -- total baris PR ini saat disetor
);
create unique index murajaah_pr_aktif on absensi.murajaah_pr (murid_id, slot) where status = 'aktif';

create table absensi.isian_umum (
  pertemuan_id text not null references absensi.pertemuan, murid_id text not null references absensi.murid,
  values_json text not null, primary key (pertemuan_id, murid_id)
);

create table absensi.ujian (
  ujian_id text primary key, murid_id text not null references absensi.murid, kelas text not null,
  period text not null check (period ~ '^[0-9]{4}-[0-9]{2}$'), date date not null,
  guru_user_id text not null, jumlah_soal integer not null check (jumlah_soal > 0),
  nilai numeric(5,2), status text not null check (status in ('berjalan','final','dibatalkan')),
  soal_json text not null default '', created_at timestamptz not null
);
create unique index ujian_final on absensi.ujian (murid_id, period) where status = 'final';

create table absensi.raport (
  period text not null, murid_id text not null references absensi.murid, kelas text not null,
  level_awal integer not null, level_akhir integer not null, naik boolean not null,
  catatan_guru text not null default '', status text not null check (status in ('draft','final')),
  finalized_at timestamptz, finalized_by text not null default '', snapshot_json text not null default '',
  primary key (period, murid_id)
);
```

Catatan:
- Setoran & absensi murid menyimpan **input mentah**; nilai efektif, rata-rata, ranking dihitung (§3.3).
- `pertemuan` sengaja tidak wajib terhubung ke `session_instances` (sesi absensi guru dibuka admin; pendataan murid tetap boleh walau sesi QR tidak dibuka). Dihubungkan lewat `(date, code)` bila perlu.
- Daftar 114 surat + jumlah ayat = data statis di `core/quran.py` (bukan tabel).
- Tidak ada `DELETE`; nonaktif / status. Semua perubahan oleh admin & koreksi tercatat di `audit_log`.
- Ukuran: 30 murid × 25 pertemuan × 12 bulan ≈ 9.000 baris setoran/tahun per kelas — jauh di bawah 500 MB free tier.

---

## 8. Kode

| Lokasi | Isi |
|---|---|
| `core/quran.py` | daftar surat & jumlah ayat, validasi rentang |
| `core/grades.py` | predikat ↔ bobot, angka → predikat (dipakai semua modul) |
| `core/tahfidz.py` | **fungsi murni**: `evaluate_setoran`, `exam_score`, `monthly_summary`, `level_eligibility`, ranking |
| `core/kelas.py` | murid, guru kelas, jadwal modul, pertemuan, absensi murid, isian, PR murajaah, hak akses |
| `core/raport.py` | rekap bulanan, finalisasi/buka kembali, PDF & ZIP |
| `core/repo/*` | repo baru di `base.py`, `memory.py`, `postgres.py` |
| `api/routers/kelas_guru.py` | `GET /kelas/mine`, `GET/PUT /kelas/{k}/pertemuan/{date}/{code}`, `POST /kelas/{k}/ujian`, `PATCH /ujian/{id}`, `GET /kelas/{k}/dashboard?period=`, `GET /murid/{id}`, `GET/PUT /kelas/{k}/raport/{period}`, `POST /kelas/{k}/raport/{period}/finalize` |
| `api/routers/admin.py` (+) | CRUD murid, guru kelas, jadwal modul, template; `GET /admin/kelas/overview?period=`; unduh & buka kembali raport |
| `web/teacher/` | halaman Kelas Saya (hari ini, dashboard, murid, ujian, raport) + layout desktop |
| `web/admin/pages/kelas.js` | ringkasan, drill-down, kelola, raport |
| `web/shared/charts.js` | grafik SVG sederhana (garis, batang) dipakai kedua site |

**Test**: semua contoh di §3.3 & §3.5 jadi test tabel untuk `core/tahfidz.py`; alur API dijalankan di backend memory & postgres seperti test yang sudah ada.

---

## 9. Urutan pengerjaan

| Tahap | Isi | Hasil yang bisa dipakai |
|---|---|---|
| 1 | Murid, guru kelas, jadwal modul, pertemuan + **absensi murid**; kerangka "Kelas Saya" (HP & desktop) | Guru mengabsen murid per sesi; admin melihatnya |
| 2 | **Tahfidz harian**: setoran, mode tajwid/tahsin, PR murajaah, engine nilai efektif + test | Pendataan tahfidz harian lengkap |
| 3 | **Mode ujian** akhir bulan | Ujian dinilai otomatis |
| 4 | **Dashboard** guru & admin (overall ranking, ranking per nilai, level, detail murid, grafik) | Pemantauan kelas |
| 5 | **Raport** PDF + finalisasi + kenaikan level | Raport bulanan otomatis |
| 6 | **Modul umum** (template) untuk kelas non-tahfidz | Kelas lain bisa didata |

Tiap tahap dirilis terpisah dan dicatat di `DECISIONS.md`.

---

## 10. Ringkasan keputusan pemilik (semua dikonfirmasi 2026-12-03)

1. Nilai akhir bulan = **tiga nilai terpisah**: ujian, rata-rata ziyadah, rata-rata murajaah; tanpa nilai gabungan.
2. **Overall ranking** = 30% ujian + 30% ziyadah + 30% murajaah + 10% kehadiran. Level tidak dibobot, hanya penentu akhir bila skor sama persis.
3. Murid absen di pertemuan setoran berikutnya → nilai kemarin **Maqbul final**.
4. Raport difinalisasi oleh **guru kelas**; admin boleh membuka kembali dengan alasan.
5. Peringkat lintas kelas **hanya antar kelas Tahfidz**.
6. Batas edit: **guru H-7, admin bebas** (alasan + audit); terkunci setelah raport final.
7. **Setoran ulang per murid**; nilainya masuk murajaah; tanpa aturan minimal baris dan dilewati dalam aturan "besok".
8. Takaran **juz · lembar · halaman · baris** (ziyadah tanpa juz); jumlah PR dicatat per PR, dijumlah di raport.
9. Rata-rata murajaah = **(rata PR + rata setoran ulang) / 2**.
10. Semua default kecil (ditandai "(default, dikonfirmasi)") diterima.
