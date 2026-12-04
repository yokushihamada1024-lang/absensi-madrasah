-- Skema Postgres (Supabase). Idempoten: aman dijalankan berulang (python -m scripts.migrate).
-- Semua tabel di schema `absensi` (bukan `public`) dan RLS aktif tanpa policy, sehingga
-- Supabase Data API (anon/authenticated key) tidak bisa membaca apa pun. Hanya API kita
-- (koneksi role postgres lewat DATABASE_URL) yang mengakses data.

create schema if not exists absensi;

create table if not exists absensi.settings (
    key   text primary key,
    value text not null default ''
);

create table if not exists absensi.session_defs (
    code       text primary key,
    name       text not null,
    start_hhmm text not null check (start_hhmm ~ '^[0-2][0-9]:[0-5][0-9]$'),
    end_hhmm   text not null check (end_hhmm ~ '^[0-2][0-9]:[0-5][0-9]$')
);

create table if not exists absensi.kelas (
    name   text primary key,
    active boolean not null default true
);

create table if not exists absensi.mapel (
    name   text primary key,
    active boolean not null default true
);

create table if not exists absensi.users (
    user_id       text primary key,
    username      text not null,
    name          text not null,
    role          text not null check (role in ('admin', 'guru')),
    pin_hash      text not null,
    token_version integer not null default 0,
    active        boolean not null default true,
    created_at    timestamptz not null
);
create unique index if not exists users_username_lower on absensi.users (lower(username));

create table if not exists absensi.rates (
    id               bigserial primary key,
    user_id          text not null references absensi.users (user_id),
    rate_per_meeting bigint not null check (rate_per_meeting >= 0),
    effective_from   date not null,
    set_by           text not null,
    set_at           timestamptz not null
);
create index if not exists rates_user on absensi.rates (user_id);

create table if not exists absensi.session_instances (
    session_id      text primary key,
    date            date not null,
    code            text not null,
    scheduled_start timestamptz not null,
    scheduled_end   timestamptz not null,
    opened_at       timestamptz,
    opened_by       text not null default '',
    closed_at       timestamptz,
    unique (date, code)
);

create table if not exists absensi.attendance (
    attendance_id text primary key,
    session_id    text not null references absensi.session_instances (session_id),
    date          date not null,
    code          text not null,
    user_id       text not null references absensi.users (user_id),
    teacher_name  text not null,
    kelas         text not null,
    mapel         text not null,
    scanned_at    timestamptz not null,
    submitted_at  timestamptz not null,
    lat           double precision,
    lng           double precision,
    accuracy_m    double precision,
    distance_m    double precision,
    status        text not null check (status in ('on_time', 'late')),
    late_min      integer not null default 0,
    rate_snapshot bigint not null default 0,
    source        text not null check (source in ('scan', 'manual', 'button')),
    voided        boolean not null default false,
    void_reason   text not null default '',
    voided_by     text not null default '',
    ticket_id     text
);
-- Migrasi DB lama: izinkan source 'button' (konfirmasi kehadiran tanpa QR).
alter table absensi.attendance drop constraint if exists attendance_source_check;
alter table absensi.attendance add constraint attendance_source_check
    check (source in ('scan', 'manual', 'button'));
-- Inti aturan "1 guru maksimal 1 absensi valid per sesi": dijamin oleh database.
create unique index if not exists attendance_one_valid
    on absensi.attendance (session_id, user_id) where not voided;
create unique index if not exists attendance_ticket
    on absensi.attendance (ticket_id) where ticket_id is not null;
create index if not exists attendance_date on absensi.attendance (date);
create index if not exists attendance_user_date on absensi.attendance (user_id, date);

