"""PostgresRepository — produksi di Supabase (free tier, lewat session pooler).

- psycopg 3 + ConnectionPool kecil (max 4): kuota koneksi pooler free tier terbatas.
- prepare_threshold=None: aman juga jika nanti dipindah ke transaction pooler (port 6543).
- Pool dibuka malas (saat query pertama) agar /healthz & start-up tidak menyentuh database.
- check_connection saat checkout: koneksi yang diputus pooler selama API tidur diganti otomatis.
- Keunikan absensi dijamin partial unique index (db/schema.sql), bukan oleh kode.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from core.models import (
    AbsensiMurid,
    AppError,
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
    AbsensiMuridRepo,
    AttemptRepo,
    AttendanceFilter,
    AttendanceRepo,
    AuditRepo,
    DuplicateAttendanceError,
    DuplicatePertemuanError,
    DuplicatePRError,
    DuplicateRequestError,
    DuplicateUjianError,
    DuplicateTemplateError,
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
    TemplateRepo,
    RateRepo,
    Repository,
    RequestFilter,
    RequestRepo,
    SessionRepo,
    SetoranRepo,
    SettingsRepo,
    UjianFilter,
    UjianRepo,
    UserRepo,
)
from core.repo.tables import from_row, to_row

M = TypeVar("M", bound=BaseModel)
SCHEMA_SQL = Path(__file__).resolve().parents[2] / "db" / "schema.sql"
S = "absensi"


def _model(cls: type[M], row: dict[str, Any]) -> M:
    """Baris DB → model. None pada kolom string non-opsional → pakai default."""
    data = {}
    for k, v in row.items():
        if k not in cls.model_fields:
            continue
        if v is None and not _nullable(cls, k):
            continue
        data[k] = v
    return cls.model_validate(data)


def _nullable(cls: type[BaseModel], name: str) -> bool:
    f = cls.model_fields[name]
    return f.annotation is not None and "None" in str(f.annotation)


def _cols(cls: type[BaseModel], exclude: tuple[str, ...] = ()) -> list[str]:
    return [c for c in cls.model_fields if c not in exclude]


class Database:
    def __init__(self, dsn: str, max_size: int = 4) -> None:
        self._dsn = dsn
        self._max_size = max_size
        self._pool = self._new_pool()
        self._opened = False
        self._open_lock = threading.Lock()

    def _new_pool(self) -> Any:
        from psycopg_pool import ConnectionPool

        return ConnectionPool(
            self._dsn,
            min_size=1,
            max_size=self._max_size,
            open=False,
            timeout=30,
            max_idle=120,
            check=ConnectionPool.check_connection,
            kwargs={"prepare_threshold": None, "autocommit": True},
            name="absensi",
        )

    def _ensure_open(self) -> None:
        if not self._opened:
            with self._open_lock:
                if not self._opened:
                    from psycopg_pool import PoolTimeout

                    try:
                        self._pool.open(wait=True, timeout=45)
                    except PoolTimeout:
                        # Hentikan percobaan di latar belakang: login gagal berulang (mis. password salah)
                        # membuat pooler Supabase memblokir sementara (circuit breaker). Coba lagi di request
                        # berikutnya dengan pool baru.
                        self._pool.close()
                        self._pool = self._new_pool()
                        raise AppError("DB_UNAVAILABLE", "Database tidak bisa dihubungi. Coba lagi sebentar lagi.",
                                       500) from None
                    self._opened = True

    @contextmanager
    def conn(self) -> Iterator[Any]:
        from psycopg.rows import dict_row

        self._ensure_open()
        with self._pool.connection() as c:
            c.row_factory = dict_row
            yield c

    @contextmanager
    def tx(self) -> Iterator[Any]:
        with self.conn() as c, c.transaction():
            yield c

    def all(self, sql: str, params: Any = ()) -> list[dict[str, Any]]:
        with self.conn() as c:
            return c.execute(sql, params).fetchall()

    def one(self, sql: str, params: Any = ()) -> dict[str, Any] | None:
        with self.conn() as c:
            return c.execute(sql, params).fetchone()

    def run(self, sql: str, params: Any = ()) -> int:
        with self.conn() as c:
            return c.execute(sql, params).rowcount

    def migrate(self) -> None:
        with self.tx() as c:
            c.execute(SCHEMA_SQL.read_text(encoding="utf-8"))

    def close(self) -> None:
        if self._opened:
            self._pool.close()
            self._opened = False


def _insert_sql(table: str, cols: list[str], conflict: str = "") -> str:
    return (f"insert into {S}.{table} ({', '.join(cols)}) values ({', '.join('%s' for _ in cols)}) {conflict}")


class _R:
    def __init__(self, db: Database) -> None:
        self.db = db


class PgSettingsRepo(_R, SettingsRepo):
    def get(self) -> Settings:
        kv = {r["key"]: r["value"] for r in self.db.all(f"select key, value from {S}.settings")}
        return from_row(Settings, kv)

    def save(self, settings: Settings) -> None:
        with self.db.tx() as c:
            for k, v in to_row(settings).items():
                c.execute(
                    f"insert into {S}.settings (key, value) values (%s, %s) "
                    "on conflict (key) do update set value = excluded.value",
                    (k, v),
                )


class PgMetaRepo(_R, MetaRepo):
    def list_items(self, kind: str) -> list[NamedItem]:
        assert kind in ("kelas", "mapel")
        rows = self.db.all(f"select name, active from {S}.{kind} order by name")
        return [NamedItem(**r) for r in rows]

    def save_items(self, kind: str, items: list[NamedItem]) -> None:
        assert kind in ("kelas", "mapel")
        with self.db.tx() as c:
            for it in items:
                c.execute(
                    f"insert into {S}.{kind} (name, active) values (%s, %s) "
                    "on conflict (name) do update set active = excluded.active",
                    (it.name, it.active),
                )

    def list_session_defs(self) -> list[SessionDef]:
        return [SessionDef(**r) for r in self.db.all(f"select * from {S}.session_defs order by code")]

    def save_session_defs(self, defs: list[SessionDef]) -> None:
        with self.db.tx() as c:
            for d in defs:
                c.execute(
                    f"insert into {S}.session_defs (code, name, start_hhmm, end_hhmm) values (%s, %s, %s, %s) "
                    "on conflict (code) do update set name = excluded.name, start_hhmm = excluded.start_hhmm, "
                    "end_hhmm = excluded.end_hhmm",
                    (d.code, d.name, d.start_hhmm, d.end_hhmm),
                )


class PgUserRepo(_R, UserRepo):
    COLS = _cols(User)

    def list(self) -> list[User]:
        return [_model(User, r) for r in self.db.all(f"select * from {S}.users order by name")]

    def get(self, user_id: str) -> User | None:
        r = self.db.one(f"select * from {S}.users where user_id = %s", (user_id,))
        return _model(User, r) if r else None

    def get_by_username(self, username: str) -> User | None:
        r = self.db.one(f"select * from {S}.users where lower(username) = lower(%s)", (username.strip(),))
        return _model(User, r) if r else None

    def create(self, user: User) -> None:
        self.db.run(_insert_sql("users", self.COLS), [getattr(user, c) for c in self.COLS])

    def update(self, user: User) -> None:
        cols = [c for c in self.COLS if c != "user_id"]
        sets = ", ".join(f"{c} = %s" for c in cols)
        n = self.db.run(f"update {S}.users set {sets} where user_id = %s",
                        [getattr(user, c) for c in cols] + [user.user_id])
        if n != 1:
            raise KeyError(user.user_id)


class PgRateRepo(_R, RateRepo):
    COLS = _cols(Rate)

    def list_all(self) -> list[Rate]:
        return [_model(Rate, r) for r in self.db.all(f"select * from {S}.rates order by id")]

    def list_for(self, user_id: str) -> list[Rate]:
        rows = self.db.all(f"select * from {S}.rates where user_id = %s order by id", (user_id,))
        return [_model(Rate, r) for r in rows]

    def add(self, rate: Rate) -> None:
        self.db.run(_insert_sql("rates", self.COLS), [getattr(rate, c) for c in self.COLS])


class PgSessionRepo(_R, SessionRepo):
    COLS = _cols(SessionInstance)

    def get(self, session_id: str) -> SessionInstance | None:
        r = self.db.one(f"select * from {S}.session_instances where session_id = %s", (session_id,))
        return _model(SessionInstance, r) if r else None

    def find(self, d: date, code: str) -> SessionInstance | None:
        r = self.db.one(f"select * from {S}.session_instances where date = %s and code = %s", (d, code))
        return _model(SessionInstance, r) if r else None

    def list_by_date(self, d: date) -> list[SessionInstance]:
        rows = self.db.all(f"select * from {S}.session_instances where date = %s order by code", (d,))
        return [_model(SessionInstance, r) for r in rows]

    def create(self, s: SessionInstance) -> None:
        self.db.run(_insert_sql("session_instances", self.COLS), [getattr(s, c) for c in self.COLS])

    def update(self, s: SessionInstance) -> None:
        cols = [c for c in self.COLS if c != "session_id"]
        sets = ", ".join(f"{c} = %s" for c in cols)
        self.db.run(f"update {S}.session_instances set {sets} where session_id = %s",
                    [getattr(s, c) for c in cols] + [s.session_id])


class PgAttendanceRepo(_R, AttendanceRepo):
    COLS = _cols(Attendance)

    def _vals(self, a: Attendance, cols: list[str]) -> list[Any]:
        return [(a.ticket_id or None) if c == "ticket_id" else getattr(a, c) for c in cols]

    def get(self, attendance_id: str) -> Attendance | None:
        r = self.db.one(f"select * from {S}.attendance where attendance_id = %s", (attendance_id,))
        return _model(Attendance, r) if r else None

    def list(self, f: AttendanceFilter | None = None) -> list[Attendance]:
        f = f or AttendanceFilter()
        where, params = [], []
        for col, op, val in (("date", ">=", f.date_from), ("date", "<=", f.date_to),
                             ("user_id", "=", f.user_id), ("session_id", "=", f.session_id)):
            if val:
                where.append(f"{col} {op} %s")
                params.append(val)
        if not f.include_voided:
            where.append("not voided")
        sql = f"select * from {S}.attendance"
        if where:
            sql += " where " + " and ".join(where)
        sql += " order by date, code, scanned_at"
        return [_model(Attendance, r) for r in self.db.all(sql, params)]

    def list_for_session_fresh(self, session_id: str) -> list[Attendance]:
        return self.list(AttendanceFilter(session_id=session_id))

    def add(self, a: Attendance) -> None:
        from psycopg import errors

        try:
            self.db.run(_insert_sql("attendance", self.COLS), self._vals(a, self.COLS))
        except errors.UniqueViolation as e:
            raise DuplicateAttendanceError(a.session_id) from e

    def update(self, a: Attendance) -> None:
        cols = [c for c in self.COLS if c != "attendance_id"]
        sets = ", ".join(f"{c} = %s" for c in cols)
        self.db.run(f"update {S}.attendance set {sets} where attendance_id = %s",
                    self._vals(a, cols) + [a.attendance_id])


class PgRequestRepo(_R, RequestRepo):
    COLS = _cols(AttendanceRequest)

    def get(self, request_id: str) -> AttendanceRequest | None:
        r = self.db.one(f"select * from {S}.attendance_requests where request_id = %s", (request_id,))
        return _model(AttendanceRequest, r) if r else None

    def list(self, f: RequestFilter | None = None) -> list[AttendanceRequest]:
        f = f or RequestFilter()
        where, params = [], []
        for col, op, val in (("status", "=", f.status), ("user_id", "=", f.user_id), ("date", ">=", f.date_from)):
            if val:
                where.append(f"{col} {op} %s")
                params.append(val)
        sql = f"select * from {S}.attendance_requests"
        if where:
            sql += " where " + " and ".join(where)
        sql += " order by created_at desc limit %s"
        return [_model(AttendanceRequest, r) for r in self.db.all(sql, [*params, f.limit])]

    def add(self, r: AttendanceRequest) -> None:
        from psycopg import errors

        try:
            self.db.run(_insert_sql("attendance_requests", self.COLS), [getattr(r, c) for c in self.COLS])
        except errors.UniqueViolation as e:
            raise DuplicateRequestError(r.request_id) from e

    def update(self, r: AttendanceRequest) -> None:
        cols = [c for c in self.COLS if c != "request_id"]
        sets = ", ".join(f"{c} = %s" for c in cols)
        self.db.run(f"update {S}.attendance_requests set {sets} where request_id = %s",
                    [getattr(r, c) for c in cols] + [r.request_id])


class PgAttemptRepo(_R, AttemptRepo):
    COLS = _cols(Attempt)

    def add(self, a: Attempt) -> None:
        self.db.run(_insert_sql("attempts", self.COLS), [getattr(a, c) for c in self.COLS])

    def recent(self, limit: int = 200) -> list[Attempt]:
        rows = self.db.all(f"select * from {S}.attempts order by ts desc, id desc limit %s", (limit,))
        return [_model(Attempt, r) for r in rows]


class PgPayslipRepo(_R, PayslipRepo):
    COLS = _cols(Payslip)

    def get(self, period: str, user_id: str) -> Payslip | None:
        r = self.db.one(f"select * from {S}.payslips where period = %s and user_id = %s", (period, user_id))
        return _model(Payslip, r) if r else None

    def list(self, period: str) -> list[Payslip]:
        return [_model(Payslip, r) for r in self.db.all(f"select * from {S}.payslips where period = %s", (period,))]

    def upsert(self, p: Payslip) -> None:
        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c not in ("period", "user_id"))
        self.db.run(_insert_sql("payslips", self.COLS, f"on conflict (period, user_id) do update set {upd}"),
                    [getattr(p, c) for c in self.COLS])


class PgAuditRepo(_R, AuditRepo):
    COLS = _cols(AuditEntry)

    def add(self, e: AuditEntry) -> None:
        self.db.run(_insert_sql("audit_log", self.COLS), [getattr(e, c) for c in self.COLS])

    def recent(self, limit: int = 200) -> list[AuditEntry]:
        rows = self.db.all(f"select * from {S}.audit_log order by ts desc, id desc limit %s", (limit,))
        return [_model(AuditEntry, r) for r in rows]


class PgKelasRepo(_R, KelasRepo):
    def guru_map(self) -> dict[str, str]:
        rows = self.db.all(f"select name, guru_user_id from {S}.kelas where guru_user_id is not null")
        return {r["name"]: r["guru_user_id"] for r in rows}

    def set_guru(self, kelas: str, user_id: str | None) -> None:
        n = self.db.run(f"update {S}.kelas set guru_user_id = %s where name = %s", (user_id or None, kelas))
        if n != 1:
            raise KeyError(kelas)


class PgMuridRepo(_R, MuridRepo):
    COLS = _cols(Murid)

    def list(self, kelas: str | None = None, include_inactive: bool = True) -> list[Murid]:
        where, params = [], []
        if kelas is not None:
            where.append("kelas = %s")
            params.append(kelas)
        if not include_inactive:
            where.append("active")
        sql = f"select * from {S}.murid" + (" where " + " and ".join(where) if where else "")
        return [_model(Murid, r) for r in self.db.all(sql + " order by lower(nama), murid_id", params)]

    def get(self, murid_id: str) -> Murid | None:
        r = self.db.one(f"select * from {S}.murid where murid_id = %s", (murid_id,))
        return _model(Murid, r) if r else None

    def create(self, m: Murid) -> None:
        self.db.run(_insert_sql("murid", self.COLS), [getattr(m, c) for c in self.COLS])

    def update(self, m: Murid) -> None:
        cols = [c for c in self.COLS if c != "murid_id"]
        sets = ", ".join(f"{c} = %s" for c in cols)
        n = self.db.run(f"update {S}.murid set {sets} where murid_id = %s", [getattr(m, c) for c in cols] + [m.murid_id])
        if n != 1:
            raise KeyError(m.murid_id)


class PgJadwalRepo(_R, JadwalRepo):
    COLS = _cols(JadwalModul)

    def list(self, kelas: str | None = None) -> list[JadwalModul]:
        if kelas is None:
            rows = self.db.all(f"select * from {S}.jadwal_modul order by kelas, code")
        else:
            rows = self.db.all(f"select * from {S}.jadwal_modul where kelas = %s order by code", (kelas,))
        return [_model(JadwalModul, r) for r in rows]

    def get(self, kelas: str, code: str) -> JadwalModul | None:
        r = self.db.one(f"select * from {S}.jadwal_modul where kelas = %s and code = %s", (kelas, code))
        return _model(JadwalModul, r) if r else None

    def upsert(self, j: JadwalModul) -> None:
        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c not in ("kelas", "code"))
        self.db.run(_insert_sql("jadwal_modul", self.COLS, f"on conflict (kelas, code) do update set {upd}"),
                    [getattr(j, c) for c in self.COLS])


class PgPertemuanRepo(_R, PertemuanRepo):
    COLS = _cols(Pertemuan)

    def get(self, pertemuan_id: str) -> Pertemuan | None:
        r = self.db.one(f"select * from {S}.pertemuan where pertemuan_id = %s", (pertemuan_id,))
        return _model(Pertemuan, r) if r else None

    def find(self, kelas: str, d: date, code: str) -> Pertemuan | None:
        r = self.db.one(f"select * from {S}.pertemuan where kelas = %s and date = %s and code = %s", (kelas, d, code))
        return _model(Pertemuan, r) if r else None

    def get_many(self, pertemuan_ids: list[str]) -> list[Pertemuan]:
        if not pertemuan_ids:
            return []
        rows = self.db.all(f"select * from {S}.pertemuan where pertemuan_id = any(%s)", (list(pertemuan_ids),))
        return [_model(Pertemuan, r) for r in rows]

    def list(self, f: PertemuanFilter | None = None) -> list[Pertemuan]:
        f = f or PertemuanFilter()
        where, params = [], []
        for col, op, val in (("kelas", "=", f.kelas), ("date", ">=", f.date_from), ("date", "<=", f.date_to)):
            if val:
                where.append(f"{col} {op} %s")
                params.append(val)
        sql = f"select * from {S}.pertemuan" + (" where " + " and ".join(where) if where else "")
        return [_model(Pertemuan, r) for r in self.db.all(sql + " order by date, code, kelas", params)]

    def create(self, p: Pertemuan) -> None:
        from psycopg import errors

        try:
            self.db.run(_insert_sql("pertemuan", self.COLS), [getattr(p, c) for c in self.COLS])
        except errors.UniqueViolation as e:
            raise DuplicatePertemuanError(p.pertemuan_id) from e

    def update(self, p: Pertemuan) -> None:
        cols = [c for c in self.COLS if c != "pertemuan_id"]
        sets = ", ".join(f"{c} = %s" for c in cols)
        n = self.db.run(f"update {S}.pertemuan set {sets} where pertemuan_id = %s",
                        [getattr(p, c) for c in cols] + [p.pertemuan_id])
        if n != 1:
            raise KeyError(p.pertemuan_id)


class PgAbsensiMuridRepo(_R, AbsensiMuridRepo):
    COLS = _cols(AbsensiMurid)

    def list_for(self, pertemuan_ids: list[str]) -> list[AbsensiMurid]:
        if not pertemuan_ids:
            return []
        rows = self.db.all(f"select * from {S}.absensi_murid where pertemuan_id = any(%s)", (list(pertemuan_ids),))
        return [_model(AbsensiMurid, r) for r in rows]

    def upsert_many(self, rows: list[AbsensiMurid]) -> None:
        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c not in ("pertemuan_id", "murid_id"))
        sql = _insert_sql("absensi_murid", self.COLS, f"on conflict (pertemuan_id, murid_id) do update set {upd}")
        with self.db.tx() as c:
            for a in rows:
                c.execute(sql, [getattr(a, k) for k in self.COLS])


class PgTemplateRepo(_R, TemplateRepo):
    COLS = _cols(ModulTemplate)

    def list(self) -> list[ModulTemplate]:
        rows = self.db.all(f"select * from {S}.modul_template order by template_id, version")
        return [_model(ModulTemplate, r) for r in rows]

    def add(self, t: ModulTemplate) -> None:
        sql = _insert_sql("modul_template", self.COLS, "on conflict (template_id, version) do nothing")
        if self.db.run(sql, [getattr(t, c) for c in self.COLS]) != 1:
            raise DuplicateTemplateError(f"{t.template_id}/{t.version}")

    def set_active(self, template_id: str, active: bool) -> None:
        self.db.run(f"update {S}.modul_template set active = %s where template_id = %s", (active, template_id))


class PgIsianUmumRepo(_R, IsianUmumRepo):
    COLS = _cols(IsianUmum)

    def list_for(self, pertemuan_ids: list[str]) -> list[IsianUmum]:
        if not pertemuan_ids:
            return []
        rows = self.db.all(f"select * from {S}.isian_umum where pertemuan_id = any(%s)", (list(pertemuan_ids),))
        return [_model(IsianUmum, r) for r in rows]

    def upsert_many(self, rows: list[IsianUmum]) -> None:
        if not rows:
            return
        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c not in ("pertemuan_id", "murid_id"))
        sql = _insert_sql("isian_umum", self.COLS, f"on conflict (pertemuan_id, murid_id) do update set {upd}")
        with self.db.tx() as c:
            for x in rows:
                c.execute(sql, [getattr(x, k) for k in self.COLS])


class PgSetoranRepo(_R, SetoranRepo):
    COLS = _cols(Setoran)

    def list_for(self, pertemuan_ids: list[str]) -> list[Setoran]:
        if not pertemuan_ids:
            return []
        rows = self.db.all(f"select * from {S}.setoran where pertemuan_id = any(%s)", (list(pertemuan_ids),))
        return [_model(Setoran, r) for r in rows]

    def list_for_murid(self, murid_id: str, date_from: date | None = None, date_to: date | None = None) -> list[Setoran]:
        where, params = ["murid_id = %s"], [murid_id]
        for op, val in ((">=", date_from), ("<=", date_to)):
            if val:
                where.append(f"date {op} %s")
                params.append(val)
        rows = self.db.all(f"select * from {S}.setoran where " + " and ".join(where) + " order by date", params)
        return [_model(Setoran, r) for r in rows]

    def upsert_many(self, rows: list[Setoran]) -> None:
        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c not in ("pertemuan_id", "murid_id"))
        sql = _insert_sql("setoran", self.COLS, f"on conflict (pertemuan_id, murid_id) do update set {upd}")
        with self.db.tx() as c:
            for r in rows:
                c.execute(sql, [getattr(r, k) for k in self.COLS])


class PgMurajaahPRRepo(_R, MurajaahPRRepo):
    COLS = _cols(MurajaahPR)

    def list_for(self, murid_ids: list[str], pertemuan_id: str | None = None) -> list[MurajaahPR]:
        if not murid_ids:
            return []
        sql = f"select * from {S}.murajaah_pr where murid_id = any(%s)"
        params: list[Any] = [list(murid_ids)]
        if pertemuan_id is not None:
            sql += (" and (status in ('aktif', 'diganti') or assigned_pertemuan_id = %s or disetor_pertemuan_id = %s"
                    " or diganti_pertemuan_id = %s)")
            params += [pertemuan_id] * 3
        return [_model(MurajaahPR, r) for r in self.db.all(sql, params)]

    def upsert_many(self, rows: list[MurajaahPR]) -> None:
        from psycopg import errors

        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c != "pr_id")
        sql = _insert_sql("murajaah_pr", self.COLS, f"on conflict (pr_id) do update set {upd}")
        try:
            with self.db.tx() as c:
                for r in rows:
                    c.execute(sql, [getattr(r, k) for k in self.COLS])
        except errors.UniqueViolation as e:
            raise DuplicatePRError(str(e)) from e


class PgUjianRepo(_R, UjianRepo):
    COLS = _cols(Ujian)

    def get(self, ujian_id: str) -> Ujian | None:
        r = self.db.one(f"select * from {S}.ujian where ujian_id = %s", (ujian_id,))
        return _model(Ujian, r) if r else None

    def list(self, f: UjianFilter | None = None) -> list[Ujian]:
        f = f or UjianFilter()
        if f.murid_ids is not None and not f.murid_ids:
            return []
        where, params = [], []
        for col, val in (("kelas", f.kelas), ("period", f.period), ("status", f.status)):
            if val:
                where.append(f"{col} = %s")
                params.append(val)
        if f.murid_ids is not None:
            where.append("murid_id = any(%s)")
            params.append(list(f.murid_ids))
        sql = f"select * from {S}.ujian" + (" where " + " and ".join(where) if where else "")
        return [_model(Ujian, r) for r in self.db.all(sql + " order by created_at, ujian_id", params)]

    def create(self, u: Ujian) -> None:
        from psycopg import errors

        try:
            self.db.run(_insert_sql("ujian", self.COLS), [getattr(u, c) for c in self.COLS])
        except errors.UniqueViolation as e:
            raise DuplicateUjianError(u.ujian_id) from e

    def update(self, u: Ujian) -> None:
        from psycopg import errors

        cols = [c for c in self.COLS if c != "ujian_id"]
        sets = ", ".join(f"{c} = %s" for c in cols)
        try:
            n = self.db.run(f"update {S}.ujian set {sets} where ujian_id = %s",
                            [getattr(u, c) for c in cols] + [u.ujian_id])
        except errors.UniqueViolation as e:
            raise DuplicateUjianError(u.ujian_id) from e
        if n != 1:
            raise KeyError(u.ujian_id)


class PgRaportRepo(_R, RaportRepo):
    COLS = _cols(Raport)

    def get(self, period: str, murid_id: str) -> Raport | None:
        r = self.db.one(f"select * from {S}.raport where period = %s and murid_id = %s", (period, murid_id))
        return _model(Raport, r) if r else None

    def list(self, period: str | None = None, kelas: str | None = None,
             murid_ids: list[str] | None = None) -> list[Raport]:
        if murid_ids is not None and not murid_ids:
            return []
        where, params = [], []
        for col, val in (("period", period), ("kelas", kelas)):
            if val:
                where.append(f"{col} = %s")
                params.append(val)
        if murid_ids is not None:
            where.append("murid_id = any(%s)")
            params.append(list(murid_ids))
        sql = f"select * from {S}.raport" + (" where " + " and ".join(where) if where else "")
        return [_model(Raport, r) for r in self.db.all(sql + " order by period, murid_id", params)]

    def upsert_many(self, rows: list[Raport]) -> None:
        if not rows:
            return
        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c not in ("period", "murid_id"))
        sql = _insert_sql("raport", self.COLS, f"on conflict (period, murid_id) do update set {upd}")
        with self.db.tx() as conn:
            for r in rows:
                conn.execute(sql, [getattr(r, c) for c in self.COLS])


class PgSemesterRepo(_R, SemesterRepo):
    COLS = _cols(Semester)

    def get(self, semester_id: str) -> Semester | None:
        r = self.db.one(f"select * from {S}.semester where semester_id = %s", (semester_id,))
        return _model(Semester, r) if r else None

    def list(self, include_inactive: bool = True) -> list[Semester]:
        where = "" if include_inactive else " where active"
        return [_model(Semester, r) for r in self.db.all(f"select * from {S}.semester{where} order by dari, nama")]

    def upsert(self, s: Semester) -> None:
        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c != "semester_id")
        with self.db.tx() as conn:
            conn.execute(_insert_sql("semester", self.COLS, f"on conflict (semester_id) do update set {upd}"),
                         [getattr(s, c) for c in self.COLS])


class PgRaportSemesterRepo(_R, RaportSemesterRepo):
    COLS = _cols(RaportSemester)

    def get(self, semester_id: str, murid_id: str) -> RaportSemester | None:
        r = self.db.one(f"select * from {S}.raport_semester where semester_id = %s and murid_id = %s",
                        (semester_id, murid_id))
        return _model(RaportSemester, r) if r else None

    def list(self, semester_id: str | None = None, kelas: str | None = None,
             murid_ids: list[str] | None = None) -> list[RaportSemester]:
        if murid_ids is not None and not murid_ids:
            return []
        where, params = [], []
        for col, val in (("semester_id", semester_id), ("kelas", kelas)):
            if val:
                where.append(f"{col} = %s")
                params.append(val)
        if murid_ids is not None:
            where.append("murid_id = any(%s)")
            params.append(list(murid_ids))
        sql = f"select * from {S}.raport_semester" + (" where " + " and ".join(where) if where else "")
        return [_model(RaportSemester, r) for r in self.db.all(sql + " order by semester_id, murid_id", params)]

    def upsert_many(self, rows: list[RaportSemester]) -> None:
        if not rows:
            return
        upd = ", ".join(f"{c} = excluded.{c}" for c in self.COLS if c not in ("semester_id", "murid_id"))
        sql = _insert_sql("raport_semester", self.COLS, f"on conflict (semester_id, murid_id) do update set {upd}")
        with self.db.tx() as conn:
            for r in rows:
                conn.execute(sql, [getattr(r, c) for c in self.COLS])


def PostgresRepository(dsn: str | None = None, db: Database | None = None) -> Repository:  # noqa: N802
    db = db or Database(dsn or "")
    return Repository(
        settings=PgSettingsRepo(db),
        meta=PgMetaRepo(db),
        users=PgUserRepo(db),
        rates=PgRateRepo(db),
        sessions=PgSessionRepo(db),
        attendance=PgAttendanceRepo(db),
        requests=PgRequestRepo(db),
        attempts=PgAttemptRepo(db),
        payslips=PgPayslipRepo(db),
        audit=PgAuditRepo(db),
        kelas=PgKelasRepo(db),
        murid=PgMuridRepo(db),
        jadwal=PgJadwalRepo(db),
        pertemuan=PgPertemuanRepo(db),
        absensi_murid=PgAbsensiMuridRepo(db),
        templates=PgTemplateRepo(db),
        isian_umum=PgIsianUmumRepo(db),
        setoran=PgSetoranRepo(db),
        murajaah_pr=PgMurajaahPRRepo(db),
        ujian=PgUjianRepo(db),
        raport=PgRaportRepo(db),
        semester=PgSemesterRepo(db),
        raport_semester=PgRaportSemesterRepo(db),
    )
