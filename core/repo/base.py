"""Interface repository. Logika bisnis hanya bergantung pada modul ini."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date

from core.models import (
    AbsensiMurid,
    Attempt,
    Attendance,
    AttendanceRequest,
    AuditEntry,
    IsianUmum,
    JadwalModul,
    ModulTemplate,
    MurajaahPR,
    Murid,
    NamedItem,
    Pertemuan,
    Payslip,
    Raport,
    RaportSemester,
    Semester,
    Rate,
    SessionDef,
    SessionInstance,
    Setoran,
    Settings,
    Ujian,
    User,
)

# Kolom per tabel (dipakai backend in-memory; skema Postgres ada di db/schema.sql).
SCHEMA: dict[str, list[str]] = {
    "settings": ["key", "value"],
    "session_defs": ["code", "name", "start_hhmm", "end_hhmm"],
    "kelas": ["name", "active", "guru_user_id"],
    "mapel": ["name", "active"],
    "users": ["user_id", "username", "name", "role", "pin_hash", "token_version", "active", "created_at"],
    "rates": ["user_id", "rate_per_meeting", "effective_from", "set_by", "set_at"],
    "session_instances": [
        "session_id", "date", "code", "scheduled_start", "scheduled_end", "opened_at", "opened_by", "closed_at",
    ],
    "attendance": [
        "attendance_id", "session_id", "date", "code", "user_id", "teacher_name", "kelas", "mapel",
        "scanned_at", "submitted_at", "lat", "lng", "accuracy_m", "distance_m", "status", "late_min",
        "rate_snapshot", "source", "voided", "void_reason", "voided_by", "ticket_id",
    ],
    "attendance_requests": [
        "request_id", "user_id", "teacher_name", "date", "code", "kelas", "mapel", "time_hhmm", "reason",
        "status", "created_at", "decided_at", "decided_by", "decision_note", "attendance_id",
    ],
    "attempts": ["ts", "user_id", "session_id", "reason", "distance_m", "accuracy_m", "detail"],
    "payslips": [
        "period", "user_id", "meetings", "gross", "take_home", "status", "finalized_at", "finalized_by",
        "snapshot_json",
    ],
    "murid": ["murid_id", "nama", "nis", "kelas", "level", "active", "created_at"],
    "jadwal_modul": ["kelas", "code", "modul", "template_id", "active"],
    "pertemuan": [
        "pertemuan_id", "kelas", "date", "code", "guru_user_id", "modul", "template_id", "template_version", "mode",
        "catatan_tajwid", "catatan_tahsin", "kelas_values_json", "created_at", "updated_at",
    ],
    "absensi_murid": ["pertemuan_id", "murid_id", "status", "catatan"],
    "modul_template": ["template_id", "version", "nama", "fields_json", "active"],
    "isian_umum": ["pertemuan_id", "murid_id", "values_json"],
    "setoran": [
        "pertemuan_id", "murid_id", "date", "level_snapshot", "dari_surat", "dari_ayat", "sampai_surat", "sampai_ayat",
        "jenis", "baris", "nilai_setoran", "nilai_murajaah", "catatan",
    ],
    "murajaah_pr": [
        "pr_id", "murid_id", "slot", "isi", "assigned_pertemuan_id", "status", "disetor_pertemuan_id", "disetor_baris",
        "diganti_pertemuan_id",
    ],
    "ujian": [
        "ujian_id", "murid_id", "kelas", "period", "date", "guru_user_id", "jumlah_soal", "nilai", "status",
        "soal_json", "created_at",
    ],
    "raport": [
        "period", "murid_id", "kelas", "level_awal", "level_akhir", "naik", "catatan_guru", "status", "finalized_at",
        "finalized_by", "snapshot_json",
    ],
    "semester": ["semester_id", "nama", "dari", "sampai", "active", "created_at"],
    "raport_semester": [
        "semester_id", "murid_id", "kelas", "catatan_guru", "status", "finalized_at", "finalized_by", "snapshot_json",
    ],
    "audit_log": ["ts", "actor", "action", "entity", "entity_id", "before_json", "after_json", "reason"],
}

DEFAULT_SESSION_DEFS = [
    SessionDef(code="S1", name="Sesi 1", start_hhmm="13:30", end_hhmm="15:45"),
    SessionDef(code="S2", name="Sesi 2", start_hhmm="16:15", end_hhmm="17:30"),
]
DEFAULT_KELAS = ["Utsman", "Aisyah", "Abu Bakar", "Khadijah", "Fatimah", "Hafsah", "Umar", "Ali"]
DEFAULT_MAPEL = ["Bahasa Arab", "Fikih", "Iqra", "Tahsin", "Tahfidz"]


class SettingsRepo(ABC):
    @abstractmethod
    def get(self) -> Settings: ...

    @abstractmethod
    def save(self, settings: Settings) -> None: ...


class MetaRepo(ABC):
    @abstractmethod
    def list_items(self, kind: str) -> list[NamedItem]:
        """kind = 'kelas' | 'mapel'."""

    @abstractmethod
    def save_items(self, kind: str, items: list[NamedItem]) -> None:
        """Upsert berdasarkan nama; tidak menghapus baris."""

    @abstractmethod
    def list_session_defs(self) -> list[SessionDef]: ...

    @abstractmethod
    def save_session_defs(self, defs: list[SessionDef]) -> None: ...


class UserRepo(ABC):
    @abstractmethod
    def list(self) -> list[User]: ...

    @abstractmethod
    def get(self, user_id: str) -> User | None: ...

    @abstractmethod
    def get_by_username(self, username: str) -> User | None: ...

    @abstractmethod
    def create(self, user: User) -> None: ...

    @abstractmethod
    def update(self, user: User) -> None: ...


class RateRepo(ABC):
    @abstractmethod
    def list_all(self) -> list[Rate]: ...

    @abstractmethod
    def list_for(self, user_id: str) -> list[Rate]: ...

    @abstractmethod
    def add(self, rate: Rate) -> None: ...


class SessionRepo(ABC):
    @abstractmethod
    def get(self, session_id: str) -> SessionInstance | None: ...

    @abstractmethod
    def find(self, d: date, code: str) -> SessionInstance | None: ...

    @abstractmethod
    def list_by_date(self, d: date) -> list[SessionInstance]: ...

    @abstractmethod
    def create(self, s: SessionInstance) -> None: ...

    @abstractmethod
    def update(self, s: SessionInstance) -> None: ...


@dataclass
class AttendanceFilter:
    date_from: date | None = None
    date_to: date | None = None
    user_id: str | None = None
    session_id: str | None = None
    include_voided: bool = True


class DuplicateAttendanceError(Exception):
    """Sudah ada baris valid (voided=false) untuk (session_id, user_id), atau ticket_id sudah dipakai."""


class AttendanceRepo(ABC):
    @abstractmethod
    def get(self, attendance_id: str) -> Attendance | None: ...

    @abstractmethod
    def list(self, f: AttendanceFilter | None = None) -> list[Attendance]: ...

    @abstractmethod
    def list_for_session_fresh(self, session_id: str) -> list[Attendance]:
        """Baca langsung dari storage (bukan cache) — untuk cek duplikat."""

    @abstractmethod
    def add(self, a: Attendance) -> None:
        """Raise DuplicateAttendanceError jika melanggar keunikan."""

    @abstractmethod
    def update(self, a: Attendance) -> None: ...


class DuplicateRequestError(Exception):
    """Sudah ada pengajuan pending untuk (user_id, date, code)."""


@dataclass
class RequestFilter:
    status: str | None = None
    user_id: str | None = None
    date_from: date | None = None
    limit: int = 200


class RequestRepo(ABC):
    @abstractmethod
    def get(self, request_id: str) -> AttendanceRequest | None: ...

    @abstractmethod
    def list(self, f: RequestFilter | None = None) -> list[AttendanceRequest]:
        """Terbaru (created_at) lebih dulu."""

    @abstractmethod
    def add(self, r: AttendanceRequest) -> None:
        """Raise DuplicateRequestError jika sudah ada pending untuk (user_id, date, code)."""

    @abstractmethod
    def update(self, r: AttendanceRequest) -> None: ...


class AttemptRepo(ABC):
    @abstractmethod
    def add(self, a: Attempt) -> None: ...

    @abstractmethod
    def recent(self, limit: int = 200) -> list[Attempt]:
        """Terbaru lebih dulu."""


class PayslipRepo(ABC):
    @abstractmethod
    def get(self, period: str, user_id: str) -> Payslip | None: ...

    @abstractmethod
    def list(self, period: str) -> list[Payslip]: ...

    @abstractmethod
    def upsert(self, p: Payslip) -> None: ...


class AuditRepo(ABC):
    @abstractmethod
    def add(self, e: AuditEntry) -> None: ...

    @abstractmethod
    def recent(self, limit: int = 200) -> list[AuditEntry]:
        """Terbaru lebih dulu."""


class KelasRepo(ABC):
    """Guru kelas (kolom kelas.guru_user_id). Daftar & status kelas tetap di MetaRepo."""

    @abstractmethod
    def guru_map(self) -> dict[str, str]:
        """{nama kelas: user_id guru kelas}; kelas tanpa guru tidak ada di peta."""

    @abstractmethod
    def set_guru(self, kelas: str, user_id: str | None) -> None:
        """Raise KeyError bila kelas tidak ada."""


class MuridRepo(ABC):
    @abstractmethod
    def list(self, kelas: str | None = None, include_inactive: bool = True) -> list[Murid]:
        """Urut nama."""

    @abstractmethod
    def get(self, murid_id: str) -> Murid | None: ...

    @abstractmethod
    def create(self, m: Murid) -> None: ...

    @abstractmethod
    def update(self, m: Murid) -> None: ...


class JadwalRepo(ABC):
    @abstractmethod
    def list(self, kelas: str | None = None) -> list[JadwalModul]: ...

    @abstractmethod
    def get(self, kelas: str, code: str) -> JadwalModul | None: ...

    @abstractmethod
    def upsert(self, j: JadwalModul) -> None: ...


class DuplicatePertemuanError(Exception):
    """Sudah ada pertemuan untuk (kelas, date, code)."""


@dataclass
class PertemuanFilter:
    kelas: str | None = None
    date_from: date | None = None
    date_to: date | None = None


class PertemuanRepo(ABC):
    @abstractmethod
    def get(self, pertemuan_id: str) -> Pertemuan | None: ...

    @abstractmethod
    def find(self, kelas: str, d: date, code: str) -> Pertemuan | None: ...

    @abstractmethod
    def get_many(self, pertemuan_ids: list[str]) -> list[Pertemuan]: ...

    @abstractmethod
    def list(self, f: PertemuanFilter | None = None) -> list[Pertemuan]:
        """Urut tanggal, kode sesi."""

    @abstractmethod
    def create(self, p: Pertemuan) -> None:
        """Raise DuplicatePertemuanError jika (kelas, date, code) sudah ada."""

    @abstractmethod
    def update(self, p: Pertemuan) -> None: ...


class AbsensiMuridRepo(ABC):
    @abstractmethod
    def list_for(self, pertemuan_ids: list[str]) -> list[AbsensiMurid]: ...

    @abstractmethod
    def upsert_many(self, rows: list[AbsensiMurid]) -> None:
        """Simpan sekaligus; kunci (pertemuan_id, murid_id). Tidak ada penghapusan."""


class DuplicateTemplateError(Exception):
    """Versi template yang sama sudah ada (dua perubahan bersamaan)."""


class TemplateRepo(ABC):
    @abstractmethod
    def list(self) -> list[ModulTemplate]:
        """Semua versi semua template, urut (template_id, version)."""

    @abstractmethod
    def add(self, t: ModulTemplate) -> None:
        """Tambah satu versi; DuplicateTemplateError bila (template_id, version) sudah ada."""

    @abstractmethod
    def set_active(self, template_id: str, active: bool) -> None:
        """Ubah `active` di semua versi template ini. Tidak ada penghapusan."""


class IsianUmumRepo(ABC):
    @abstractmethod
    def list_for(self, pertemuan_ids: list[str]) -> list[IsianUmum]: ...

    @abstractmethod
    def upsert_many(self, rows: list[IsianUmum]) -> None:
        """Simpan sekaligus (satu transaksi); kunci (pertemuan_id, murid_id)."""


class SetoranRepo(ABC):
    @abstractmethod
    def list_for(self, pertemuan_ids: list[str]) -> list[Setoran]: ...

    @abstractmethod
    def list_for_murid(self, murid_id: str, date_from: date | None = None, date_to: date | None = None) -> list[Setoran]:
        """Urut tanggal."""

    @abstractmethod
    def upsert_many(self, rows: list[Setoran]) -> None:
        """Simpan sekaligus; kunci (pertemuan_id, murid_id). Tidak ada penghapusan."""


class DuplicatePRError(Exception):
    """Melanggar keunikan PR: >1 PR aktif per (murid, slot), atau >1 PR per (pertemuan, murid, slot)."""


class MurajaahPRRepo(ABC):
    @abstractmethod
    def list_for(self, murid_ids: list[str], pertemuan_id: str | None = None) -> list[MurajaahPR]:
        """PR milik murid-murid ini. Bila pertemuan_id diisi: hanya yang aktif/diganti (belum disetor) atau yang
        diberikan/disetor di pertemuan itu — cukup untuk menampilkan satu pertemuan. Bila None: semua."""

    @abstractmethod
    def upsert_many(self, rows: list[MurajaahPR]) -> None:
        """Tulis berurutan dalam satu transaksi (urutan penting untuk indeks unik PR aktif).
        Raise DuplicatePRError bila melanggar keunikan."""


class DuplicateUjianError(Exception):
    """Melanggar keunikan ujian: >1 ujian final, atau >1 ujian berjalan, per (murid, periode)."""


@dataclass
class UjianFilter:
    kelas: str | None = None
    period: str | None = None
    murid_ids: list[str] | None = None
    status: str | None = None


class UjianRepo(ABC):
    @abstractmethod
    def get(self, ujian_id: str) -> Ujian | None: ...

    @abstractmethod
    def list(self, f: UjianFilter | None = None) -> list[Ujian]:
        """Urut waktu dibuat (lama → baru)."""

    @abstractmethod
    def create(self, u: Ujian) -> None:
        """Raise DuplicateUjianError bila sudah ada ujian final/berjalan lain untuk (murid, periode)."""

    @abstractmethod
    def update(self, u: Ujian) -> None:
        """Raise DuplicateUjianError bila perubahan status melanggar keunikan; KeyError bila tidak ada."""


class RaportRepo(ABC):
    @abstractmethod
    def get(self, period: str, murid_id: str) -> Raport | None: ...

    @abstractmethod
    def list(self, period: str | None = None, kelas: str | None = None,
             murid_ids: list[str] | None = None) -> list[Raport]:
        """Urut periode, murid_id."""

    @abstractmethod
    def upsert_many(self, rows: list[Raport]) -> None:
        """Simpan sekaligus (satu transaksi); kunci (period, murid_id). Tidak ada penghapusan."""


class SemesterRepo(ABC):
    @abstractmethod
    def get(self, semester_id: str) -> Semester | None: ...

    @abstractmethod
    def list(self, include_inactive: bool = True) -> list[Semester]:
        """Urut `dari`."""

    @abstractmethod
    def upsert(self, s: Semester) -> None: ...


class RaportSemesterRepo(ABC):
    @abstractmethod
    def get(self, semester_id: str, murid_id: str) -> RaportSemester | None: ...

    @abstractmethod
    def list(self, semester_id: str | None = None, kelas: str | None = None,
             murid_ids: list[str] | None = None) -> list[RaportSemester]:
        """Urut semester_id, murid_id."""

    @abstractmethod
    def upsert_many(self, rows: list[RaportSemester]) -> None:
        """Simpan sekaligus (satu transaksi); kunci (semester_id, murid_id). Tidak ada penghapusan."""


@dataclass
class Repository:
    settings: SettingsRepo
    meta: MetaRepo
    users: UserRepo
    rates: RateRepo
    sessions: SessionRepo
    attendance: AttendanceRepo
    requests: RequestRepo
    attempts: AttemptRepo
    payslips: PayslipRepo
    audit: AuditRepo
    kelas: KelasRepo
    murid: MuridRepo
    jadwal: JadwalRepo
    pertemuan: PertemuanRepo
    absensi_murid: AbsensiMuridRepo
    templates: TemplateRepo
    isian_umum: IsianUmumRepo
    setoran: SetoranRepo
    murajaah_pr: MurajaahPRRepo
    ujian: UjianRepo
    raport: RaportRepo
    semester: SemesterRepo
    raport_semester: RaportSemesterRepo
