"""Implementasi entitas repository di atas *table backend* generik (baris = dict[str, str]).

Dipakai oleh InMemoryRepository (test & mode dev). Produksi memakai core/repo/postgres.py.
"""

from __future__ import annotations

import types
import typing
from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from datetime import date, datetime
from typing import Any, TypeVar

from pydantic import BaseModel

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
from core.repo.base import (
    SCHEMA,
    AbsensiMuridRepo,
    AttemptRepo,
    AttendanceFilter,
    AttendanceRepo,
    AuditRepo,
    DuplicateAttendanceError,
    DuplicatePertemuanError,
    DuplicatePRError,
    DuplicateRequestError,
    DuplicateTemplateError,
    DuplicateUjianError,
    IsianUmumRepo,
    JadwalRepo,
    KelasRepo,
    MetaRepo,
    MurajaahPRRepo,
    MuridRepo,
    PayslipRepo,
    PertemuanFilter,
    PertemuanRepo,
    RaportRepo,
    RaportSemesterRepo,
    SemesterRepo,
    RateRepo,
    Repository,
    RequestFilter,
    RequestRepo,
    SessionRepo,
    SetoranRepo,
    SettingsRepo,
    TemplateRepo,
    UjianFilter,
    UjianRepo,
    UserRepo,
)
from core.timeutil import to_iso

Row = tuple[int, dict[str, str]]  # (nomor baris di sheet, nilai)
M = TypeVar("M", bound=BaseModel)

class TableBackend(ABC):
    @abstractmethod
    def rows(self, tab: str, fresh: bool = False) -> list[Row]: ...

    @abstractmethod
    def write_lock(self) -> AbstractContextManager:
        """Lock untuk operasi baca-lalu-tulis yang harus atomik."""

    @abstractmethod
    def append(self, tab: str, values: dict[str, str]) -> int:
        """Tambah baris; kembalikan nomor baris."""

    @abstractmethod
    def update(self, tab: str, rownum: int, values: dict[str, str], key_col: str) -> None:
        """Tulis ulang baris rownum. Wajib memverifikasi values[key_col] masih sama di baris itu."""


# --- Serialisasi ----------------------------------------------------------