-- Absen susulan: guru mengajukan (lupa absen), admin menyetujui/menolak. Disetujui → baris attendance
-- source='manual' (attendance_id diisi). Baris tidak pernah dihapus.
create table if not exists absensi.attendance_requests (
    request_id    text primary key,
    user_id       text not null references absensi.users (user_id),
    teacher_name  text not null,
    date          date not null,
    code          text not null,
    kelas         text not null,
    mapel         text not null,
    time_hhmm     text not null default '' check (time_hhmm = '' or time_hhmm ~ '^[0-2][0-9]:[0-5][0-9]$'),
    reason        text not null,
    status        text not null check (status in ('pending', 'approved', 'rejected')),
    created_at    timestamptz not null,
    decided_at    timestamptz,
    decided_by    text not null default '',
    decision_note text not null default '',
    attendance_id text not null default ''
);
-- Maksimal 1 pengajuan menunggu per guru per sesi: dijamin oleh database.
create unique index if not exists attendance_requests_one_pending
    on absensi.attendance_requests (user_id, date, code) where status = 'pending';
create index if not exists attendance_requests_status on absensi.attendance_requests (status, created_at desc);
create index if not exists attendance_requests_user on absensi.attendance_requests (user_id, created_at desc);

create table if not exists absensi.attempts (
    id         bigserial primary key,
    ts         timestamptz not null,
    user_id    text not null,
    session_id text not null default '',
    reason     text not null,
    distance_m double precision,
    accuracy_m double precision,
    detail     text not null default ''
);
create index if not exists attempts_ts on absensi.attempts (ts desc);

create table if not exists absensi.payslips (
    period        text not null check (period ~ '^[0-9]{4}-[0-9]{2}$'),
    user_id       text not null references absensi.users (user_id),
    meetings      integer not null,
    gross         bigint not null,
    take_home     bigint not null,
    status        text not null check (status in ('draft', 'final')),
    finalized_at  timestamptz,
    finalized_by  text not null default '',
    snapshot_json text not null default '',
    primary key (period, user_id)
);

create table if not exists absensi.audit_log (
    id          bigserial primary key,
    ts          timestamptz not null,
    actor       text not null,
    action      text not null,
    entity      text not null,
    entity_id   text not null,
    before_json text not null default '',
    after_json  text not null default '',
    reason      text not null default ''
);
create index if not exists audit_ts on absensi.audit_log (ts desc);

-- ---------------------------------------------------------------------------------------------
-- Manajemen kelas (tahap 1, lihat docs/BLUEPRINT-KELAS.md §7): guru kelas, murid, jadwal modul,
-- pertemuan, absensi murid. Tabel template modul umum: tahap 6 (modul_template, isian_umum).
-- Tidak ada DELETE di kode: murid/jadwal dinonaktifkan lewat kolom active.
-- ---------------------------------------------------------------------------------------------

-- 1 kelas = 1 guru kelas (satu guru boleh memegang beberapa kelas).
alter table absensi.kelas add column if not exists guru_user_id text references absensi.users (user_id);

create table if not exists absensi.murid (
    murid_id   text primary key,
    nama       text not null,
    nis        text not null default '',
    kelas      text not null references absensi.kelas (name),
    level      integer not null default 1 check (level between 1 and 15),
    active     boolean not null default true,
    created_at timestamptz not null
);
create index if not exists murid_kelas on absensi.murid (kelas);

-- (kelas, kode sesi) → modul: 'tahfidz' atau 'template' (modul umum, tahap 6).
create table if not exists absensi.jadwal_modul (
    kelas       text not null references absensi.kelas (name),
    code        text not null,
    modul       text not null check (modul in ('tahfidz', 'template')),
    template_id text,
    active      boolean not null default true,
    primary key (kelas, code)
);

-- 1 baris per (kelas, tanggal, sesi). Sengaja tidak terhubung ke session_instances (absensi guru).
create table if not exists absensi.pertemuan (
    pertemuan_id     text primary key,
    kelas            text not null,
    date             date not null,
    code             text not null,
    guru_user_id     text not null,
    modul            text not null,
    template_id      text,
    template_version integer,
    mode             text not null default 'setoran' check (mode in ('setoran', 'tajwid', 'umum')),
    catatan_tajwid   text not null default '',
    catatan_tahsin   text not null default '',
    kelas_values_json text not null default '',
    created_at       timestamptz not null,
    updated_at       timestamptz not null,
    unique (kelas, date, code)
);
create index if not exists pertemuan_date on absensi.pertemuan (date);

