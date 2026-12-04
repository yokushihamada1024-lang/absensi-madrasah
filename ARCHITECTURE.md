# ARCHITECTURE.md

## Gambaran

```
 [Static Site: PWA Guru  web/teacher] ──┐  HTTPS, CORS (2 origin), Authorization: Bearer
                                        ├──────────────> [Web Service: FastAPI  api/] ──> [Supabase Postgres]
 [Static Site: Admin Web web/admin]  ───┘                 1 instance, satu-satunya penulis
```

- Frontend = vanilla JS (ES modules), tanpa build framework. `web/shared/` disalin ke tiap site saat build; `config.js` dibuat dari env `API_BASE_URL`.
- Tampilan = design system bersama (token, komponen, aturan) di [docs/DESIGN-SYSTEM.md](docs/DESIGN-SYSTEM.md); fitur UI baru wajib mengikutinya.
- API = FastAPI sinkron (threadpool). Logika bisnis ada di `core/` dan tidak tahu FastAPI maupun gspread.
- Data = Supabase Postgres (free tier, session pooler) lewat `PostgresRepository` (produksi) atau `InMemoryRepository` (test/dev). Tabel di schema `absensi`, RLS aktif tanpa policy.

## Alur absensi

```
Admin (layar QR)                  API                                Guru (PWA)
  | POST /admin/sessions/open ---> buat session_instance
  | GET  /admin/sessions/{id}/qr -> token slot sekarang + SVG (segno)
  |   (polling sesuai expires_at, ~30 dtk; layar Wake Lock)
  |                                                       <--- scan QR kamera + Geolocation
  |                               POST /attendance/scan <------ {token, lat, lng, accuracy_m, position_ts, client_ts}
  |                               1. verifikasi HMAC token, slot ∈ {now, now-1}
  |                               2. sesi terbuka & dalam jendela
  |                               3. belum absen di sesi ini
  |                               4. lokasi segar, akurasi ≤ 75 m, jarak ≤ radius
  |                               gagal → append `attempts`, kembalikan kode error
  |                               lolos → ticket JWT 5 menit (scanned_at, jarak, akurasi)
  |                               POST /attendance/submit <---- {ticket, kelas, mapel}
  |                               lock(session,user) → cek → INSERT attendance
  |                               (rate_snapshot, status telat dari scanned_at);
  |                               partial unique index menolak duplikat
  |                                                       ----> konfirmasi status
```

## Alur Tahfidz harian (Tahap 2)

```
PWA Guru "Hari ini" (mode Setoran)            API                                 core
  GET /api/kelas/{k}/pertemuan/{d}/{c} ──> KelasService._view ──> SetoranStore.view_rows
                                           murid[].setoran = isian + target + PR jatuh tempo + eval
  ubah isian (debounce 700 ms)
  PUT …/pertemuan/{d}/{c} {absensi, setoran[]} ──> save_pertemuan: validasi → lock → plan
                                                    → tulis setoran + murajaah_pr → audit
  #/murid?k=&m=&p= ──> GET /api/kelas/{k}/murid/{id}?period= ──> SetoranStore.history
```

Nilai efektif, target, dan status PR **tidak disimpan**; semuanya dihitung dari riwayat 62 hari setiap kali dibaca (DECISIONS K15–K22).

## Alur ujian akhir bulan (Tahap 3)

```
PWA Guru "Ujian" (#/ujian?k=&m=&u=)            API (/api/kelas/{k}/ujian)           core/ujian_service
  daftar murid + status bulan ini  ──> GET ?period=                 ──> overview (belum | berjalan | final)
  pilih murid, jumlah soal, surat+ayat awal
  mulai                            ──> POST {murid_id, soal[]}      ──> start: akses + tahfidz + validasi quran
                                                                        → ujian(status=berjalan), index unik
  klik Salah / Dikasih tahu / undo ──> PUT /{id} {klik[]} (seluruh urutan, idempoten, antre + draf localStorage)
                                                                    ──> save_progress: validate_klik → exam_score
  selesai                          ──> POST /{id}/finish            ──> nilai dihitung ulang server → status=final
  uji ulang (guru kelas / admin)   ──> POST /{id}/reopen {reason}   ──> status=dibatalkan + audit; murid boleh diuji lagi
Admin: GET/POST /api/admin/kelas/{k}/ujian[...]  (daftar bulan itu, rincian, reopen/cancel dengan alasan)
```