def _ser(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, datetime):
        return to_iso(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return repr(round(v, 7))
    return str(v)


def to_row(m: BaseModel) -> dict[str, str]:
    return {k: _ser(getattr(m, k)) for k in type(m).model_fields}


def _optional(annotation: Any) -> bool:
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        return type(None) in typing.get_args(annotation)
    return False


def from_row(cls: type[M], row: dict[str, str]) -> M:
    data: dict[str, Any] = {}
    for name, field in cls.model_fields.items():
        raw = row.get(name, "")
        raw = "" if raw is None else str(raw)
        if raw == "":
            if _optional(field.annotation):
                data[name] = None
            elif field.is_required():
                data[name] = raw
            continue
        data[name] = raw
    return cls.model_validate(data)


# --- Implementasi entitas -------------------------------------------------


class _Base:
    def __init__(self, b: TableBackend) -> None:
        self.b = b


class TSettingsRepo(_Base, SettingsRepo):
    def get(self) -> Settings:
        kv = {r["key"]: r["value"] for _, r in self.b.rows("settings") if r.get("key")}
        return from_row(Settings, kv)

    def save(self, settings: Settings) -> None:
        existing = {r["key"]: (n, r) for n, r in self.b.rows("settings", fresh=True) if r.get("key")}
        for k, v in to_row(settings).items():
            vals = {"key": k, "value": v}
            if k in existing:
                n, old = existing[k]
                if old.get("value") != v:
                    self.b.update("settings", n, vals, "key")
            else:
                self.b.append("settings", vals)


class TMetaRepo(_Base, MetaRepo):
    def list_items(self, kind: str) -> list[NamedItem]:
        assert kind in ("kelas", "mapel")
        return [from_row(NamedItem, r) for _, r in self.b.rows(kind) if r.get("name")]

    def save_items(self, kind: str, items: list[NamedItem]) -> None:
        assert kind in ("kelas", "mapel")
        existing = {r["name"]: (n, r) for n, r in self.b.rows(kind, fresh=True) if r.get("name")}
        for it in items:
            vals = to_row(it)
            if it.name in existing:
                n, old = existing[it.name]
                if old.get("active") != vals["active"]:
                    self.b.update(kind, n, {**old, **vals}, "name")  # jaga kolom lain (mis. guru_user_id)
            else:
                self.b.append(kind, vals)

    def list_session_defs(self) -> list[SessionDef]:
        return [from_row(SessionDef, r) for _, r in self.b.rows("session_defs") if r.get("code")]

    def save_session_defs(self, defs: list[SessionDef]) -> None:
        existing = {r["code"]: (n, r) for n, r in self.b.rows("session_defs", fresh=True) if r.get("code")}
        for d in defs:
            vals = to_row(d)
            if d.code in existing:
                n, old = existing[d.code]
                if old != vals:
                    self.b.update("session_defs", n, vals, "code")
            else:
                self.b.append("session_defs", vals)


class _Keyed(_Base):
    tab: str
    key: str
    model: type[BaseModel]

    def _all(self, fresh: bool = False) -> list[tuple[int, Any]]:
        return [(n, from_row(self.model, r)) for n, r in self.b.rows(self.tab, fresh) if r.get(self.key)]

    def _find_row(self, key_val: str) -> int:
        for n, r in self.b.rows(self.tab):
            if r.get(self.key) == key_val:
                return n
        for n, r in self.b.rows(self.tab, fresh=True):
            if r.get(self.key) == key_val:
                return n
        raise KeyError(f"{self.tab}: {key_val} tidak ditemukan")

    def _update(self, m: BaseModel) -> None:
        key_val = getattr(m, self.key)
        self.b.update(self.tab, self._find_row(key_val), to_row(m), self.key)


class TUserRepo(_Keyed, UserRepo):
    tab, key, model = "users", "user_id", User

    def list(self) -> list[User]:
        return [u for _, u in self._all()]

    def get(self, user_id: str) -> User | None:
        return next((u for u in self.list() if u.user_id == user_id), None)

    def get_by_username(self, username: str) -> User | None:
        un = username.strip().lower()
        return next((u for u in self.list() if u.username.lower() == un), None)

    def create(self, user: User) -> None:
        self.b.append(self.tab, to_row(user))

    def update(self, user: User) -> None:
        self._update(user)


class TRateRepo(_Base, RateRepo):
    def list_all(self) -> list[Rate]:
        return [from_row(Rate, r) for _, r in self.b.rows("rates") if r.get("user_id")]

    def list_for(self, user_id: str) -> list[Rate]:
        return [r for r in self.list_all() if r.user_id == user_id]

    def add(self, rate: Rate) -> None:
        self.b.append("rates", to_row(rate))


class TSessionRepo(_Keyed, SessionRepo):
    tab, key, model = "session_instances", "session_id", SessionInstance

    def _list(self) -> list[SessionInstance]:
        return [s for _, s in self._all()]

    def get(self, session_id: str) -> SessionInstance | None:
        return next((s for s in self._list() if s.session_id == session_id), None)

    def find(self, d: date, code: str) -> SessionInstance | None:
        return next((s for s in self._list() if s.date == d and s.code == code), None)

    def list_by_date(self, d: date) -> list[SessionInstance]:
        return [s for s in self._list() if s.date == d]

    def create(self, s: SessionInstance) -> None:
        self.b.append(self.tab, to_row(s))

    def update(self, s: SessionInstance) -> None:
        self._update(s)


class TAttendanceRepo(_Keyed, AttendanceRepo):
    tab, key, model = "attendance", "attendance_id", Attendance

    def get(self, attendance_id: str) -> Attendance | None:
        return next((a for _, a in self._all() if a.attendance_id == attendance_id), None)

    def list(self, f: AttendanceFilter | None = None) -> list[Attendance]:
        f = f or AttendanceFilter()
        out = []
        for _, a in self._all():
            if f.date_from and a.date < f.date_from:
                continue
            if f.date_to and a.date > f.date_to:
                continue
            if f.user_id and a.user_id != f.user_id:
                continue
            if f.session_id and a.session_id != f.session_id:
                continue
            if not f.include_voided and a.voided:
                continue
            out.append(a)
        return out

    def list_for_session_fresh(self, session_id: str) -> list[Attendance]:
        return [from_row(Attendance, r) for _, r in self.b.rows(self.tab, fresh=True)
                if r.get("session_id") == session_id and r.get(self.key)]

    def add(self, a: Attendance) -> None:
        # Meniru constraint unik Postgres (partial unique index + ticket_id unik).
        with self.b.write_lock():
            for _, r in self.b.rows(self.tab, fresh=True):
                same_slot = r.get("session_id") == a.session_id and r.get("user_id") == a.user_id
                if same_slot and r.get("voided") != "TRUE" and not a.voided:
                    raise DuplicateAttendanceError(a.session_id)
                if a.ticket_id and r.get("ticket_id") == a.ticket_id:
                    raise DuplicateAttendanceError(a.ticket_id)
            self.b.append(self.tab, to_row(a))

    def update(self, a: Attendance) -> None:
        self._update(a)


class TRequestRepo(_Keyed, RequestRepo):
    tab, key, model = "attendance_requests", "request_id", AttendanceRequest

    def get(self, request_id: str) -> AttendanceRequest | None:
        return next((r for _, r in self._all() if r.request_id == request_id), None)

    def list(self, f: RequestFilter | None = None) -> list[AttendanceRequest]:
        f = f or RequestFilter()
        out = [r for _, r in self._all()
               if (not f.status or r.status == f.status) and (not f.user_id or r.user_id == f.user_id)
               and (not f.date_from or r.date >= f.date_from)]
        out.sort(key=lambda r: r.created_at, reverse=True)
        return out[: f.limit]

    def add(self, r: AttendanceRequest) -> None:
        # Meniru partial unique index Postgres: 1 pending per (user_id, date, code).
        with self.b.write_lock():
            if r.status == "pending":
                for _, x in self._all(fresh=True):
                    if (x.status == "pending" and x.user_id == r.user_id and x.date == r.date
                            and x.code == r.code):
                        raise DuplicateRequestError(r.request_id)
            self.b.append(self.tab, to_row(r))

    def update(self, r: AttendanceRequest) -> None:
        self._update(r)


class TAttemptRepo(_Base, AttemptRepo):
    def add(self, a: Attempt) -> None:
        self.b.append("attempts", to_row(a))

    def recent(self, limit: int = 200) -> list[Attempt]:
        rows = self.b.rows("attempts")[-limit:]
        return [from_row(Attempt, r) for _, r in reversed(rows) if r.get("ts")]


class TPayslipRepo(_Base, PayslipRepo):
    def _rows(self, fresh: bool = False) -> list[tuple[int, Payslip]]:
        return [(n, from_row(Payslip, r)) for n, r in self.b.rows("payslips", fresh) if r.get("period")]

    def get(self, period: str, user_id: str) -> Payslip | None:
        return next((p for _, p in self._rows() if p.period == period and p.user_id == user_id), None)

    def list(self, period: str) -> list[Payslip]:
        return [p for _, p in self._rows() if p.period == period]

    def upsert(self, p: Payslip) -> None:
        for n, old in self._rows(fresh=True):
            if old.period == p.period and old.user_id == p.user_id:
                self.b.update("payslips", n, to_row(p), "period")
                return
        self.b.append("payslips", to_row(p))


class TAuditRepo(_Base, AuditRepo):
    def add(self, e: AuditEntry) -> None:
        self.b.append("audit_log", to_row(e))

    def recent(self, limit: int = 200) -> list[AuditEntry]:
        rows = self.b.rows("audit_log")[-limit:]
        return [from_row(AuditEntry, r) for _, r in reversed(rows) if r.get("ts")]


class TKelasRepo(_Base, KelasRepo):
    def guru_map(self) -> dict[str, str]:
        return {r["name"]: r["guru_user_id"] for _, r in self.b.rows("kelas") if r.get("name") and r.get("guru_user_id")}

    def set_guru(self, kelas: str, user_id: str | None) -> None:
        for n, r in self.b.rows("kelas", fresh=True):
            if r.get("name") == kelas:
                self.b.update("kelas", n, {**r, "guru_user_id": user_id or ""}, "name")
                return
        raise KeyError(f"kelas: {kelas} tidak ditemukan")


class TMuridRepo(_Keyed, MuridRepo):
    tab, key, model = "murid", "murid_id", Murid

    def list(self, kelas: str | None = None, include_inactive: bool = True) -> list[Murid]:
        out = [m for _, m in self._all() if (kelas is None or m.kelas == kelas) and (include_inactive or m.active)]
        return sorted(out, key=lambda m: (m.nama.lower(), m.murid_id))

    def get(self, murid_id: str) -> Murid | None:
        return next((m for _, m in self._all() if m.murid_id == murid_id), None)

    def create(self, m: Murid) -> None:
        self.b.append(self.tab, to_row(m))

    def update(self, m: Murid) -> None:
        self._update(m)


class TJadwalRepo(_Base, JadwalRepo):
    def _all(self, fresh: bool = False) -> list[tuple[int, JadwalModul]]:
        return [(n, from_row(JadwalModul, r)) for n, r in self.b.rows("jadwal_modul", fresh) if r.get("kelas")]

    def list(self, kelas: str | None = None) -> list[JadwalModul]:
        return sorted((j for _, j in self._all() if kelas is None or j.kelas == kelas),
                      key=lambda j: (j.kelas, j.code))

    def get(self, kelas: str, code: str) -> JadwalModul | None:
        return next((j for _, j in self._all() if j.kelas == kelas and j.code == code), None)

    def upsert(self, j: JadwalModul) -> None:
        with self.b.write_lock():
            for n, old in self._all(fresh=True):
                if old.kelas == j.kelas and old.code == j.code:
                    self.b.update("jadwal_modul", n, to_row(j), "code")
                    return
            self.b.append("jadwal_modul", to_row(j))


class TPertemuanRepo(_Keyed, PertemuanRepo):
    tab, key, model = "pertemuan", "pertemuan_id", Pertemuan

    def get(self, pertemuan_id: str) -> Pertemuan | None:
        return next((p for _, p in self._all() if p.pertemuan_id == pertemuan_id), None)

    def find(self, kelas: str, d: date, code: str) -> Pertemuan | None:
        return next((p for _, p in self._all() if p.kelas == kelas and p.date == d and p.code == code), None)

    def get_many(self, pertemuan_ids: list[str]) -> list[Pertemuan]:
        ids = set(pertemuan_ids)
        return [p for _, p in self._all() if p.pertemuan_id in ids]

    def list(self, f: PertemuanFilter | None = None) -> list[Pertemuan]:
        f = f or PertemuanFilter()
        out = [p for _, p in self._all()
               if (not f.kelas or p.kelas == f.kelas) and (not f.date_from or p.date >= f.date_from)
               and (not f.date_to or p.date <= f.date_to)]
        return sorted(out, key=lambda p: (p.date, p.code, p.kelas))

    def create(self, p: Pertemuan) -> None:
        # Meniru unique (kelas, date, code) Postgres.
        with self.b.write_lock():
            for _, x in self._all(fresh=True):
                if x.kelas == p.kelas and x.date == p.date and x.code == p.code:
                    raise DuplicatePertemuanError(p.pertemuan_id)
            self.b.append(self.tab, to_row(p))

    def update(self, p: Pertemuan) -> None:
        self._update(p)


class TAbsensiMuridRepo(_Base, AbsensiMuridRepo):
    def _all(self, fresh: bool = False) -> list[tuple[int, AbsensiMurid]]:
        return [(n, from_row(AbsensiMurid, r)) for n, r in self.b.rows("absensi_murid", fresh) if r.get("pertemuan_id")]

    def list_for(self, pertemuan_ids: list[str]) -> list[AbsensiMurid]:
        ids = set(pertemuan_ids)
        return [a for _, a in self._all() if a.pertemuan_id in ids]

    def upsert_many(self, rows: list[AbsensiMurid]) -> None:
        with self.b.write_lock():
            existing = {(a.pertemuan_id, a.murid_id): n for n, a in self._all(fresh=True)}
            for a in rows:
                n = existing.get((a.pertemuan_id, a.murid_id))
                if n is None:
                    self.b.append("absensi_murid", to_row(a))
                else:
                    self.b.update("absensi_murid", n, to_row(a), "pertemuan_id")


class TTemplateRepo(_Base, TemplateRepo):
    def _all(self, fresh: bool = False) -> list[tuple[int, ModulTemplate]]:
        return [(n, from_row(ModulTemplate, r)) for n, r in self.b.rows("modul_template", fresh)
                if r.get("template_id")]

    def list(self) -> list[ModulTemplate]:
        return sorted((t for _, t in self._all()), key=lambda t: (t.template_id, t.version))

    def add(self, t: ModulTemplate) -> None:
        with self.b.write_lock():
            if any(o.template_id == t.template_id and o.version == t.version for _, o in self._all(fresh=True)):
                raise DuplicateTemplateError(f"{t.template_id}/{t.version}")
            self.b.append("modul_template", to_row(t))

    def set_active(self, template_id: str, active: bool) -> None:
        with self.b.write_lock():
            for n, t in self._all(fresh=True):
                if t.template_id == template_id and t.active != active:
                    self.b.update("modul_template", n, to_row(t.model_copy(update={"active": active})), "template_id")


class TIsianUmumRepo(_Base, IsianUmumRepo):
    def _all(self, fresh: bool = False) -> list[tuple[int, IsianUmum]]:
        return [(n, from_row(IsianUmum, r)) for n, r in self.b.rows("isian_umum", fresh) if r.get("pertemuan_id")]

    def list_for(self, pertemuan_ids: list[str]) -> list[IsianUmum]:
        ids = set(pertemuan_ids)
        return [x for _, x in self._all() if x.pertemuan_id in ids]

    def upsert_many(self, rows: list[IsianUmum]) -> None:
        with self.b.write_lock():
            existing = {(x.pertemuan_id, x.murid_id): n for n, x in self._all(fresh=True)}
            for x in rows:
                n = existing.get((x.pertemuan_id, x.murid_id))
                if n is None:
                    existing[(x.pertemuan_id, x.murid_id)] = self.b.append("isian_umum", to_row(x))
                else:
                    self.b.update("isian_umum", n, to_row(x), "pertemuan_id")


class TSetoranRepo(_Base, SetoranRepo):
    def _all(self, fresh: bool = False) -> list[tuple[int, Setoran]]:
        return [(n, from_row(Setoran, r)) for n, r in self.b.rows("setoran", fresh) if r.get("pertemuan_id")]

    def list_for(self, pertemuan_ids: list[str]) -> list[Setoran]:
        ids = set(pertemuan_ids)
        return [s for _, s in self._all() if s.pertemuan_id in ids]

    def list_for_murid(self, murid_id: str, date_from: date | None = None, date_to: date | None = None) -> list[Setoran]:
        out = [s for _, s in self._all() if s.murid_id == murid_id and (not date_from or s.date >= date_from)
               and (not date_to or s.date <= date_to)]
        return sorted(out, key=lambda s: s.date)

    def upsert_many(self, rows: list[Setoran]) -> None:
        with self.b.write_lock():
            existing = {(s.pertemuan_id, s.murid_id): n for n, s in self._all(fresh=True)}
            for s in rows:
                n = existing.get((s.pertemuan_id, s.murid_id))
                if n is None:
                    existing[(s.pertemuan_id, s.murid_id)] = self.b.append("setoran", to_row(s))
                else:
                    self.b.update("setoran", n, to_row(s), "pertemuan_id")


class TMurajaahPRRepo(_Base, MurajaahPRRepo):
    def _all(self, fresh: bool = False) -> list[tuple[int, MurajaahPR]]:
        return [(n, from_row(MurajaahPR, r)) for n, r in self.b.rows("murajaah_pr", fresh) if r.get("pr_id")]

    def list_for(self, murid_ids: list[str], pertemuan_id: str | None = None) -> list[MurajaahPR]:
        ids = set(murid_ids)
        out = []
        for _, p in self._all():
            if p.murid_id not in ids:
                continue
            if pertemuan_id is None or p.status in ("aktif", "diganti") or pertemuan_id in (
                    p.assigned_pertemuan_id, p.disetor_pertemuan_id, p.diganti_pertemuan_id):
                out.append(p)
        return out

    def upsert_many(self, rows: list[MurajaahPR]) -> None:
        # Meniru indeks unik Postgres yang dicek per pernyataan: satu PR aktif per (murid, slot) dan satu PR per
        # (pertemuan, murid, slot). Semua-atau-tidak sama sekali seperti transaksi.
        with self.b.write_lock():
            state = {p.pr_id: (n, p) for n, p in self._all(fresh=True)}
            staged: dict[str, MurajaahPR] = {k: v for k, (_, v) in state.items()}
            for p in rows:
                staged[p.pr_id] = p
                for o in staged.values():
                    if o.pr_id == p.pr_id or o.murid_id != p.murid_id or o.slot != p.slot:
                        continue
                    if (o.status == "aktif" and p.status == "aktif") or o.assigned_pertemuan_id == p.assigned_pertemuan_id:
                        raise DuplicatePRError(p.pr_id)
            for p in rows:
                if p.pr_id in state:
                    self.b.update("murajaah_pr", state[p.pr_id][0], to_row(p), "pr_id")
                else:
                    state[p.pr_id] = (self.b.append("murajaah_pr", to_row(p)), p)


class TUjianRepo(_Keyed, UjianRepo):
    tab, key, model = "ujian", "ujian_id", Ujian

    def get(self, ujian_id: str) -> Ujian | None:
        return next((u for _, u in self._all() if u.ujian_id == ujian_id), None)

    def list(self, f: UjianFilter | None = None) -> list[Ujian]:
        f = f or UjianFilter()
        ids = set(f.murid_ids) if f.murid_ids is not None else None
        out = [u for _, u in self._all()
               if (not f.kelas or u.kelas == f.kelas) and (not f.period or u.period == f.period)
               and (ids is None or u.murid_id in ids) and (not f.status or u.status == f.status)]
        return sorted(out, key=lambda u: (u.created_at, u.ujian_id))

    @staticmethod
    def _clash(rows: list[Ujian], u: Ujian) -> bool:
        # Meniru dua partial unique index Postgres: satu final dan satu berjalan per (murid, periode).
        return u.status in ("final", "berjalan") and any(
            x.ujian_id != u.ujian_id and x.murid_id == u.murid_id and x.period == u.period and x.status == u.status
            for x in rows)

    def create(self, u: Ujian) -> None:
        with self.b.write_lock():
            if self._clash([x for _, x in self._all(fresh=True)], u):
                raise DuplicateUjianError(u.ujian_id)
            self.b.append(self.tab, to_row(u))

    def update(self, u: Ujian) -> None:
        with self.b.write_lock():
            if self._clash([x for _, x in self._all(fresh=True)], u):
                raise DuplicateUjianError(u.ujian_id)
            self._update(u)


class TRaportRepo(_Base, RaportRepo):
    def _rows(self, fresh: bool = False) -> list[tuple[int, Raport]]:
        return [(n, from_row(Raport, r)) for n, r in self.b.rows("raport", fresh) if r.get("period")]

    def get(self, period: str, murid_id: str) -> Raport | None:
        return next((r for _, r in self._rows() if r.period == period and r.murid_id == murid_id), None)

    def list(self, period: str | None = None, kelas: str | None = None,
             murid_ids: list[str] | None = None) -> list[Raport]:
        ids = set(murid_ids) if murid_ids is not None else None
        out = [r for _, r in self._rows() if (not period or r.period == period) and (not kelas or r.kelas == kelas)
               and (ids is None or r.murid_id in ids)]
        return sorted(out, key=lambda r: (r.period, r.murid_id))

    def upsert_many(self, rows: list[Raport]) -> None:
        with self.b.write_lock():
            state = {(r.period, r.murid_id): n for n, r in self._rows(fresh=True)}
            for r in rows:
                key = (r.period, r.murid_id)
                if key in state:
                    self.b.update("raport", state[key], to_row(r), "period")
                else:
                    state[key] = self.b.append("raport", to_row(r))


class TSemesterRepo(_Base, SemesterRepo):
    def _rows(self, fresh: bool = False) -> list[tuple[int, Semester]]:
        return [(n, from_row(Semester, r)) for n, r in self.b.rows("semester", fresh) if r.get("semester_id")]

    def get(self, semester_id: str) -> Semester | None:
        return next((s for _, s in self._rows() if s.semester_id == semester_id), None)

    def list(self, include_inactive: bool = True) -> list[Semester]:
        return sorted((s for _, s in self._rows() if include_inactive or s.active), key=lambda s: (s.dari, s.nama))

    def upsert(self, s: Semester) -> None:
        with self.b.write_lock():
            n = next((n for n, x in self._rows(fresh=True) if x.semester_id == s.semester_id), None)
            if n is None:
                self.b.append("semester", to_row(s))
            else:
                self.b.update("semester", n, to_row(s), "semester_id")


class TRaportSemesterRepo(_Base, RaportSemesterRepo):
    def _rows(self, fresh: bool = False) -> list[tuple[int, RaportSemester]]:
        return [(n, from_row(RaportSemester, r)) for n, r in self.b.rows("raport_semester", fresh)
                if r.get("semester_id")]

    def get(self, semester_id: str, murid_id: str) -> RaportSemester | None:
        return next((r for _, r in self._rows() if r.semester_id == semester_id and r.murid_id == murid_id), None)

    def list(self, semester_id: str | None = None, kelas: str | None = None,
             murid_ids: list[str] | None = None) -> list[RaportSemester]:
        ids = set(murid_ids) if murid_ids is not None else None
        out = [r for _, r in self._rows() if (not semester_id or r.semester_id == semester_id)
               and (not kelas or r.kelas == kelas) and (ids is None or r.murid_id in ids)]
        return sorted(out, key=lambda r: (r.semester_id, r.murid_id))

    def upsert_many(self, rows: list[RaportSemester]) -> None:
        with self.b.write_lock():
            state = {(r.semester_id, r.murid_id): n for n, r in self._rows(fresh=True)}
            for r in rows:
                key = (r.semester_id, r.murid_id)
                if key in state:
                    self.b.update("raport_semester", state[key], to_row(r), "semester_id")
                else:
                    state[key] = self.b.append("raport_semester", to_row(r))


def build_repository(backend: TableBackend) -> Repository:
    return Repository(
        settings=TSettingsRepo(backend),
        meta=TMetaRepo(backend),
        users=TUserRepo(backend),
        rates=TRateRepo(backend),
        sessions=TSessionRepo(backend),
        attendance=TAttendanceRepo(backend),
        requests=TRequestRepo(backend),
        attempts=TAttemptRepo(backend),
        payslips=TPayslipRepo(backend),
        audit=TAuditRepo(backend),
        kelas=TKelasRepo(backend),
        murid=TMuridRepo(backend),
        jadwal=TJadwalRepo(backend),
        pertemuan=TPertemuanRepo(backend),
        absensi_murid=TAbsensiMuridRepo(backend),
        templates=TTemplateRepo(backend),
        isian_umum=TIsianUmumRepo(backend),
        setoran=TSetoranRepo(backend),
        murajaah_pr=TMurajaahPRRepo(backend),
        ujian=TUjianRepo(backend),
        raport=TRaportRepo(backend),
        semester=TSemesterRepo(backend),
        raport_semester=TRaportSemesterRepo(backend),
    )


__all__ = ["SCHEMA", "TableBackend", "build_repository", "from_row", "to_row"]