create table if not exists absensi.absensi_murid (
    pertemuan_id text not null references absensi.pertemuan (pertemuan_id),
    murid_id     text not null references absensi.murid (murid_id),
    status       text not null check (status in ('H', 'S', 'I', 'A')),
    catatan      text not null default '',
    primary key (pertemuan_id, murid_id)
);
create index if not exists absensi_murid_murid on absensi.absensi_murid (murid_id);

-- Modul umum (tahap 6): template kolom isian untuk kelas non-tahfidz. Satu baris per VERSI template (mengubah
-- template = versi baru; isian lama tetap memakai versi saat diisi). Tanpa DELETE: nonaktif lewat active.
create table if not exists absensi.modul_template (
    template_id text not null,
    version     integer not null check (version >= 1),
    nama        text not null,
    fields_json text not null,
    active      boolean not null default true,
    primary key (template_id, version)
);

-- Isian kolom per murid satu pertemuan modul umum (kolom per kelas ada di pertemuan.kelas_values_json).
create table if not exists absensi.isian_umum (
    pertemuan_id text not null references absensi.pertemuan (pertemuan_id),
    murid_id     text not null references absensi.murid (murid_id),
    values_json  text not null default '',
    primary key (pertemuan_id, murid_id)
);
create index if not exists isian_umum_murid on absensi.isian_umum (murid_id);

-- Tahfidz harian (tahap 2). Hanya input mentah guru; nilai efektif dihitung core/tahfidz.py.
create table if not exists absensi.setoran (
    pertemuan_id   text not null references absensi.pertemuan (pertemuan_id),
    murid_id       text not null references absensi.murid (murid_id),
    date           date not null,
    level_snapshot integer not null check (level_snapshot between 1 and 15),
    dari_surat     integer check (dari_surat between 1 and 114),
    dari_ayat      integer check (dari_ayat >= 1),
    sampai_surat   integer check (sampai_surat between 1 and 114),
    sampai_ayat    integer check (sampai_ayat >= 1),
    jenis          text not null default 'ziyadah' check (jenis in ('ziyadah', 'ulang')),
    baris          integer not null default 0 check (baris >= 0),  -- total baris (juz×300 + lembar×30 + halaman×15 + baris)
    nilai_setoran  text check (nilai_setoran in ('mumtaz', 'jayyid', 'maqbul', 'rasib')),
    nilai_murajaah text check (nilai_murajaah in ('mumtaz', 'jayyid', 'maqbul', 'rasib')),
    catatan        text not null default '',
    primary key (pertemuan_id, murid_id)
);
create index if not exists setoran_murid on absensi.setoran (murid_id, date);

-- PR murajaah slot 1–3. status aktif/diganti diturunkan ulang dari isian (core/tahfidz.py::derive_pr_status).
create table if not exists absensi.murajaah_pr (
    pr_id                 text primary key,
    murid_id              text not null references absensi.murid (murid_id),
    slot                  integer not null check (slot between 1 and 3),
    isi                   text not null,
    assigned_pertemuan_id text not null references absensi.pertemuan (pertemuan_id),
    status                text not null check (status in ('aktif', 'disetor', 'diganti', 'batal')),
    disetor_pertemuan_id  text references absensi.pertemuan (pertemuan_id),
    disetor_baris         integer check (disetor_baris >= 0),
    diganti_pertemuan_id  text references absensi.pertemuan (pertemuan_id)
);
create unique index if not exists murajaah_pr_aktif on absensi.murajaah_pr (murid_id, slot) where status = 'aktif';
create unique index if not exists murajaah_pr_slot on absensi.murajaah_pr (assigned_pertemuan_id, murid_id, slot);
create index if not exists murajaah_pr_murid on absensi.murajaah_pr (murid_id, status);