`exam_score` murni (`core/ujian.py`); klien hanya menampilkan nilai sementara dengan hitungan yang sama. Nilai bulan = satu ujian berstatus `final` per murid (`UjianService.final_scores`, dipakai tahap 4–5). Lihat DECISIONS K30–K39.

## Alur dashboard pemantauan (Tahap 4)

```
PWA Guru "Dashboard" (#/dashboard?k=&p=)      API                                      core/dashboard
  GET /api/kelas/{k}/dashboard?period=  ──> DashboardService.kelas_dashboard ──> rekap(kelas, period)
                                             SetoranStore.timeline (riwayat sekali baca) + UjianService.final_scores
                                             → rekap_murid per murid → rank_overall (30/30/30/10, sementara 45/45/10)
                                             → papan (ujian, ziyadah, murajaah, level) + rata_kelas
  klik baris murid ──> GET /api/kelas/{k}/murid/{id}/profil?period= ──> murid_profil (tren 6 bulan, ujian, kalender, level)
Admin (baca saja): GET /api/admin/kelas/{k}/dashboard | /murid/{id}/profil
                   GET /api/admin/kelas/overview?period= ──> KelasService.overview + DashboardService.admin_overview
                                                             (kartu per kelas + peringkat lintas kelas Tahfidz saja)
```

Tidak ada tabel baru: semua dihitung dari absensi, setoran, PR, dan ujian `final` setiap kali dibaca. `DashboardService.rekap` mengembalikan `KelasRekap` yang akan dipakai ulang raport (tahap 5). Tampilan bersama (`web/shared/dashboard.js` + `charts.js`) dipakai PWA guru dan admin. Lihat DECISIONS K40–K49.

## Alur raport bulanan (Tahap 5)

```
PWA Guru "Raport" (#/raport?k=&p=)            API (kelas_guru.py)                      core/raport.RaportService
  GET  /api/kelas/{k}/raport?period=   ──> kelas_raport ──> _entries: DashboardService.rekap (tahap 4)
                                                                   + SetoranStore.history (jumlah, rentang, PR/ulang)
                                                                   + UjianService._out (rincian soal) → _compose (bentuk snapshot)
                                                            draft = dihitung langsung; final = snapshot_json beku
  PUT  /{k}/raport/{p}  (catatan)      ──> set_catatan (guru kelas, tolak bila final)
  POST /{k}/raport/{p}/finalize        ──> finalize [kunci raport|{p}]: cek ujian berjalan, LATER_FINAL
                                            → tulis raport final + snapshot → murid.level +1 bila 4 syarat (maks 15)
                                            → audit raport.finalize + murid.level
  POST /{k}/raport/{p}/reopen (alasan) ──> reopen: status draft, level kembali bila belum diubah manual, audit
  GET  /{k}/raport/{p}/{murid}/pdf | /zip ──> core/raport_pdf.build_raport_pdf / build_raport_zip (reportlab)
Admin: GET /api/admin/raport?period= (status per kelas) | /api/admin/kelas/{k}/raport[/{p}/reopen|zip|{murid}/pdf]

Kunci data (§8): KelasService.save_pertemuan dan UjianService (start/save/finish/cancel/reopen) masuk kunci yang sama
raport|{period} lalu RaportService.assert_open(period, murid_ids[, kelas]) → 409 RAPORT_FINAL bila final.
```

Satu-satunya tabel baru: `raport` (draft tidak disimpan kecuali catatan guru). Raport final dicetak dari snapshot, jadi tidak terpengaruh perubahan data sesudahnya. Lihat DECISIONS K50–K61.

## Alur modul umum / template (Tahap 6)

```
Admin "Template" (tab di Kelas)          API (kelas_admin.py)                     core/template.TemplateService
  POST/PUT /api/admin/template[/{id}]  ──> create/update: normalize_fields (kunci stabil k1..kn, tipe, opsi, batas)
                                            → ubah kolom = versi baru; PUT .../active = nonaktif (tidak ada hapus)
  PUT /api/admin/kelas/{k}/jadwal/{code} {modul:"template", template_id} ──> KelasService.set_jadwal (template harus aktif)

PWA Guru "pertemuan" (#/pertemuan)       API (kelas_guru.py)                      KelasService.save_pertemuan + core/umum.UmumStore
  GET  .../pertemuan/{tgl}/{sesi}      ──> view: umum.template (kolom versi berlaku) + isian murid + isian kelas
  PUT  (absensi + isian[] + kelas_values) ──> validasi clean_values terhadap versi template (hanya murid Hadir)
                                            → UmumPlan [kunci kelas|tgl|sesi + raport|{bulan}] → assert_open(RAPORT_FINAL)
                                            → tulis isian_umum + pertemuan.kelas_values_json, ikat versi pada isian pertama, audit

Dashboard/Raport kelas umum              DashboardService.umum_block / RaportService._live_umum
  UmumStore.rekap(kelas, bulan, murid) ──> kehadiran H/S/I/A, rata-rata kolom predikat (grades.py 90/80/70/50), ringkasan isian
  raport umum = snapshot v=2 jenis "umum" ; PDF: core/raport_pdf._umum_story ; finalisasi/kunci/buka kembali = jalur tahap 5
```

