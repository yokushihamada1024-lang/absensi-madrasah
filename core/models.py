"""Model domain (pydantic v2) dan error aplikasi."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Role = Literal["admin", "guru"]
Status = Literal["on_time", "late"]
Source = Literal["scan", "manual", "button"]  # button = konfirmasi tanpa QR (fallback)
RequestStatus = Literal["pending", "approved", "rejected"]
Modul = Literal["tahfidz", "template"]  # modul sesi di jadwal_modul; 'template' = modul umum (tahap 6)
ModePertemuan = Literal["setoran", "tajwid", "umum"]
StatusMurid = Literal["H", "S", "I", "A"]  # Hadir, Sakit, Izin, Alpa
JenisSetoran = Literal["ziyadah", "ulang"]  # ulang = setoran ulang hafalan lama (nilainya masuk murajaah)
Predikat = Literal["mumtaz", "jayyid", "maqbul", "rasib"]
StatusPR = Literal["aktif", "disetor", "diganti", "batal"]
StatusUjian = Literal["berjalan", "final", "dibatalkan"]


class AppError(Exception):
    """Error bisnis dengan kode stabil yang dipetakan ke HTTP oleh lapisan API."""

    def __init__(self, code: str, message: str, status: int = 400, **extra: Any) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra


class Settings(BaseModel):
    madrasah_name: str = "Madrasah"
    tahun_ajaran: str = ""  # teks bebas di kop raport, mis. "Ke-2" atau "2026/2027"; kosong = tidak ditampilkan
    lat: float | None = None
    lng: float | None = None
    radius_m: float = Field(100, gt=0, le=5000)
    max_accuracy_m: float = Field(75, gt=0, le=5000)
    qr_rotate_sec: int = Field(30, ge=10, le=300)
    grace_min: int = Field(5, ge=0, le=180)
    early_open_min: int = Field(20, ge=0, le=180)
    allow_button_checkin: bool = False  # fallback: absen tanpa QR, tetap wajib di dalam radius
    auto_open_sessions: bool = False  # fallback: sesi dibuka sistem sesuai jadwal bila admin belum membuka
    request_max_days: int = Field(7, ge=0, le=31)  # absen susulan: guru boleh mengajukan s.d. H-N; 0 = nonaktif
    timezone: str = "Asia/Jakarta"

    @field_validator("lat")
    @classmethod
    def _lat(cls, v: float | None) -> float | None:
        if v is not None and not -90 <= v <= 90:
            raise ValueError("lat harus di antara -90 dan 90")
        return v

    @field_validator("lng")
    @classmethod
    def _lng(cls, v: float | None) -> float | None:
        if v is not None and not -180 <= v <= 180:
            raise ValueError("lng harus di antara -180 dan 180")
        return v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        if v != "Asia/Jakarta":
            raise ValueError("hanya Asia/Jakarta yang didukung")
        return v

    @property
    def location_set(self) -> bool:
        return self.lat is not None and self.lng is not None


class SessionDef(BaseModel):
    code: str
    name: str
    start_hhmm: str
    end_hhmm: str


class NamedItem(BaseModel):
    name: str
    active: bool = True


class User(BaseModel):
    user_id: str
    username: str
    name: str
    role: Role
    pin_hash: str
    token_version: int = 0
    active: bool = True
    created_at: datetime


class Rate(BaseModel):
    user_id: str
    rate_per_meeting: int
    effective_from: date
    set_by: str
    set_at: datetime


class SessionInstance(BaseModel):
    session_id: str
    date: date
    code: str
    scheduled_start: datetime
    scheduled_end: datetime
    opened_at: datetime | None = None
    opened_by: str = ""
    closed_at: datetime | None = None

    @property
    def is_open(self) -> bool:
        return self.opened_at is not None and self.closed_at is None


class Attendance(BaseModel):
    attendance_id: str
    session_id: str
    date: date
    code: str
    user_id: str
    teacher_name: str
    kelas: str
    mapel: str
    scanned_at: datetime
    submitted_at: datetime
    lat: float | None = None
    lng: float | None = None
    accuracy_m: float | None = None
    distance_m: float | None = None
    status: Status
    late_min: int = 0
    rate_snapshot: int = 0
    source: Source = "scan"
    voided: bool = False
    void_reason: str = ""
    voided_by: str = ""
    ticket_id: str = ""


class AttendanceRequest(BaseModel):
    """Pengajuan absen susulan oleh guru (lupa absen). Disetujui admin → baris attendance source=manual."""

    request_id: str
    user_id: str
    teacher_name: str
    date: date
    code: str
    kelas: str
    mapel: str
    time_hhmm: str = ""  # kosong = jam mulai sesi
    reason: str
    status: RequestStatus = "pending"
    created_at: datetime
    decided_at: datetime | None = None
    decided_by: str = ""
    decision_note: str = ""
    attendance_id: str = ""


class Attempt(BaseModel):
    ts: datetime
    user_id: str
    session_id: str = ""
    reason: str
    distance_m: float | None = None
    accuracy_m: float | None = None
    detail: str = ""


class Payslip(BaseModel):
    period: str
    user_id: str
    meetings: int
    gross: int
    take_home: int
    status: Literal["draft", "final"]
    finalized_at: datetime | None = None
    finalized_by: str = ""
    snapshot_json: str = ""


class AuditEntry(BaseModel):
    ts: datetime
    actor: str
    action: str
    entity: str
    entity_id: str
    before_json: str = ""
    after_json: str = ""
    reason: str = ""


class Murid(BaseModel):
    murid_id: str
    nama: str
    nis: str = ""
    kelas: str
    level: int = Field(1, ge=1, le=15)  # level tahfidz 1–15
    active: bool = True
    created_at: datetime


class JadwalModul(BaseModel):
    """Pemetaan (kelas, kode sesi) → modul. Tidak dihapus; nonaktif lewat active=False."""

    kelas: str
    code: str
    modul: Modul
    template_id: str | None = None  # dipakai tahap 6
    active: bool = True


class Pertemuan(BaseModel):
    """Wadah semua isian satu (kelas, tanggal, sesi)."""

    pertemuan_id: str
    kelas: str
    date: date
    code: str
    guru_user_id: str
    modul: Modul
    template_id: str | None = None
    template_version: int | None = None
    mode: ModePertemuan = "setoran"
    catatan_tajwid: str = ""
    catatan_tahsin: str = ""
    kelas_values_json: str = ""
    created_at: datetime
    updated_at: datetime


class AbsensiMurid(BaseModel):
    pertemuan_id: str
    murid_id: str
    status: StatusMurid
    catatan: str = ""


class ModulTemplate(BaseModel):
    """Satu VERSI template modul umum (blueprint §4, §7). Mengubah template menambah baris versi baru; isian lama tetap
    memakai versi saat diisi (`Pertemuan.template_version`). `active` sama di semua versi satu template."""

    template_id: str
    version: int = Field(ge=1)
    nama: str
    fields_json: str  # daftar kolom (core/template.py)
    active: bool = True


class IsianUmum(BaseModel):
    """Isian kolom per murid satu pertemuan modul umum; `values_json` kosong = tidak ada isian."""

    pertemuan_id: str
    murid_id: str
    values_json: str = ""


class Setoran(BaseModel):
    """Input mentah guru untuk satu murid di satu pertemuan setoran (blueprint §3.1, §7).

    Nilai efektif (auto-Maqbul/konversi) tidak disimpan: selalu dihitung core/tahfidz.py dari baris-baris ini.
    """

    pertemuan_id: str
    murid_id: str
    date: date
    level_snapshot: int  # level murid saat setoran pertama kali diisi = minimal baris
    dari_surat: int | None = None
    dari_ayat: int | None = None
    sampai_surat: int | None = None
    sampai_ayat: int | None = None
    jenis: JenisSetoran = "ziyadah"
    baris: int = Field(0, ge=0)  # total baris (juz×300 + lembar×30 + halaman×15 + baris)
    nilai_setoran: Predikat | None = None  # ziyadah → rata ziyadah; ulang → rata murajaah
    nilai_murajaah: Predikat | None = None  # nilai gabungan PR1–3
    catatan: str = ""


class MurajaahPR(BaseModel):
    """Satu PR murajaah (slot 1–3) yang diberikan di pertemuan `assigned_pertemuan_id` (blueprint §3.4).

    Yang diisi guru: isi, slot, setoran (disetor_*), dan batal. Status aktif/diganti diturunkan ulang oleh
    core/tahfidz.py::derive_pr_status setiap kali PR murid berubah, lalu disimpan.
    """

    pr_id: str
    murid_id: str
    slot: int = Field(ge=1, le=3)
    isi: str
    assigned_pertemuan_id: str
    status: StatusPR = "aktif"
    disetor_pertemuan_id: str | None = None
    disetor_baris: int | None = Field(default=None, ge=0)  # total baris PR ini saat disetor
    diganti_pertemuan_id: str | None = None  # pertemuan tempat PR ini digantikan PR baru (status diganti)


class Ujian(BaseModel):
    """Ujian akhir bulan satu murid (blueprint §3.5, §7). Nilai dihitung core/ujian.py dari `soal_json`
    (soal + urutan klik); `nilai` hanya terisi saat status final. Ujian lama tidak dihapus: status dibatalkan."""

    ujian_id: str
    murid_id: str
    kelas: str
    period: str  # YYYY-MM
    date: date
    guru_user_id: str
    jumlah_soal: int = Field(ge=1)
    nilai: Decimal | None = None
    status: StatusUjian = "berjalan"
    soal_json: str = ""
    created_at: datetime


class Semester(BaseModel):
    """Rentang semester yang diatur admin (raport semester). Bulan-bulan semester = bulan kalender yang tersentuh
    rentang `dari`–`sampai`; raport semester merangkum raport bulanan final bulan-bulan itu."""

    semester_id: str
    nama: str = Field(min_length=1, max_length=80)
    dari: date
    sampai: date
    active: bool = True
    created_at: datetime | None = None


class RaportSemester(BaseModel):
    """Raport semester satu murid. Sama dengan raport bulanan: draft dihitung dari raport bulanan final, final =
    `snapshot_json` dibekukan; buka kembali oleh guru kelas/admin dengan alasan. Tidak mengubah level."""

    semester_id: str
    murid_id: str
    kelas: str
    catatan_guru: str = ""
    status: Literal["draft", "final"] = "draft"
    finalized_at: datetime | None = None
    finalized_by: str = ""
    snapshot_json: str = ""


class Raport(BaseModel):
    """Raport bulanan satu murid (blueprint §6, §7). Baris dibuat saat guru menyimpan catatan atau memfinalisasi.

    Draft = dihitung langsung dari data (snapshot diabaikan). Final = `snapshot_json` dibekukan; `level_awal` →
    `level_akhir` adalah perubahan level yang diterapkan saat finalisasi (`naik` = level benar-benar bertambah).
    Buka kembali → status draft (snapshot lama tetap tersimpan sampai finalisasi berikutnya)."""

    period: str  # YYYY-MM
    murid_id: str
    kelas: str
    level_awal: int = Field(ge=1, le=15)
    level_akhir: int = Field(ge=1, le=15)
    naik: bool = False
    catatan_guru: str = ""
    status: Literal["draft", "final"] = "draft"
    finalized_at: datetime | None = None
    finalized_by: str = ""
    snapshot_json: str = ""
