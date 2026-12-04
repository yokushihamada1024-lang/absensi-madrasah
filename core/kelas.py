"""Manajemen kelas (tahap 1 blueprint): murid, guru kelas, jadwal modul, pertemuan & absensi murid.

Hak akses: guru hanya kelas yang dia pegang; guru boleh mengubah isian sampai H-7, admin kapan saja
(wajib alasan, tercatat di audit). Tidak ada penghapusan: murid & jadwal dinonaktifkan lewat kolom active.
Tahap 2: isian Tahfidz harian (setoran, PR murajaah) disimpan bersama pertemuan lewat core/setoran.py; aturan nilai
di core/tahfidz.py. Tahap 3: ujian akhir bulan di core/ujian_service.py (`KelasService.ujian`). Tahap 4: dashboard
(`KelasService.dashboard`). Tahap 5: raport bulanan (`KelasService.raport`); raport final mengunci data bulan itu
(`save_pertemuan` dan ujian menolak `RAPORT_FINAL`). Tahap 6: modul umum — template kolom (`KelasService.templates`)
dipasang ke (kelas, sesi) lewat jadwal modul; isian kolom per murid/kelas disimpan bersama pertemuan (`core/umum.py`).
"""

from __future__ import annotations

import threading
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta

from core import audit
from core.dashboard import DashboardService
from core.models import (
    AbsensiMurid,
    AppError,
    JadwalModul,
    Murid,
    Pertemuan,
    User,
)
from core.raport import RaportService
from core.raport_semester import SemesterService
from core.repo.base import DuplicatePertemuanError, PertemuanFilter, Repository
from core.setoran import Plan, SetoranInput, SetoranStore
from core.template import TemplateService
from core.timeutil import Clock, period_bounds, period_of, to_iso, wib_date, wib_to_utc
from core.ujian_service import UjianService
from core.umum import IsianInput, UmumPlan, UmumStore

EDIT_WINDOW_DAYS = 7  # guru boleh mengubah isian pertemuan sampai H-7
STATUSES = ("H", "S", "I", "A")
MODULS = ("tahfidz", "template")
MODES_BY_MODUL = {"tahfidz": ("setoran", "tajwid"), "template": ("umum",)}
MAX_NOTE = 1000


@dataclass
class Mark:
    """Satu isian absensi murid dari klien."""

    murid_id: str
    status: str
    catatan: str = ""


@dataclass
class MuridRow:
    murid: Murid
    status: str | None = None  # None = belum diabsen
    catatan: str = ""


@dataclass
class PertemuanView:
    kelas: str
    date: date
    code: str
    session_name: str
    modul: str
    mode: str
    catatan_tajwid: str
    catatan_tahsin: str
    exists: bool
    editable: bool
    edit_deadline: date | None  # batas terakhir guru boleh mengubah; None = tanpa batas (admin)
    guru_user_id: str
    rows: list[MuridRow] = field(default_factory=list)
    tahfidz: dict[str, dict] | None = None  # isian setoran per murid_id (modul tahfidz, mode setoran)
    raport_final: set[str] = field(default_factory=set)  # murid yang raport bulan ini sudah final (baris terkunci)
    header_locked: bool = False  # ada raport final di kelas ini bulan itu: mode & catatan sekelas terkunci
    umum: dict | None = None  # modul umum: template + isian kolom (core/umum.py::UmumStore.view)

    def _counted(self) -> list[MuridRow]:
        """Baris yang dihitung: murid aktif yang kini di kelas ini (bukan yang sudah nonaktif/pindah)."""
        return [r for r in self.rows if r.murid.active and r.murid.kelas == self.kelas]

    @property
    def filled(self) -> int:
        return sum(1 for r in self._counted() if r.status)

    @property
    def total(self) -> int:
        return len(self._counted())


def _hadir_pct(c: Counter) -> float | None:
    """Persen hadir = H ÷ (H+I+A); Sakit dikeluarkan dari penyebut (blueprint §5.1)."""
    denom = c["H"] + c["I"] + c["A"]
    return round(c["H"] * 100 / denom, 1) if denom else None