Kelas non-tahfidz tidak ikut peringkat lintas kelas dan tidak menaikkan level. Kelas campuran (sebagian sesi Tahfidz, sebagian template) mendapat blok `umum` tambahan pada dashboard dan raport Tahfidz bila bulan itu ada pertemuan template; raport Tahfidz selebihnya tidak berubah. Tabel baru: `modul_template`, `isian_umum` (+ kolom template pada `jadwal_modul` dan `pertemuan`). Lihat DECISIONS K62–K72.

## Modul

| Modul | Isi |
|---|---|
| `core/timeutil.py` | UTC ISO-8601, konversi WIB, nama bulan Indonesia, batas periode |
| `core/money.py` | format Rupiah tanpa locale |
| `core/tokens.py` | token QR HMAC berputar, ticket JWT |
| `core/geo.py` | haversine, validasi lokasi |
| `core/models.py` | model pydantic (User, Rate, SessionInstance, Attendance, …) + `AppError` |
| `core/attendance.py` | sesi (buka/tutup/QR), scan, submit, input manual, void |
| `core/requests.py` | absen susulan: guru mengajukan (H-N, sesi sudah selesai), admin setujui (→ `manual_entry`) / tolak |
| `core/kelas.py` | kelas & murid (Tahap 1): CRUD murid, level (alasan+audit), guru kelas, jadwal modul, pertemuan + absensi murid H/S/I/A, hak akses guru (H-7), ringkasan admin; Tahap 2: `save_pertemuan(..., setoran=)` dan `murid_detail` (riwayat per bulan) |
| `core/quran.py` | daftar 114 surat + jumlah ayat, validasi titik/rentang ayat, format rentang (disalin ke `web/shared/quran.js`) |
| `core/grades.py` | predikat Mumtaz/Jayyid/Maqbul/Rasib ↔ bobot 90/80/70/50, rata-rata `Decimal` half-up 2 desimal |
| `core/tahfidz.py` | logika murni Tahfidz harian: takaran ↔ baris, `evaluate_setoran` (nilai efektif §3.3), `target_info`, rata ziyadah/murajaah (opsi B), `derive_pr_status`, `due_prs` |
| `core/setoran.py` | `SetoranStore`: rencana tulis setoran + PR murajaah per murid (`plan`/`commit`), data isian untuk pertemuan (`view_rows`), riwayat + ringkasan murid (`history`) |
| `core/ujian.py` | logika murni ujian akhir bulan (Tahap 3): `exam_score` (`Fraction`, §3.5), `validate_klik`, `parse_soal`, (de)serialisasi `soal_json` |
| `core/ujian_service.py` | `UjianService` (dipegang `KelasService.ujian`): `overview`, `start`, `save_progress`, `finish`, `reopen`, `cancel`, `final_scores`; hak akses guru kelas/admin, jendela H-7, audit |
| `core/dashboard.py` | dashboard pemantauan (Tahap 4): fungsi murni `rekap_murid`, `level_eligibility`, `rank_overall`, `papan`, `rata_kelas`; `DashboardService` (dipegang `KelasService.dashboard`): `rekap`, `kelas_dashboard`, `murid_profil`, `admin_overview` |
| `core/raport.py` | raport bulanan (Tahap 5): `level_baru`; `RaportService` (dipegang `KelasService.raport`): `kelas_raport`, `entry`, `set_catatan`, `finalize`, `reopen`, `pdf`, `zip`, `admin_status`, kunci data `period_lock` + `assert_open` |
| `core/template.py` | modul umum (Tahap 6): validasi murni `normalize_fields` (kolom, kunci stabil), `clean_values` (isian per tipe), `TemplateService` (daftar, versi, buat/ubah, aktif/nonaktif, pemakaian) |
| `core/umum.py` | `UmumStore`: template yang berlaku untuk pertemuan (`resolve`), `view`, rencana tulis isian murid + kelas (`plan`/`commit`, ikat versi), rekap bulanan `rekap` (kehadiran + rata-rata kolom predikat) |
| `core/raport_pdf.py` | PDF raport per murid (reportlab, gaya slip gaji) + ZIP per kelas, dari snapshot/draft |
| `core/payroll.py` | tarif berlaku, rekap periode, finalisasi/buka kembali |
| `core/slip.py` | slip gaji PDF (reportlab) + ZIP |
| `core/repo/base.py` | interface repository per entitas (termasuk `KelasRepo`, `MuridRepo`, `JadwalRepo`, `PertemuanRepo`, `AbsensiMuridRepo`, `SetoranRepo`, `MurajaahPRRepo`, `UjianRepo`, `RaportRepo`) |
| `core/repo/tables.py` + `memory.py` | InMemoryRepository (test/dev) |
| `core/repo/postgres.py` | PostgresRepository (psycopg 3, pool kecil) |
| `db/schema.sql` | skema Postgres idempoten (`scripts.migrate`); tabel `murid`, `jadwal_modul`, `pertemuan`, `absensi_murid`, `setoran`, `murajaah_pr`, `ujian` (index unik parsial `ujian_final` & `ujian_berjalan`), `raport` (PK bulan+murid, snapshot JSON), `modul_template` (PK template+versi), `isian_umum` + `kelas.guru_user_id` (RLS aktif tanpa policy) |
| `api/` | FastAPI: config, auth (argon2, JWT, rate-limit), deps, routers (`kelas_guru.py` = `/api/kelas` termasuk `/{k}/murid` dan `/{k}/murid/{id}?period=`, `kelas_admin.py` = `/api/admin/murid` & `/api/admin/kelas/*`), middleware keamanan |
| `web/shared/` | `api.js` (timeout 90 dtk + retry), `format.js`, `fx.js` (komponen UI), `quran.js` (daftar surat), `charts.js` (grafik SVG tanpa library), `dashboard.js` (kartu, papan, tabel, profil murid; Tahap 4; blok modul umum Tahap 6), `base.css` (token design system), `fonts/` |
| `web/teacher/` | PWA guru (login, beranda, scan, konfirmasi, riwayat, **Kelas Saya** di `kelas.js`: absensi murid, kartu di HP / tabel + sidebar ≥1024px; isian Tahfidz mode Setoran + halaman **Murid** di `setoran.js`; menu **Ujian** di `ujian.js`; **Dashboard** di `dashboard.js`; **Raport** di `raport.js`; isian modul umum di `umum.js`), manifest, service worker, `vendor/qr-scanner` |
| `web/admin/` | admin web (dashboard, sesi & QR, guru, absensi, pengaturan + peta OSM, penggajian, log, **Kelas** di `pages/kelas.js`: ringkasan (+ kartu ujian akhir bulan, peringkat lintas kelas Tahfidz), dashboard (drill-down murid), raport (status, PDF/ZIP, buka kembali), murid, guru & jadwal, **template** di `pages/template.js`), `vendor/leaflet` |
| `scripts/` | `migrate`, `create_admin`, `simulate_day`, `dev_server`, `build_web`, `make_icons` |

