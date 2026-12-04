"""Alur ujian akhir bulan Tahfidz (tahap 3, blueprint §3.5): mulai → klik Salah/Dikasih tahu → final → buka kembali.

Hak akses mengikuti tahap 1–2: guru hanya untuk kelas yang dia pegang. **Menguji** (mulai, simpan klik, selesai)
hanya dilakukan guru; **admin** melihat, membatalkan, dan membuka kembali (wajib alasan, tercatat di audit).
Tidak ada penghapusan: ujian yang dibuka kembali atau dibatalkan berstatus `dibatalkan` dan tetap tersimpan.
Nilai tidak dipercaya dari klien: selalu dihitung ulang `core/ujian.py::exam_score` dari urutan klik.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import timedelta
from decimal import Decimal

from core import audit, quran, ujian
from core.grades import predikat_of
from core.models import AppError, Murid, Ujian, User
from core.repo.base import DuplicateUjianError, Repository, UjianFilter
from core.timeutil import Clock, period_label, period_of, to_iso, wib_date

Authorize = Callable[[User, str], None]
# Kunci raport (tahap 5): guard(murid_id, period) = konteks yang menolak (RAPORT_FINAL) bila raport bulan itu final;
# locked(period, murid_ids) = murid yang raportnya final. Default: tanpa kunci.
Guard = Callable[[str, str], AbstractContextManager]
Locked = Callable[[str, list[str]], set[str]]


def _soal_label(s: ujian.Soal) -> str:
    return f"{quran.nama_surat(s.surat)} {s.ayat}"


def _shown(u: Ujian) -> dict:
    return {"status": u.status, "murid_id": u.murid_id, "period": u.period,
            "nilai": str(u.nilai) if u.nilai is not None else None}


class UjianService:
    def __init__(self, repo: Repository, clock: Clock, authorize: Authorize, edit_window_days: int = 7,
                 guard: Guard | None = None, locked: Locked | None = None) -> None:
        self.repo = repo
        self.clock = clock
        self._authorize = authorize
        self.edit_window_days = edit_window_days
        self._raport_guard: Guard = guard or (lambda _m, _p: nullcontext())
        self._locked: Locked = locked or (lambda _p, _ids: set())
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, key: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    # -- util ----------------------------------------------------------------------

    def _is_tahfidz(self, kelas: str) -> bool:
        return any(j.active and j.modul == "tahfidz" for j in self.repo.jadwal.list(kelas))

    def _murid(self, murid_id: str) -> Murid:
        m = self.repo.murid.get(murid_id)
        if m is None:
            raise AppError("MURID_NOT_FOUND", "Murid tidak ditemukan.", 404)
        return m

    def _get(self, kelas: str, ujian_id: str) -> Ujian:
        u = self.repo.ujian.get(ujian_id)
        m = self.repo.murid.get(u.murid_id) if u else None
        if u is None or kelas not in (u.kelas, m.kelas if m else None):
            raise AppError("UJIAN_NOT_FOUND", "Ujian tidak ditemukan.", 404)
        return u

    @staticmethod
    def _guru_only(actor: User) -> None:
        if actor.role != "guru":
            raise AppError("EXAM_GURU_ONLY", "Ujian dilaksanakan oleh guru kelas. Admin dapat membuka kembali "
                           "atau membatalkan ujian.", 403)

    def _check_window(self, actor: User, u: Ujian) -> None:
        """Guru boleh mengubah ujian sampai H-7 dari tanggal ujian; lebih lama lewat admin."""
        if actor.role == "guru" and u.date < wib_date(self.clock()) - timedelta(days=self.edit_window_days):
            raise AppError("UJIAN_LOCKED", f"Guru hanya dapat mengubah ujian sampai {self.edit_window_days} hari "
                           "ke belakang. Hubungi admin.", 403)

    @staticmethod
    def _need_reason(actor: User, reason: str, required: bool) -> str:
        reason = reason.strip()
        if (required or actor.role == "admin") and not reason:
            raise AppError("REASON_REQUIRED", "Alasan wajib diisi.", 422)
        if len(reason) > 500:
            raise AppError("VALIDATION_ERROR", "Alasan terlalu panjang.", 422)
        return reason

    def _check_period(self, actor: User, period: str) -> None:
        today = wib_date(self.clock())
        cur = period_of(today)
        if period > cur:
            raise AppError("PERIOD_IN_FUTURE", "Periode ujian tidak boleh di masa depan.", 422)
        prev = period_of(today.replace(day=1) - timedelta(days=1))
        if actor.role == "guru" and period < prev:
            raise AppError("PERIOD_LOCKED", "Guru hanya dapat menguji untuk bulan ini atau bulan lalu.", 403)

    # -- keluaran --------------------------------------------------------------------

    def _out(self, u: Ujian, m: Murid | None = None) -> dict:
        """Detail satu ujian: soal, klik, hasil hitung ulang, dan nilai tersimpan (final)."""
        m = m or self.repo.murid.get(u.murid_id)
        soal, klik = ujian.load(u.soal_json)
        hasil = ujian.exam_score(u.jumlah_soal, klik) if soal else None
        guru = self.repo.users.get(u.guru_user_id)
        return {
            "ujian_id": u.ujian_id, "kelas": u.kelas, "period": u.period, "period_label": period_label(u.period),
            "date": u.date.isoformat(), "status": u.status, "jumlah_soal": u.jumlah_soal,
            "nilai": float(u.nilai) if u.nilai is not None else None,
            "predikat": predikat_of(u.nilai) if u.nilai is not None else None,
            "murid": {"murid_id": u.murid_id, "nama": m.nama if m else "", "level": m.level if m else None},
            "guru_name": guru.name if guru else "", "created_at": to_iso(u.created_at),
            "soal": [{**s.as_dict(), "label": _soal_label(s)} for s in soal],
            "klik": [k.as_dict() for k in klik],
            "hasil": hasil.as_dict() if hasil else None,
        }

    def get(self, actor: User, kelas: str, ujian_id: str) -> dict:
        self._authorize(actor, kelas)
        return self._out(self._get(kelas, ujian_id))

    def overview(self, actor: User, kelas: str, period: str) -> dict:
        """Daftar murid kelas + status ujian bulan itu, dan semua ujian bulan itu (termasuk yang dibatalkan)."""
        self._authorize(actor, kelas)
        murid_all = self.repo.murid.list(kelas, include_inactive=True)
        active = [m for m in murid_all if m.active]
        by_id = {m.murid_id: m for m in murid_all}
        all_u = self.repo.ujian.list(UjianFilter(period=period, murid_ids=list(by_id)))
        per: dict[str, list[Ujian]] = {}
        for u in all_u:
            per.setdefault(u.murid_id, []).append(u)
        rows = []
        locked = self._locked(period, [m.murid_id for m in active])
        for m in active:
            mine = per.get(m.murid_id, [])
            final = next((u for u in mine if u.status == "final"), None)
            running = next((u for u in mine if u.status == "berjalan"), None)
            cur = final or running
            rows.append({
                "murid_id": m.murid_id, "nama": m.nama, "nis": m.nis, "level": m.level,
                "status": cur.status if cur else "belum", "ujian_id": cur.ujian_id if cur else None,
                "jumlah_soal": cur.jumlah_soal if cur else None,
                "nilai": float(cur.nilai) if cur and cur.nilai is not None else None,
                "predikat": predikat_of(cur.nilai) if cur and cur.nilai is not None else None,
                "dibatalkan": sum(1 for u in mine if u.status == "dibatalkan"),
                "raport_final": m.murid_id in locked,
            })
        users = {u.user_id: u.name for u in self.repo.users.list()}
        history = [{
            "ujian_id": u.ujian_id, "murid_id": u.murid_id, "nama": by_id[u.murid_id].nama,
            "level": by_id[u.murid_id].level, "date": u.date.isoformat(), "status": u.status,
            "jumlah_soal": u.jumlah_soal, "nilai": float(u.nilai) if u.nilai is not None else None,
            "predikat": predikat_of(u.nilai) if u.nilai is not None else None,
            "guru_name": users.get(u.guru_user_id, ""), "created_at": to_iso(u.created_at),
        } for u in sorted(all_u, key=lambda x: (x.created_at, x.ujian_id), reverse=True)]
        return {
            "kelas": kelas, "period": period, "period_label": period_label(period), "tahfidz": self._is_tahfidz(kelas),
            "counts": {"murid": len(active), "final": sum(1 for r in rows if r["status"] == "final"),
                       "berjalan": sum(1 for r in rows if r["status"] == "berjalan")},
            "murid": rows, "ujian": history,
        }

    # -- guru: menguji ---------------------------------------------------------------

    def start(self, actor: User, kelas: str, murid_id: str, soal_raw: list[dict], period: str | None = None) -> dict:
        self._guru_only(actor)
        self._authorize(actor, kelas)
        if not self._is_tahfidz(kelas):
            raise AppError("NOT_TAHFIDZ", f"Kelas {kelas} belum memakai modul Tahfidz.", 409)
        m = self._murid(murid_id)
        if m.kelas != kelas or not m.active:
            raise AppError("MURID_NOT_IN_KELAS", f"{m.nama} bukan murid aktif kelas {kelas}.", 422)
        soal = ujian.parse_soal(soal_raw)
        now = self.clock()
        today = wib_date(now)
        period = period or period_of(today)
        self._check_period(actor, period)
        with self._raport_guard(murid_id, period), self._lock(f"{murid_id}|{period}"):
            for old in self.repo.ujian.list(UjianFilter(period=period, murid_ids=[murid_id])):
                if old.status == "final":
                    raise AppError("EXAM_ALREADY_FINAL", f"{m.nama} sudah punya ujian final bulan ini. Buka kembali "
                                   "ujian itu bila perlu mengulang.", 409, ujian_id=old.ujian_id)
                if old.status == "berjalan":
                    raise AppError("EXAM_IN_PROGRESS", f"Ujian {m.nama} sedang berjalan. Lanjutkan atau batalkan "
                                   "dulu.", 409, ujian_id=old.ujian_id)
            u = Ujian(ujian_id=str(uuid.uuid4()), murid_id=murid_id, kelas=kelas, period=period, date=today,
                      guru_user_id=actor.user_id, jumlah_soal=len(soal), status="berjalan",
                      soal_json=ujian.dump(soal, []), created_at=now)
            try:
                self.repo.ujian.create(u)
            except DuplicateUjianError:
                raise AppError("EXAM_IN_PROGRESS", f"Ujian {m.nama} sudah dimulai di perangkat lain.", 409) from None
        return self._out(u, m)

    @staticmethod
    def _klik(raw: list[dict]) -> list[ujian.Klik]:
        try:
            return [ujian.Klik(int(k["soal"]), str(k["jenis"])) for k in raw]
        except (KeyError, TypeError, ValueError):
            raise AppError("VALIDATION_ERROR", "Format klik tidak valid.", 422) from None

    def _running(self, actor: User, kelas: str, ujian_id: str) -> Ujian:
        self._guru_only(actor)
        self._authorize(actor, kelas)
        u = self._get(kelas, ujian_id)
        if u.status != "berjalan":
            raise AppError("EXAM_NOT_RUNNING", "Ujian ini sudah tidak berjalan "
                           f"({'selesai' if u.status == 'final' else 'dibatalkan'}).", 409)
        return u

    def save_progress(self, actor: User, kelas: str, ujian_id: str, klik_raw: list[dict]) -> dict:
        """Simpan seluruh urutan klik (keadaan lengkap, bukan tambalan): aman diulang bila koneksi putus."""
        klik = self._klik(klik_raw)
        with self._guarded(actor, kelas, ujian_id), self._lock(f"u|{ujian_id}"):
            u = self._running(actor, kelas, ujian_id)
            return self._save_klik(u, klik)

    def _guarded(self, actor: User, kelas: str, ujian_id: str) -> AbstractContextManager:
        """Kunci raport untuk ujian yang sudah ada (murid & periode ujian itu). Hak akses diperiksa dulu."""
        self._authorize(actor, kelas)
        u = self._get(kelas, ujian_id)
        return self._raport_guard(u.murid_id, u.period)

    def _save_klik(self, u: Ujian, klik: list[ujian.Klik]) -> dict:
        soal, old = ujian.load(u.soal_json)
        ujian.validate_klik(u.jumlah_soal, klik)
        if klik != old:
            u = u.model_copy(update={"soal_json": ujian.dump(soal, klik)})
            self.repo.ujian.update(u)
        return self._out(u)

    def finish(self, actor: User, kelas: str, ujian_id: str, klik_raw: list[dict] | None = None) -> dict:
        """Selesaikan ujian: nilai dihitung dari klik terakhir. Aman diulang (sudah final → hasil yang sama)."""
        self._guru_only(actor)
        self._authorize(actor, kelas)
        klik = self._klik(klik_raw) if klik_raw is not None else None
        with self._guarded(actor, kelas, ujian_id), self._lock(f"u|{ujian_id}"):
            u = self._get(kelas, ujian_id)
            if u.status == "final":
                if klik is None or klik == ujian.load(u.soal_json)[1]:
                    return self._out(u)
                raise AppError("EXAM_NOT_RUNNING", "Ujian ini sudah selesai; klik tidak dapat diubah. "
                               "Buka kembali ujian bila perlu mengulang.", 409)
            u = self._running(actor, kelas, ujian_id)
            soal, old = ujian.load(u.soal_json)
            klik = old if klik is None else klik
            ujian.validate_klik(u.jumlah_soal, klik)
            hasil = ujian.exam_score(u.jumlah_soal, klik)
            fin = u.model_copy(update={"soal_json": ujian.dump(soal, klik), "nilai": hasil.nilai, "status": "final"})
            try:
                self.repo.ujian.update(fin)
            except DuplicateUjianError:
                raise AppError("EXAM_ALREADY_FINAL", "Murid ini sudah punya ujian final bulan ini.", 409) from None
        audit.record(self.repo, self.clock(), actor.user_id, "ujian.final", "ujian", ujian_id, {"status": "berjalan"},
                     {"status": "final", "murid_id": u.murid_id, "period": u.period, "jumlah_soal": u.jumlah_soal,
                      "nilai": str(hasil.nilai), "predikat": hasil.predikat})
        return self._out(fin)

    # -- guru & admin: batal / buka kembali ------------------------------------------

    def _to_cancelled(self, actor: User, kelas: str, ujian_id: str, reason: str, *, expect: str, action: str,
                      reason_required: bool) -> dict:
        self._authorize(actor, kelas)
        reason = self._need_reason(actor, reason, reason_required)
        with self._guarded(actor, kelas, ujian_id), self._lock(f"u|{ujian_id}"):
            u = self._get(kelas, ujian_id)
            if u.status != expect:
                msg = ("Hanya ujian yang sudah selesai yang bisa dibuka kembali." if expect == "final"
                       else "Hanya ujian yang sedang berjalan yang bisa dibatalkan.")
                raise AppError("EXAM_NOT_FINAL" if expect == "final" else "EXAM_NOT_RUNNING", msg, 409)
            self._check_window(actor, u)
            new = u.model_copy(update={"status": "dibatalkan"})
            self.repo.ujian.update(new)
        audit.record(self.repo, self.clock(), actor.user_id, action, "ujian", ujian_id, _shown(u), _shown(new), reason)
        return self._out(new)

    def reopen(self, actor: User, kelas: str, ujian_id: str, reason: str) -> dict:
        """Buka kembali ujian final: ujian lama → dibatalkan (tetap tersimpan), murid boleh diuji ulang. Wajib alasan."""
        return self._to_cancelled(actor, kelas, ujian_id, reason, expect="final", action="ujian.reopen",
                                  reason_required=True)

    def cancel(self, actor: User, kelas: str, ujian_id: str, reason: str = "") -> dict:
        """Batalkan ujian yang sedang berjalan (salah pilih murid, dll.). Alasan wajib bagi admin."""
        return self._to_cancelled(actor, kelas, ujian_id, reason, expect="berjalan", action="ujian.cancel",
                                  reason_required=False)

    # -- untuk tahap berikutnya (dashboard/raport) ---------------------------------------

    def final_scores(self, murid_ids: list[str], period: str) -> dict[str, Decimal]:
        """{murid_id: nilai ujian final bulan itu}. Murid tanpa ujian final tidak ada di peta."""
        return {u.murid_id: u.nilai for u in self.repo.ujian.list(
            UjianFilter(period=period, murid_ids=murid_ids, status="final")) if u.nilai is not None}


__all__ = ["UjianService"]