class KelasService:
    def __init__(self, repo: Repository, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self.setoran = SetoranStore(repo)
        self.ujian = UjianService(repo, clock, self._authorize, EDIT_WINDOW_DAYS, guard=self._raport_guard,
                                  locked=self._raport_locked)
        self.templates = TemplateService(repo, clock, self._lock)
        self.umum = UmumStore(repo, self.templates)
        self.dashboard = DashboardService(repo, clock, self.setoran, self.ujian, self._authorize, self.umum)
        self.raport = RaportService(repo, clock, self.setoran, self.ujian, self.dashboard, self._authorize, self._lock)
        self.semester = SemesterService(repo, clock, self.raport, self._lock)

    def _lock(self, key: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    @contextmanager
    def _raport_guard(self, murid_id: str, period: str) -> Iterator[None]:
        """Untuk ujian: tolak bila raport murid bulan itu final; tahan kunci bulan selama ujian ditulis."""
        with self.raport.period_lock(period):
            self.raport.assert_open(period, [murid_id])
            yield

    def _raport_locked(self, period: str, murid_ids: list[str]) -> set[str]:
        return {r.murid_id for r in self.raport.finals(period, murid_ids)}

    # -- util ----------------------------------------------------------------------

    def _kelas_item(self, name: str, must_be_active: bool = False):
        item = next((k for k in self.repo.meta.list_items("kelas") if k.name == name), None)
        if item is None:
            raise AppError("KELAS_NOT_FOUND", f"Kelas '{name}' tidak ditemukan.", 404)
        if must_be_active and not item.active:
            raise AppError("KELAS_INACTIVE", f"Kelas '{name}' sedang nonaktif.", 409)
        return item

    def _def(self, code: str):
        d = next((d for d in self.repo.meta.list_session_defs() if d.code == code), None)
        if d is None:
            raise AppError("UNKNOWN_SESSION", f"Kode sesi '{code}' tidak dikenal.", 404)
        return d

    def _murid(self, murid_id: str) -> Murid:
        m = self.repo.murid.get(murid_id)
        if m is None:
            raise AppError("MURID_NOT_FOUND", "Murid tidak ditemukan.", 404)
        return m

    def _authorize(self, actor: User, kelas: str) -> None:
        self._kelas_item(kelas)
        if actor.role == "admin":
            return
        if self.repo.kelas.guru_map().get(kelas) != actor.user_id:
            raise AppError("FORBIDDEN_KELAS", "Anda bukan guru kelas ini.", 403)

    # -- murid (admin) -------------------------------------------------------------

    def add_murid(self, actor: User, nama: str, kelas: str, nis: str = "", level: int = 1) -> Murid:
        nama, nis = nama.strip(), nis.strip()
        if not nama:
            raise AppError("VALIDATION_ERROR", "Nama murid wajib diisi.", 422)
        if not 1 <= level <= 15:
            raise AppError("VALIDATION_ERROR", "Level harus 1–15.", 422)
        self._kelas_item(kelas, must_be_active=True)
        now = self.clock()
        m = Murid(murid_id=str(uuid.uuid4()), nama=nama, nis=nis, kelas=kelas, level=level, created_at=now)
        self.repo.murid.create(m)
        audit.record(self.repo, now, actor.user_id, "murid.create", "murid", m.murid_id, None, m)
        return m

    def update_murid(self, actor: User, murid_id: str, nama: str | None = None, nis: str | None = None,
                     kelas: str | None = None, active: bool | None = None) -> Murid:
        m = self._murid(murid_id)
        changes: dict = {}
        if nama is not None:
            if not nama.strip():
                raise AppError("VALIDATION_ERROR", "Nama murid wajib diisi.", 422)
            changes["nama"] = nama.strip()
        if nis is not None:
            changes["nis"] = nis.strip()
        if kelas is not None and kelas != m.kelas:
            self._kelas_item(kelas, must_be_active=True)  # pindah kelas
            changes["kelas"] = kelas
        if active is not None:
            changes["active"] = active
        changes = {k: v for k, v in changes.items() if getattr(m, k) != v}
        if not changes:
            return m
        new = m.model_copy(update=changes)
        self.repo.murid.update(new)
        audit.record(self.repo, self.clock(), actor.user_id, "murid.update", "murid", murid_id, m, new)
        return new

    def set_level(self, actor: User, murid_id: str, level: int, reason: str) -> Murid:
        reason = reason.strip()
        if not reason:
            raise AppError("REASON_REQUIRED", "Alasan wajib diisi untuk mengubah level.", 422)
        if not 1 <= level <= 15:
            raise AppError("VALIDATION_ERROR", "Level harus 1–15.", 422)
        m = self._murid(murid_id)
        if m.level == level:
            return m
        new = m.model_copy(update={"level": level})
        self.repo.murid.update(new)
        audit.record(self.repo, self.clock(), actor.user_id, "murid.level", "murid", murid_id,
                     {"level": m.level}, {"level": level}, reason)
        return new

    def list_murid(self, kelas: str | None = None, include_inactive: bool = True) -> list[Murid]:
        if kelas is not None:
            self._kelas_item(kelas)
        return self.repo.murid.list(kelas, include_inactive)

    # -- guru kelas & jadwal modul (admin) -----------------------------------------

    def set_guru(self, actor: User, kelas: str, user_id: str | None) -> str | None:
        self._kelas_item(kelas)
        before = self.repo.kelas.guru_map().get(kelas)
        if user_id:
            u = self.repo.users.get(user_id)
            if u is None or u.role != "guru" or not u.active:
                raise AppError("NOT_GURU", "Guru kelas harus pengguna guru yang aktif.", 422)
        else:
            user_id = None
        if before == user_id:
            return user_id
        self.repo.kelas.set_guru(kelas, user_id)
        audit.record(self.repo, self.clock(), actor.user_id, "kelas.guru", "kelas", kelas,
                     {"guru_user_id": before}, {"guru_user_id": user_id})
        return user_id

    def set_jadwal(self, actor: User, kelas: str, code: str, modul: str, active: bool = True,
                   template_id: str | None = None) -> JadwalModul:
        """Pasang modul ke (kelas, sesi). Modul 'template' boleh tanpa template (absensi saja); bila `template_id`
        diisi, template itu harus ada dan aktif. Pertemuan yang sudah berisi isian tetap memakai versi lamanya."""
        self._kelas_item(kelas)
        self._def(code)
        if modul not in MODULS:
            raise AppError("VALIDATION_ERROR", "Modul harus 'tahfidz' atau 'template'.", 422)
        template_id = (template_id or "").strip() or None
        if template_id and modul != "template":
            raise AppError("VALIDATION_ERROR", "Template hanya untuk modul umum.", 422)
        before = self.repo.jadwal.get(kelas, code)
        if template_id and not (before is not None and before.template_id == template_id):
            t = self.templates.get(template_id)  # 404 bila tidak ada
            if not t.active:
                raise AppError("TEMPLATE_INACTIVE", f"Template '{t.nama}' sudah dinonaktifkan.", 409)
        new = JadwalModul(kelas=kelas, code=code, modul=modul, template_id=template_id, active=active)
        if before == new:
            return before
        self.repo.jadwal.upsert(new)
        audit.record(self.repo, self.clock(), actor.user_id, "jadwal.update", "jadwal_modul", f"{kelas}/{code}",
                     before, new)
        return new

    def list_jadwal(self, kelas: str | None = None) -> list[JadwalModul]:
        if kelas is not None:
            self._kelas_item(kelas)
        return self.repo.jadwal.list(kelas)

    # -- guru: kelas saya ----------------------------------------------------------

    def mine(self, user: User) -> list[dict]:
        today = wib_date(self.clock())
        names = {d.code: d for d in self.repo.meta.list_session_defs()}
        mine = sorted(k for k, uid in self.repo.kelas.guru_map().items() if uid == user.user_id)
        active = {k.name: k.active for k in self.repo.meta.list_items("kelas")}
        murid = self.repo.murid.list(include_inactive=False)
        perts = {(p.kelas, p.code): p for p in self.repo.pertemuan.list(PertemuanFilter(date_from=today, date_to=today))}
        pid_kelas = {p.pertemuan_id: p.kelas for p in perts.values()}
        active_ids = {m.murid_id: m.kelas for m in murid}
        ab = Counter(a.pertemuan_id for a in self.repo.absensi_murid.list_for(list(pid_kelas))
                     if active_ids.get(a.murid_id) == pid_kelas[a.pertemuan_id])  # hanya murid aktif di kelas itu
        out = []
        for k in mine:
            if not active.get(k, False):
                continue
            total = sum(1 for m in murid if m.kelas == k)
            sessions = []
            for j in self.repo.jadwal.list(k):
                if not j.active or j.code not in names:
                    continue
                p = perts.get((k, j.code))
                d = names[j.code]
                sessions.append({"code": j.code, "name": d.name, "start_hhmm": d.start_hhmm, "end_hhmm": d.end_hhmm,
                                 "modul": j.modul, "mode": p.mode if p else None, "template": self._tpl_name(j),
                                 "filled": ab[p.pertemuan_id] if p else 0, "total": total})
            sessions.sort(key=lambda s: s["start_hhmm"])
            out.append({"name": k, "murid_count": total, "sessions": sessions})
        return out

    def _tpl_name(self, j: JadwalModul) -> str | None:
        """Nama template yang dipasang di jadwal ini (None = bukan modul umum bertemplate)."""
        t = self.templates.find(j.template_id) if j.modul == "template" else None
        return t.nama if t is not None else None

    # -- pertemuan & absensi murid -------------------------------------------------

    def _view(self, actor: User, kelas: str, d: date, code: str, p: Pertemuan | None,
              jadwal: JadwalModul | None) -> PertemuanView:
        today = wib_date(self.clock())
        sd = self._def(code)
        rows_by_id: dict[str, AbsensiMurid] = {}
        if p is not None:
            rows_by_id = {a.murid_id: a for a in self.repo.absensi_murid.list_for([p.pertemuan_id])}
        murid = [m for m in self.repo.murid.list(kelas, include_inactive=True) if m.active or m.murid_id in rows_by_id]
        # Murid yang sudah dipindah ke kelas lain tetap tampil bila sudah punya isian di pertemuan ini.
        for mid in rows_by_id:
            if not any(m.murid_id == mid for m in murid):
                other = self.repo.murid.get(mid)
                if other is not None:
                    murid.append(other)
        murid.sort(key=lambda m: (m.nama.lower(), m.murid_id))
        modul = p.modul if p else (jadwal.modul if jadwal else "tahfidz")
        default_mode = MODES_BY_MODUL[modul][0]
        deadline = None if actor.role == "admin" else today - timedelta(days=EDIT_WINDOW_DAYS)
        editable = d <= today and (deadline is None or d >= deadline)
        mode = p.mode if p else default_mode
        tahfidz = self.setoran.view_rows(kelas, d, code, p, murid) if modul == "tahfidz" and mode == "setoran" else None
        umum = self.umum.view(p, jadwal, [m.murid_id for m in murid]) if modul == "template" else None
        period = period_of(d)
        locked = {r.murid_id for r in self.raport.finals(period, [m.murid_id for m in murid])}
        header_locked = bool(locked) or bool(self.raport.finals(period, kelas=kelas))
        return PertemuanView(
            raport_final=locked, header_locked=header_locked, umum=umum,
            kelas=kelas, date=d, code=code, session_name=sd.name, modul=modul, tahfidz=tahfidz,
            mode=mode,
            catatan_tajwid=p.catatan_tajwid if p else "", catatan_tahsin=p.catatan_tahsin if p else "",
            exists=p is not None, editable=editable, edit_deadline=deadline,
            guru_user_id=p.guru_user_id if p else (self.repo.kelas.guru_map().get(kelas) or ""),
            rows=[MuridRow(m, rows_by_id[m.murid_id].status if m.murid_id in rows_by_id else None,
                           rows_by_id[m.murid_id].catatan if m.murid_id in rows_by_id else "") for m in murid],
        )

    def get_pertemuan(self, actor: User, kelas: str, d: date, code: str) -> PertemuanView:
        """Baca pertemuan (tidak menulis apa pun). Belum ada → tampilan kosong siap diisi."""
        self._authorize(actor, kelas)
        self._def(code)
        p = self.repo.pertemuan.find(kelas, d, code)
        j = self.repo.jadwal.get(kelas, code)
        if p is None and (j is None or not j.active):
            raise AppError("JADWAL_NOT_SET", f"Admin belum mengatur modul untuk kelas {kelas} pada sesi {code}.", 409)
        return self._view(actor, kelas, d, code, p, j)

    def save_pertemuan(self, actor: User, kelas: str, d: date, code: str, *, mode: str | None = None,
                       catatan_tajwid: str | None = None, catatan_tahsin: str | None = None,
                       marks: list[Mark] | None = None, setoran: list[SetoranInput] | None = None,
                       isian: list[IsianInput] | None = None, kelas_values: dict | None = None,
                       reason: str = "") -> PertemuanView:
        """Buka (bila belum ada) lalu simpan pertemuan. marks & setoran boleh sebagian (simpan per baris murid).

        Setoran hanya untuk murid berstatus Hadir di pertemuan mode setoran. Murid yang diubah dari Hadir ke
        S/I/A: isian setorannya di pertemuan ini dikosongkan (PR-nya pindah ke pertemuan setoran berikutnya).
        Beralih ke mode tajwid ditolak bila pertemuan sudah berisi setoran.

        Modul umum (tahap 6): `isian` = keadaan lengkap kolom per murid (hanya murid Hadir; kosong = kosongkan) dan
        `kelas_values` = kolom per kelas, keduanya divalidasi penuh terhadap template pertemuan itu (tipe & wajib).
        Murid yang diubah dari Hadir ke S/I/A: isian kolomnya dikosongkan.
        """
        self._authorize(actor, kelas)
        self._def(code)
        reason = reason.strip()
        now = self.clock()
        today = wib_date(now)
        if d > today:
            raise AppError("DATE_IN_FUTURE", "Tanggal tidak boleh di masa depan.", 422)
        if actor.role == "admin":
            if not reason:
                raise AppError("REASON_REQUIRED", "Alasan wajib diisi untuk koreksi oleh admin.", 422)
        elif d < today - timedelta(days=EDIT_WINDOW_DAYS):
            raise AppError("PERTEMUAN_LOCKED",
                           f"Isian hanya bisa diubah guru sampai {EDIT_WINDOW_DAYS} hari ke belakang. "
                           "Hubungi admin untuk tanggal yang lebih lama.", 403)
        marks = marks or []
        seen: set[str] = set()
        for mk in marks:
            if mk.status not in STATUSES:
                raise AppError("VALIDATION_ERROR", "Status murid harus H, S, I, atau A.", 422)
            if len(mk.catatan) > MAX_NOTE:
                raise AppError("VALIDATION_ERROR", "Catatan terlalu panjang.", 422)
            if mk.murid_id in seen:
                raise AppError("VALIDATION_ERROR", "Murid yang sama muncul lebih dari sekali.", 422)
            seen.add(mk.murid_id)
        for note in (catatan_tajwid, catatan_tahsin):
            if note is not None and len(note) > MAX_NOTE:
                raise AppError("VALIDATION_ERROR", "Catatan terlalu panjang.", 422)
        setoran = setoran or []
        seen_s: set[str] = set()
        for si in setoran:
            if si.murid_id in seen_s:
                raise AppError("VALIDATION_ERROR", "Murid yang sama muncul lebih dari sekali.", 422)
            seen_s.add(si.murid_id)
            si.validate()
        isian = isian or []
        seen_i: set[str] = set()
        for ii in isian:
            if ii.murid_id in seen_i:
                raise AppError("VALIDATION_ERROR", "Murid yang sama muncul lebih dari sekali.", 422)
            seen_i.add(ii.murid_id)

        with self.raport.period_lock(period_of(d)), self._lock(f"{kelas}|{d}|{code}"):
            p = self.repo.pertemuan.find(kelas, d, code)
            created = p is None
            if created:
                j = self.repo.jadwal.get(kelas, code)
                if j is None or not j.active:
                    raise AppError("JADWAL_NOT_SET",
                                   f"Admin belum mengatur modul untuk kelas {kelas} pada sesi {code}.", 409)
                guru_id = actor.user_id if actor.role == "guru" else (self.repo.kelas.guru_map().get(kelas)
                                                                      or actor.user_id)
                p = Pertemuan(pertemuan_id=str(uuid.uuid4()), kelas=kelas, date=d, code=code, guru_user_id=guru_id,
                              modul=j.modul, template_id=j.template_id, mode=MODES_BY_MODUL[j.modul][0],
                              created_at=now, updated_at=now)
            new_mode = mode if mode is not None else p.mode
            if new_mode not in MODES_BY_MODUL[p.modul]:
                raise AppError("VALIDATION_ERROR", f"Mode '{new_mode}' tidak berlaku untuk modul {p.modul}.", 422)
            if p.modul != "tahfidz" and (catatan_tajwid or catatan_tahsin):
                raise AppError("VALIDATION_ERROR", "Catatan tajwid/tahsin hanya untuk modul Tahfidz.", 422)
            header = {"mode": new_mode,
                      "catatan_tajwid": p.catatan_tajwid if catatan_tajwid is None else catatan_tajwid.strip(),
                      "catatan_tahsin": p.catatan_tahsin if catatan_tahsin is None else catatan_tahsin.strip()}
            header_changed = {k: v for k, v in header.items() if getattr(p, k) != v}

            existing = ({a.murid_id: a for a in self.repo.absensi_murid.list_for([p.pertemuan_id])}
                        if not created else {})
            for mk in marks:
                m = self._murid(mk.murid_id)
                if m.kelas != kelas:
                    raise AppError("MURID_NOT_IN_KELAS", f"{m.nama} bukan murid kelas {kelas}.", 422)
                if not m.active and mk.murid_id not in existing:
                    raise AppError("MURID_INACTIVE", f"{m.nama} sudah nonaktif.", 422)
            changed_marks = [AbsensiMurid(pertemuan_id=p.pertemuan_id, murid_id=mk.murid_id, status=mk.status,
                                          catatan=mk.catatan.strip()) for mk in marks]
            changed_marks = [a for a in changed_marks
                             if (old := existing.get(a.murid_id)) is None
                             or (old.status, old.catatan) != (a.status, a.catatan)]

            # --- isian Tahfidz (tahap 2) ---
            status_now = {mid: a.status for mid, a in existing.items()} | {mk.murid_id: mk.status for mk in marks}
            todo: list[tuple[SetoranInput, Murid]] = []
            if setoran:
                if p.modul != "tahfidz":
                    raise AppError("VALIDATION_ERROR", "Setoran hanya untuk modul Tahfidz.", 422)
                if new_mode != "setoran":
                    raise AppError("MODE_TAJWID", "Pertemuan mode Tajwid & Tahsin tidak berisi setoran.", 409)
            for si in setoran:
                m = self._murid(si.murid_id)
                if m.kelas != kelas:
                    raise AppError("MURID_NOT_IN_KELAS", f"{m.nama} bukan murid kelas {kelas}.", 422)
                if not m.active and si.murid_id not in existing:
                    raise AppError("MURID_INACTIVE", f"{m.nama} sudah nonaktif.", 422)
                if status_now.get(si.murid_id) != "H":
                    raise AppError("MURID_TIDAK_HADIR",
                                   f"{m.nama} belum ditandai Hadir. Setoran hanya untuk murid yang hadir.", 422)
                todo.append((si, m))
            if not created and p.modul == "tahfidz":
                leaving = [a.murid_id for a in changed_marks if a.status != "H"]
                to_tajwid = new_mode == "tajwid" and p.mode != "tajwid"
                if leaving or to_tajwid:
                    with_data = self.setoran.murid_with_data(p)
                    if to_tajwid and with_data:
                        raise AppError("SETORAN_EXISTS",
                                       "Pertemuan ini sudah berisi setoran. Kosongkan isian setoran dulu sebelum "
                                       "beralih ke Tajwid & Tahsin.", 409)
                    todo += [(SetoranInput(mid), self._murid(mid)) for mid in leaving if mid in with_data]
            # --- isian modul umum (tahap 6) ---
            if (isian or kelas_values is not None) and p.modul != "template":
                raise AppError("VALIDATION_ERROR", "Isian kolom hanya untuk modul umum.", 422)
            existing_isian = self.umum.isian_of(p) if (p.modul == "template" and not created) else {}
            for ii in isian:
                m = self._murid(ii.murid_id)
                if m.kelas != kelas:
                    raise AppError("MURID_NOT_IN_KELAS", f"{m.nama} bukan murid kelas {kelas}.", 422)
                if not m.active and ii.murid_id not in existing:
                    raise AppError("MURID_INACTIVE", f"{m.nama} sudah nonaktif.", 422)
                if status_now.get(ii.murid_id) != "H":
                    raise AppError("MURID_TIDAK_HADIR",
                                   f"{m.nama} belum ditandai Hadir. Isian hanya untuk murid yang hadir.", 422)
            leaving_umum = [a.murid_id for a in changed_marks if a.status != "H" and a.murid_id in existing_isian]

            def make_umum(pp: Pertemuan, ex: dict[str, dict]) -> UmumPlan | None:
                if pp.modul != "template":
                    return None
                needs = bool(isian) or kelas_values is not None
                res, _ = self.umum.resolve(pp, self.repo.jadwal.get(kelas, code)) if needs else (None, "")
                return self.umum.plan(pp, res, isian, kelas_values, [x for x in leaving_umum if x in ex], ex)

            uplan = make_umum(p, existing_isian)
            starts = {sd.code: sd.start_hhmm for sd in self.repo.meta.list_session_defs()}

            def make_plans(pp: Pertemuan) -> list[Plan]:
                return [pl for si, m in todo if (pl := self.setoran.plan(pp, si, m, starts)).changed]

            plans = make_plans(p)
            u_changed = uplan is not None and uplan.changed
            if not created and not header_changed and not changed_marks and not plans and not u_changed:
                return self._view(actor, kelas, d, code, p, self.repo.jadwal.get(kelas, code))
            # Raport final mengunci data bulan itu untuk semua (termasuk admin) sampai dibuka kembali (tahap 5).
            # Kolom per kelas (modul umum) berlaku sekelas → terkunci bila ada raport final di kelas itu.
            self.raport.assert_open(period_of(d), [a.murid_id for a in changed_marks] + [pl.murid_id for pl in plans]
                                    + (uplan.murid_ids if uplan else []),
                                    kelas if header_changed or (uplan is not None and uplan.kelas_after is not None)
                                    else None)

            before = {"mode": p.mode, "catatan_tajwid": p.catatan_tajwid, "catatan_tahsin": p.catatan_tahsin,
                      "absensi": {a.murid_id: a.status for a in changed_marks if a.murid_id in existing
                                  and (existing[a.murid_id].status != a.status)}}
            p = p.model_copy(update={**header, **(uplan.pertemuan_update(p) if uplan else {}), "updated_at": now})
            if created:
                try:
                    self.repo.pertemuan.create(p)
                except DuplicatePertemuanError:
                    # Balapan: pertemuan sama baru dibuat request lain; pakai yang sudah ada.
                    won = self.repo.pertemuan.find(kelas, d, code) or p
                    uplan = make_umum(won, self.umum.isian_of(won))  # rencana dihitung ulang terhadap yang menang
                    p = won.model_copy(update={**header, **(uplan.pertemuan_update(won) if uplan else {}),
                                               "updated_at": now})
                    changed_marks = [a.model_copy(update={"pertemuan_id": p.pertemuan_id}) for a in changed_marks]
                    created = False
                    self.repo.pertemuan.update(p)
                    plans = make_plans(p)  # rencana dihitung ulang terhadap pertemuan yang menang
            else:
                self.repo.pertemuan.update(p)
            if changed_marks:
                self.repo.absensi_murid.upsert_many(changed_marks)
            if plans:
                self.setoran.commit(plans)
            if uplan is not None:
                self.umum.commit(uplan)

        after = {**header, "absensi": {a.murid_id: a.status for a in changed_marks}}
        if uplan is not None and uplan.changed:
            if uplan.rows:
                before["isian"], after["isian"] = uplan.before, uplan.after
            if uplan.kelas_after is not None:
                before["kelas_values"], after["kelas_values"] = uplan.kelas_before, uplan.kelas_after
            if uplan.bind:
                after["template"] = {"template_id": uplan.bind[0], "version": uplan.bind[1]}
        if plans:
            before["setoran"] = {pl.murid_id: pl.before for pl in plans}
            after["setoran"] = {pl.murid_id: pl.after for pl in plans}
        # Pembuatan pertemuan, koreksi admin, dan perubahan di hari yang sudah lewat dicatat; isian rutin guru di hari
        # yang sama tidak (volume tinggi, bukan koreksi).
        if created:
            audit.record(self.repo, now, actor.user_id, "pertemuan.create", "pertemuan", p.pertemuan_id, None,
                         {"kelas": kelas, "date": d.isoformat(), "code": code, **after}, reason)
        elif actor.role == "admin" or d < today:
            audit.record(self.repo, now, actor.user_id, "pertemuan.update", "pertemuan", p.pertemuan_id, before,
                         after, reason)
        return self._view(actor, kelas, d, code, p, self.repo.jadwal.get(kelas, code))

    # -- murid: daftar & riwayat Tahfidz (guru kelasnya / admin) ----------------------

    def murid_of_kelas(self, actor: User, kelas: str) -> list[Murid]:
        self._authorize(actor, kelas)
        return self.repo.murid.list(kelas, include_inactive=False)

    def murid_detail(self, actor: User, kelas: str, murid_id: str, period: str) -> dict:
        """Daftar setoran sebulan: nilai guru → nilai efektif + alasannya, PR murajaah, rata-rata bulan itu."""
        self._authorize(actor, kelas)
        m = self._murid(murid_id)
        if m.kelas != kelas and actor.role != "admin":
            raise AppError("MURID_NOT_IN_KELAS", f"{m.nama} bukan murid kelas {kelas}.", 404)
        first, last = period_bounds(period)
        return {"murid": m, "kelas": kelas, "period": period, **self.setoran.history(kelas, m, first, last)}

    # -- ringkasan (admin) ---------------------------------------------------------

    def absensi_detail(self, kelas: str, period: str) -> dict:
        """Absensi murid satu kelas selama satu bulan: per pertemuan dan per murid."""
        self._kelas_item(kelas)
        first, last = period_bounds(period)
        perts = self.repo.pertemuan.list(PertemuanFilter(kelas=kelas, date_from=first, date_to=last))
        rows = self.repo.absensi_murid.list_for([p.pertemuan_id for p in perts])
        by_p: dict[str, Counter] = {p.pertemuan_id: Counter() for p in perts}
        by_m: dict[str, Counter] = {}
        for a in rows:
            by_p[a.pertemuan_id][a.status] += 1
            by_m.setdefault(a.murid_id, Counter())[a.status] += 1
        names = {d.code: d.name for d in self.repo.meta.list_session_defs()}
        users = {u.user_id: u.name for u in self.repo.users.list()}
        active_total = sum(1 for m in self.repo.murid.list(kelas, include_inactive=False))
        murid_all = {m.murid_id: m for m in self.repo.murid.list(include_inactive=True)}
        total = Counter()
        for c in by_m.values():
            total.update(c)
        return {
            "kelas": kelas,
            "period": period,
            "totals": {**{s: total[s] for s in STATUSES}, "hadir_pct": _hadir_pct(total)},
            "pertemuan": [{
                "pertemuan_id": p.pertemuan_id, "date": p.date.isoformat(), "code": p.code,
                "session_name": names.get(p.code, p.code), "modul": p.modul, "mode": p.mode,
                "guru_name": users.get(p.guru_user_id, ""), "filled": sum(by_p[p.pertemuan_id].values()),
                "total": active_total, **{s: by_p[p.pertemuan_id][s] for s in STATUSES},
                "updated_at": to_iso(p.updated_at),
            } for p in sorted(perts, key=lambda p: (p.date, p.code), reverse=True)],
            "murid": [{
                "murid_id": mid, "nama": murid_all[mid].nama, "nis": murid_all[mid].nis,
                "level": murid_all[mid].level, "active": murid_all[mid].active,
                **{s: c[s] for s in STATUSES}, "hadir_pct": _hadir_pct(c),
            } for mid, c in sorted(by_m.items(), key=lambda kv: murid_all[kv[0]].nama.lower()) if mid in murid_all],
        }

    def overview(self, period: str) -> dict:
        """Kartu per kelas: guru, murid, jadwal, kehadiran murid bulan ini, dan peringatan 'belum diisi'."""
        now = self.clock()
        today = wib_date(now)
        first, last = period_bounds(period)
        kelas_items = [k for k in self.repo.meta.list_items("kelas") if k.active]
        guru = self.repo.kelas.guru_map()
        users = {u.user_id: u for u in self.repo.users.list()}
        defs = {d.code: d for d in self.repo.meta.list_session_defs()}
        murid = self.repo.murid.list(include_inactive=False)
        jadwal = self.repo.jadwal.list()

        perts = self.repo.pertemuan.list(PertemuanFilter(date_from=first, date_to=last))
        today_perts = self.repo.pertemuan.list(PertemuanFilter(date_from=today, date_to=today))
        ab = self.repo.absensi_murid.list_for(list({p.pertemuan_id for p in perts + today_perts}))
        by_p: dict[str, Counter] = {}  # semua isian (untuk statistik bulanan)
        cur_p: dict[str, int] = {}  # hanya murid aktif yang kini di kelas itu (untuk "sudah diisi")
        pid_kelas = {p.pertemuan_id: p.kelas for p in perts + today_perts}
        active_ids = {m.murid_id: m.kelas for m in murid}
        for a in ab:
            by_p.setdefault(a.pertemuan_id, Counter())[a.status] += 1
            if active_ids.get(a.murid_id) == pid_kelas[a.pertemuan_id]:
                cur_p[a.pertemuan_id] = cur_p.get(a.pertemuan_id, 0) + 1

        # Sinyal "hari ini hari belajar": sesi absensi guru dibuka admin, atau ada kelas lain yang sudah mengisi.
        opened = {s.code for s in self.repo.sessions.list_by_date(today) if s.opened_at is not None}
        filled_codes = {p.code for p in today_perts if cur_p.get(p.pertemuan_id)}
        today_by_key = {(p.kelas, p.code): p for p in today_perts}

        out, warn_total = [], 0
        for k in kelas_items:
            ms = [m for m in murid if m.kelas == k.name]
            mine_perts = [p for p in perts if p.kelas == k.name]
            c = Counter()
            for p in mine_perts:
                c.update(by_p.get(p.pertemuan_id, {}))
            today_items = []
            for j in (x for x in jadwal if x.kelas == k.name and x.active and x.code in defs):
                p = today_by_key.get((k.name, j.code))
                filled = cur_p.get(p.pertemuan_id, 0) if p else 0
                past_end = now >= wib_to_utc(today, defs[j.code].end_hhmm)
                due = past_end and (j.code in opened or j.code in filled_codes)
                missing = bool(ms) and due and filled == 0
                today_items.append({"code": j.code, "name": defs[j.code].name, "modul": j.modul,
                                    "filled": filled, "total": len(ms), "due": due, "missing": missing,
                                    "partial": 0 < filled < len(ms)})
            today_items.sort(key=lambda t: defs[t["code"]].start_hhmm)
            issues = []
            if k.name not in guru or guru[k.name] not in users:
                issues.append("Belum ada guru kelas")
            if not today_items:
                issues.append("Belum ada jadwal modul")
            if not ms:
                issues.append("Belum ada murid")
            warn_total += sum(1 for t in today_items if t["missing"])
            gid = guru.get(k.name)
            out.append({
                "name": k.name,
                "guru": {"user_id": gid, "name": users[gid].name} if gid in users else None,
                "murid_count": len(ms),
                "jadwal": [{"code": j.code, "name": defs[j.code].name if j.code in defs else j.code, "modul": j.modul,
                            "active": j.active} for j in jadwal if j.kelas == k.name],
                "pertemuan_count": len(mine_perts),
                "absensi": {**{s: c[s] for s in STATUSES}, "hadir_pct": _hadir_pct(c)},
                "today": today_items,
                "issues": issues,
            })
        # Tahap 4: ringkasan Tahfidz per kartu + peringkat lintas kelas Tahfidz.
        lintas = self.dashboard.admin_overview(period, out)
        return {"period": period, "today": today.isoformat(), "kelas": out, "missing_today": warn_total,
                "lintas": lintas}