## Risiko utama

| Risiko | Mitigasi |
|---|---|
| GPS palsu (mock location) | Tidak bisa dideteksi dari web. QR berputar 30 dtk = pertahanan utama; geofence lapisan tambahan; semua kegagalan dicatat di `attempts`. |
| Guru di rumah dikirimi QR live oleh rekan (video call/foto cepat) | Token hidup ≤60 dtk + geofence. Sisa risiko diterima; pola terlihat di `attempts`. |
| Batas Supabase free tier (koneksi pooler, pause saat lama tak aktif, tanpa backup otomatis) | Pool max 4, `check_connection`, `pg_dump` bulanan (README). |
| Cold start Render Free (30–60 dtk) | `/healthz` tanpa database, ping cron 13:25 & 16:00 WIB, polling QR menjaga API terjaga, klien timeout 90 dtk + retry + pesan "Menghubungkan ke server…". |
| Lebih dari 1 instance API | Lock & cache in-process jadi tidak konsisten → `render.yaml` mengunci 1 instance; didokumentasikan. |
| Duplikat absensi karena balapan | Partial unique index di Postgres + lock in-process + idempotensi ticket. |
| Token JWT dicuri via XSS | Tanpa script pihak ketiga, tanpa `innerHTML` data server, CSP ketat. |
| Data gaji di spreadsheet | Hanya owner + service account yang diberi akses (README). |
