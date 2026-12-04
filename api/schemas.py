"""Skema request/response API. Tidak pernah memuat pin_hash."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.kelas import PertemuanView
from core.models import Attendance, AttendanceRequest, JadwalModul, Murid, SessionInstance, User
from core.setoran import SetoranInput
from core.tahfidz import Takaran
from core.timeutil import period_label, to_iso, wib_hhmm
from core.umum import IsianInput

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")
CODE_RE = re.compile(r"^[A-Z0-9]{1,6}$")
HHMM_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- request ----------------------------------------------------------------


class LoginIn(Strict):
    username: str = Field(min_length=1, max_length=64)
    pin: str = Field(min_length=1, max_length=64)


class ScanIn(Strict):
    token: str = Field(min_length=1, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float = Field(ge=0, le=100_000)
    position_ts: float = Field(gt=0, description="position.timestamp (ms epoch, jam HP)")
    client_ts: float | None = Field(default=None, gt=0, description="Date.now() saat kirim (ms, jam HP)")


class ConfirmIn(Strict):
    """Konfirmasi kehadiran tanpa QR (fallback): sesi dipilih langsung, lokasi tetap wajib."""

    session_id: str = Field(min_length=1, max_length=64)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float = Field(ge=0, le=100_000)
    position_ts: float = Field(gt=0, description="position.timestamp (ms epoch, jam HP)")
    client_ts: float | None = Field(default=None, gt=0, description="Date.now() saat kirim (ms, jam HP)")


class SubmitIn(Strict):
    ticket: str = Field(min_length=1, max_length=2000)
    kelas: str = Field(min_length=1, max_length=64)
    mapel: str = Field(min_length=1, max_length=64)


class OpenSessionIn(Strict):
    code: str

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        if not CODE_RE.match(v):
            raise ValueError("kode sesi tidak valid")
        return v


class UserCreateIn(Strict):
    username: str
    name: str = Field(min_length=1, max_length=100)
    role: str = "guru"
    pin: str = Field(min_length=6, max_length=64)
    rate_per_meeting: int | None = Field(default=None, ge=0, le=100_000_000)
    effective_from: date | None = None

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = v.lower()
        if not USERNAME_RE.match(v):
            raise ValueError("username 3–32 karakter: huruf kecil, angka, titik, minus, garis bawah")
        return v

    @field_validator("role")
    @classmethod
    def _role(cls, v: str) -> str:
        if v not in ("admin", "guru"):
            raise ValueError("role harus admin atau guru")
        return v


class UserPatchIn(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    active: bool | None = None


class ResetPinIn(Strict):
    pin: str = Field(min_length=6, max_length=64)


class RateIn(Strict):
    rate_per_meeting: int = Field(ge=0, le=100_000_000)
    effective_from: date


class SettingsIn(Strict):
    madrasah_name: str = Field(min_length=1, max_length=120)
    tahun_ajaran: str = Field(default="", max_length=40)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    radius_m: float = Field(gt=0, le=5000)
    max_accuracy_m: float = Field(gt=0, le=5000)
    qr_rotate_sec: int = Field(ge=10, le=300)
    grace_min: int = Field(ge=0, le=180)
    early_open_min: int = Field(ge=0, le=180)
    allow_button_checkin: bool = False
    auto_open_sessions: bool = False
    request_max_days: int = Field(default=7, ge=0, le=31)


class NamedItemIn(Strict):
    name: str = Field(min_length=1, max_length=64)
    active: bool = True


class NamedItemsIn(Strict):
    items: list[NamedItemIn] = Field(max_length=200)


class SessionDefIn(Strict):
    code: str
    name: str = Field(min_length=1, max_length=40)
    start_hhmm: str
    end_hhmm: str

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        if not CODE_RE.match(v):
            raise ValueError("kode sesi 1–6 huruf besar/angka")
        return v

    @field_validator("start_hhmm", "end_hhmm")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not HHMM_RE.match(v):
            raise ValueError("format jam HH:MM")
        return v


class SessionDefsIn(Strict):
    items: list[SessionDefIn] = Field(min_length=1, max_length=6)


class ManualIn(Strict):
    user_id: str = Field(min_length=1, max_length=64)
    date: date
    code: str
    kelas: str = Field(min_length=1, max_length=64)
    mapel: str = Field(min_length=1, max_length=64)
    time: str | None = None
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("time")
    @classmethod
    def _time(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        if not HHMM_RE.match(v):
            raise ValueError("format jam HH:MM")
        return v


class ReasonIn(Strict):
    reason: str = Field(min_length=1, max_length=500)


class RequestIn(Strict):
    """Pengajuan absen susulan oleh guru."""

    date: date
    code: str = Field(min_length=1, max_length=6)
    kelas: str = Field(min_length=1, max_length=64)
    mapel: str = Field(min_length=1, max_length=64)
    time: str | None = None
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("time")
    @classmethod
    def _time(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        if not HHMM_RE.match(v):
            raise ValueError("format jam HH:MM")
        return v


class NoteIn(Strict):
    note: str = Field(default="", max_length=500)


# --- kelas, murid, pertemuan ------------------------------------------------


class MuridCreateIn(Strict):
    nama: str = Field(min_length=1, max_length=100)
    kelas: str = Field(min_length=1, max_length=64)
    nis: str = Field(default="", max_length=32)
    level: int = Field(default=1, ge=1, le=15)


class MuridPatchIn(Strict):
    nama: str | None = Field(default=None, min_length=1, max_length=100)
    nis: str | None = Field(default=None, max_length=32)
    kelas: str | None = Field(default=None, min_length=1, max_length=64)
    active: bool | None = None


class LevelIn(Strict):
    level: int = Field(ge=1, le=15)
    reason: str = Field(min_length=1, max_length=500)


class GuruKelasIn(Strict):
    user_id: str | None = Field(default=None, max_length=64)  # null = lepas guru kelas


class JadwalIn(Strict):
    modul: Literal["tahfidz", "template"]
    active: bool = True
    template_id: str | None = Field(default=None, max_length=64)  # hanya modul 'template'; null = absensi saja


class TemplateFieldIn(Strict):
    """Satu kolom template. Aturan lengkap (tipe, opsi, batas, kunci stabil) dicek di core/template.py."""

    key: str | None = Field(default=None, max_length=8)  # kosong = kolom baru
    label: str = Field(min_length=1, max_length=60)
    tipe: Literal["teks", "angka", "pilihan", "predikat"]
    scope: Literal["murid", "kelas"] = "murid"
    wajib: bool = False
    opsi: list[str] = Field(default_factory=list, max_length=40)
    min: float | None = None
    max: float | None = None


class TemplateIn(Strict):
    nama: str = Field(min_length=1, max_length=80)
    fields: list[TemplateFieldIn] = Field(min_length=1, max_length=40)


class TemplateActiveIn(Strict):
    active: bool


class MarkIn(Strict):
    murid_id: str = Field(min_length=1, max_length=64)
    status: Literal["H", "S", "I", "A"]
    catatan: str = Field(default="", max_length=1000)


PredikatIn = Literal["mumtaz", "jayyid", "maqbul", "rasib"]


class TakaranIn(Strict):
    """Batas kolom (baris 0–14, halaman 0–1, dst.) dicek di core/tahfidz.py agar pesannya jelas."""

    juz: int = Field(default=0, ge=0, le=1000)
    lembar: int = Field(default=0, ge=0, le=10000)
    halaman: int = Field(default=0, ge=0, le=1000)
    baris: int = Field(default=0, ge=0, le=10000)

    def to_core(self) -> Takaran:
        return Takaran(self.juz, self.lembar, self.halaman, self.baris)


class PRSetorIn(Strict):
    pr_id: str = Field(min_length=1, max_length=64)
    takaran: TakaranIn | None = None  # null = PR ini belum disetor


class SetoranIn(Strict):
    """Keadaan lengkap isian setoran satu murid (bukan tambalan)."""

    murid_id: str = Field(min_length=1, max_length=64)
    jenis: Literal["ziyadah", "ulang"] = "ziyadah"
    dari_surat: int | None = Field(default=None, ge=1, le=114)
    dari_ayat: int | None = Field(default=None, ge=1, le=286)
    sampai_surat: int | None = Field(default=None, ge=1, le=114)
    sampai_ayat: int | None = Field(default=None, ge=1, le=286)
    takaran: TakaranIn = Field(default_factory=TakaranIn)
    nilai_setoran: PredikatIn | None = None
    nilai_murajaah: PredikatIn | None = None
    catatan: str = Field(default="", max_length=1000)
    pr_setor: list[PRSetorIn] = Field(default_factory=list, max_length=3)
    pr_next: list[str] = Field(default_factory=list, max_length=3)

    @field_validator("pr_next")
    @classmethod
    def _pr_next(cls, v: list[str]) -> list[str]:
        if any(len(x) > 200 for x in v):
            raise ValueError("isi PR maksimal 200 karakter")
        return v

    def to_core(self) -> SetoranInput:
        return SetoranInput(
            murid_id=self.murid_id, jenis=self.jenis, dari_surat=self.dari_surat, dari_ayat=self.dari_ayat,
            sampai_surat=self.sampai_surat, sampai_ayat=self.sampai_ayat, takaran=self.takaran.to_core(),
            nilai_setoran=self.nilai_setoran, nilai_murajaah=self.nilai_murajaah, catatan=self.catatan,
            pr_setor={x.pr_id: x.takaran.to_core() if x.takaran else None for x in self.pr_setor},
            pr_next=list(self.pr_next))


IsianValue = str | int | float | None


class IsianIn(Strict):
    """Keadaan lengkap kolom per murid (modul umum); `values` kosong = kosongkan isian murid itu."""

    murid_id: str = Field(min_length=1, max_length=64)
    values: dict[str, IsianValue] = Field(default_factory=dict, max_length=40)

    def to_core(self) -> IsianInput:
        return IsianInput(self.murid_id, dict(self.values))


class PertemuanIn(Strict):
    mode: Literal["setoran", "tajwid", "umum"] | None = None
    catatan_tajwid: str | None = Field(default=None, max_length=1000)
    catatan_tahsin: str | None = Field(default=None, max_length=1000)
    absensi: list[MarkIn] = Field(default_factory=list, max_length=300)
    setoran: list[SetoranIn] = Field(default_factory=list, max_length=300)
    isian: list[IsianIn] = Field(default_factory=list, max_length=300)  # modul umum: kolom per murid
    kelas_values: dict[str, IsianValue] | None = Field(default=None, max_length=40)  # modul umum: kolom per kelas


class PertemuanAdminIn(PertemuanIn):
    reason: str = Field(min_length=1, max_length=500)


class SoalIn(Strict):
    """Satu soal ujian: surat & ayat awal (validasi daftar surat ada di core/ujian.py)."""

    surat: int = Field(ge=1, le=114)
    ayat: int = Field(ge=1, le=286)


class UjianStartIn(Strict):
    murid_id: str = Field(min_length=1, max_length=64)
    soal: list[SoalIn] = Field(min_length=1, max_length=40)
    period: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")


class KlikIn(Strict):
    soal: int = Field(ge=1, le=40)
    jenis: Literal["salah", "tahu"]


class UjianKlikIn(Strict):
    """Keadaan lengkap urutan klik (bukan tambalan) — aman dikirim ulang bila koneksi putus."""

    klik: list[KlikIn] = Field(default_factory=list, max_length=2000)


class UjianFinishIn(Strict):
    klik: list[KlikIn] | None = Field(default=None, max_length=2000)  # null = pakai klik yang sudah tersimpan


class UjianReasonIn(Strict):
    reason: str = Field(default="", max_length=500)


class RaportCatatanIn(Strict):
    murid_id: str = Field(min_length=1, max_length=64)
    catatan: str = Field(default="", max_length=2000)


class RaportFinalizeIn(Strict):
    murid_ids: list[str] | None = Field(default=None, max_length=200)  # None = semua murid yang belum final


class RaportReopenIn(Strict):
    murid_ids: list[str] | None = Field(default=None, max_length=200)  # None = semua raport final di kelas itu
    reason: str = Field(default="", max_length=500)



class SemesterIn(Strict):
    nama: str = Field(min_length=1, max_length=80)
    dari: date
    sampai: date
    active: bool = True


# --- response ---------------------------------------------------------------


def user_out(u: User) -> dict:
    return {
        "user_id": u.user_id,
        "username": u.username,
        "name": u.name,
        "role": u.role,
        "active": u.active,
        "created_at": to_iso(u.created_at),
    }


def session_out(s: SessionInstance, names: dict[str, str] | None = None) -> dict:
    return {
        "session_id": s.session_id,
        "date": s.date.isoformat(),
        "code": s.code,
        "name": (names or {}).get(s.code, s.code),
        "scheduled_start": to_iso(s.scheduled_start),
        "scheduled_end": to_iso(s.scheduled_end),
        "start_hhmm": wib_hhmm(s.scheduled_start),
        "end_hhmm": wib_hhmm(s.scheduled_end),
        "opened_at": to_iso(s.opened_at) if s.opened_at else None,
        "closed_at": to_iso(s.closed_at) if s.closed_at else None,
        "is_open": s.is_open,
    }


def attendance_out(a: Attendance, admin: bool = False) -> dict:
    out = {
        "attendance_id": a.attendance_id,
        "session_id": a.session_id,
        "date": a.date.isoformat(),
        "code": a.code,
        "user_id": a.user_id,
        "teacher_name": a.teacher_name,
        "kelas": a.kelas,
        "mapel": a.mapel,
        "scanned_at": to_iso(a.scanned_at),
        "submitted_at": to_iso(a.submitted_at),
        "time_hhmm": wib_hhmm(a.scanned_at),
        "status": a.status,
        "late_min": a.late_min,
        "rate_snapshot": a.rate_snapshot,
        "source": a.source,
        "voided": a.voided,
    }
    if admin:
        out.update(
            lat=a.lat, lng=a.lng, accuracy_m=a.accuracy_m, distance_m=a.distance_m,
            void_reason=a.void_reason, voided_by=a.voided_by,
        )
    return out


def request_out(r: AttendanceRequest, names: dict[str, str] | None = None) -> dict:
    return {
        "request_id": r.request_id,
        "user_id": r.user_id,
        "teacher_name": r.teacher_name,
        "date": r.date.isoformat(),
        "code": r.code,
        "session_name": (names or {}).get(r.code, r.code),
        "kelas": r.kelas,
        "mapel": r.mapel,
        "time_hhmm": r.time_hhmm or None,
        "reason": r.reason,
        "status": r.status,
        "created_at": to_iso(r.created_at),
        "decided_at": to_iso(r.decided_at) if r.decided_at else None,
        "decision_note": r.decision_note,
        "attendance_id": r.attendance_id or None,
    }


def murid_out(m: Murid) -> dict:
    return {"murid_id": m.murid_id, "nama": m.nama, "nis": m.nis, "kelas": m.kelas, "level": m.level,
            "active": m.active, "created_at": to_iso(m.created_at)}


def jadwal_out(j: JadwalModul, names: dict[str, str] | None = None) -> dict:
    return {"kelas": j.kelas, "code": j.code, "session_name": (names or {}).get(j.code, j.code), "modul": j.modul,
            "active": j.active, "template_id": j.template_id}


def pertemuan_out(v: PertemuanView) -> dict:
    return {
        "kelas": v.kelas, "date": v.date.isoformat(), "code": v.code, "session_name": v.session_name,
        "modul": v.modul, "mode": v.mode, "catatan_tajwid": v.catatan_tajwid, "catatan_tahsin": v.catatan_tahsin,
        "exists": v.exists, "editable": v.editable,
        "edit_deadline": v.edit_deadline.isoformat() if v.edit_deadline else None,
        "filled": v.filled, "total": v.total,
        "raport_final": sorted(v.raport_final), "header_locked": v.header_locked, "umum": v.umum,
        "murid": [{"murid_id": r.murid.murid_id, "nama": r.murid.nama, "nis": r.murid.nis, "level": r.murid.level,
                   "active": r.murid.active, "kelas": r.murid.kelas, "status": r.status, "catatan": r.catatan,
                   "setoran": v.tahfidz.get(r.murid.murid_id) if v.tahfidz is not None else None,
                   "isian": (v.umum["isian"].get(r.murid.murid_id) if v.umum is not None else None)}
                  for r in v.rows],
    }


def murid_detail_out(d: dict) -> dict:
    return {**d, "murid": murid_out(d["murid"]), "period_label": period_label(d["period"])}


def murid_profil_out(d: dict) -> dict:
    """Profil murid (tahap 4) sudah berupa dict polos; `items`/`ringkasan` dari riwayat setoran ikut serta."""
    return d