-- Ujian akhir bulan (tahap 3). soal_json = soal (surat & ayat awal) + urutan klik; nilai dihitung core/ujian.py
-- dan hanya diisi saat final. Ujian lama tidak dihapus: status 'dibatalkan' (buka kembali / batal).
create table if not exists absensi.ujian (
    ujian_id     text primary key,
    murid_id     text not null references absensi.murid (murid_id),
    kelas        text not null,
    period       text not null check (period ~ '^[0-9]{4}-[0-9]{2}$'),
    date         date not null,
    guru_user_id text not null,
    jumlah_soal  integer not null check (jumlah_soal > 0),
    nilai        numeric(5, 2) check (nilai between 0 and 100),
    status       text not null check (status in ('berjalan', 'final', 'dibatalkan')),
    soal_json    text not null default '',
    created_at   timestamptz not null
);
create unique index if not exists ujian_final on absensi.ujian (murid_id, period) where status = 'final';
create unique index if not exists ujian_berjalan on absensi.ujian (murid_id, period) where status = 'berjalan';
create index if not exists ujian_kelas_period on absensi.ujian (kelas, period);

-- Raport bulanan (tahap 5). Draft dihitung langsung dari data; final = snapshot_json dibekukan, level naik
-- diterapkan, data bulan itu terkunci (cek di aplikasi). Buka kembali → draft (tanpa DELETE).
create table if not exists absensi.raport (
    period        text not null check (period ~ '^[0-9]{4}-[0-9]{2}$'),
    murid_id      text not null references absensi.murid (murid_id),
    kelas         text not null,
    level_awal    integer not null check (level_awal between 1 and 15),
    level_akhir   integer not null check (level_akhir between 1 and 15),
    naik          boolean not null default false,
    catatan_guru  text not null default '',
    status        text not null check (status in ('draft', 'final')),
    finalized_at  timestamptz,
    finalized_by  text not null default '',
    snapshot_json text not null default '',
    primary key (period, murid_id)
);
create index if not exists raport_kelas_period on absensi.raport (kelas, period);

-- Raport semester: rentang semester diatur admin; raport semester merangkum raport bulanan final (K76+).
create table if not exists absensi.semester (
    semester_id text primary key,
    nama        text not null,
    dari        date not null,
    sampai      date not null check (sampai >= dari),
    active      boolean not null default true,
    created_at  timestamptz
);

create table if not exists absensi.raport_semester (
    semester_id   text not null references absensi.semester (semester_id),
    murid_id      text not null references absensi.murid (murid_id),
    kelas         text not null,
    catatan_guru  text not null default '',
    status        text not null check (status in ('draft', 'final')),
    finalized_at  timestamptz,
    finalized_by  text not null default '',
    snapshot_json text not null default '',
    primary key (semester_id, murid_id)
);
create index if not exists raport_semester_kelas on absensi.raport_semester (kelas, semester_id);

-- Kunci Data API Supabase: RLS aktif tanpa policy = tidak ada akses untuk anon/authenticated.
alter table absensi.settings          enable row level security;
alter table absensi.semester          enable row level security;
alter table absensi.raport_semester   enable row level security;
alter table absensi.session_defs      enable row level security;
alter table absensi.kelas             enable row level security;
alter table absensi.mapel             enable row level security;
alter table absensi.users             enable row level security;
alter table absensi.rates             enable row level security;
alter table absensi.session_instances enable row level security;
alter table absensi.attendance        enable row level security;
alter table absensi.attendance_requests enable row level security;
alter table absensi.attempts          enable row level security;
alter table absensi.payslips          enable row level security;
alter table absensi.audit_log         enable row level security;
alter table absensi.murid             enable row level security;
alter table absensi.jadwal_modul      enable row level security;
alter table absensi.pertemuan         enable row level security;
alter table absensi.absensi_murid     enable row level security;
alter table absensi.modul_template    enable row level security;
alter table absensi.isian_umum        enable row level security;
alter table absensi.setoran           enable row level security;
alter table absensi.murajaah_pr       enable row level security;
alter table absensi.ujian             enable row level security;
alter table absensi.raport            enable row level security;
