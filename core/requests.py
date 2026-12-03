"""Absen susulan: guru yang lupa absen mengajukan, admin menyetujui atau menolak.

Persetujuan memanggil AttendanceService.manual_entry, sehingga aturan yang sama berlaku (tarif saat itu,
status telat, periode final, 1 absensi valid per sesi, audit). Pengajuan tidak pernah dihapus.
"""

from __future__ import annotations

import threading
import uuid
from datetime import date, timedelta

from core import audit
from core.attendance import AttendanceService
from core.models import AppError, Attendance, AttendanceRequest, User
from core.payroll import assert_not_final
from core.repo.base import DuplicateRequestError, RequestFilter
from core.timeutil import parse_hhmm, wib_date, wib_hhmm, wib_to_utc


class RequestService:
    def __init__(self, svc: AttendanceService) -> None:
        self.svc = svc
        self.repo = svc.repo
        self.clock = svc.clock
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, request_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(request_id, threading.Lock())

    # -- guru ----------------------------------------------------------------

    def create(self, user: User, d: date, code: str, kelas: str, mapel: str, reason: str,
               time_hhmm: str | None = None) -> AttendanceRequest:
        if user.role != "guru":
            raise AppError("FORBIDDEN", "Hanya guru yang bisa mengajukan absen susulan.", 403)
        reason = reason.strip()
        if not reason:
            raise AppError("REASON_REQUIRED", "Alasan wajib diisi.", 422)
        settings = self.repo.settings.get()
        max_days = settings.request_max_days
        if max_days <= 0:
            raise AppError("REQUESTS_DISABLED", "Pengajuan absen susulan sedang dinonaktifkan admin.", 403)
        now = self.clock()
        today = wib_date(now)
        if d > today:
            raise AppError("DATE_IN_FUTURE", "Tanggal tidak boleh di masa depan.", 422)
        if d < today - timedelta(days=max_days):
            raise AppError("REQUEST_TOO_OLD",
                           f"Absen susulan hanya bisa diajukan maksimal {max_days} hari ke belakang. "
                           "Hubungi admin untuk tanggal yang lebih lama.", 422, max_days=max_days)
        sd = self.svc._def(code)
        k, m = self.svc._validate_kelas_mapel(kelas, mapel)
        inst = self.repo.sessions.find(d, code)
        start = inst.scheduled_start if inst else wib_to_utc(d, sd.start_hhmm)
        end = inst.scheduled_end if inst else wib_to_utc(d, sd.end_hhmm)
        # Sesi yang masih bisa di-scan → scan saja, jangan susulan.
        closed_early = inst is not None and inst.closed_at is not None
        if now <= end and not closed_early:
            raise AppError("SESSION_NOT_OVER", "Sesi ini belum selesai. Silakan absen dengan scan QR.", 409)
        if time_hhmm:
            parse_hhmm(time_hhmm)
            t = wib_to_utc(d, time_hhmm)
            earliest = start - timedelta(minutes=settings.early_open_min)
            if not earliest <= t <= end:
                raise AppError("TIME_OUT_OF_SESSION",
                               f"Jam hadir harus di antara {wib_hhmm(earliest)} dan {wib_hhmm(end)}.", 422)
        if inst is not None and self.svc._valid_rows(inst.session_id, user.user_id):
            raise AppError("ALREADY_ATTENDED", "Anda sudah tercatat hadir di sesi tersebut.", 409)
        assert_not_final(self.repo, d, user.user_id)
        r = AttendanceRequest(
            request_id=str(uuid.uuid4()),
            user_id=user.user_id,
            teacher_name=user.name,
            date=d,
            code=code,
            kelas=k,
            mapel=m,
            time_hhmm=time_hhmm or "",
            reason=reason,
            created_at=now,
        )
        try:
            self.repo.requests.add(r)
        except DuplicateRequestError:
            raise AppError("REQUEST_PENDING", "Pengajuan untuk sesi ini sudah ada dan masih menunggu admin.",
                           409) from None
        audit.record(self.repo, now, user.user_id, "request.create", "attendance_request", r.request_id,
                     None, r, reason)
        return r

    def list_mine(self, user: User, limit: int = 30) -> list[AttendanceRequest]:
        return self.repo.requests.list(RequestFilter(user_id=user.user_id, limit=limit))

    # -- admin ---------------------------------------------------------------

    def _pending(self, request_id: str) -> AttendanceRequest:
        r = self.repo.requests.get(request_id)
        if r is None:
            raise AppError("REQUEST_NOT_FOUND", "Pengajuan tidak ditemukan.", 404)
        if r.status != "pending":
            raise AppError("REQUEST_DECIDED", "Pengajuan ini sudah diproses.", 409, request_status=r.status)
        return r

    def approve(self, actor: User, request_id: str, note: str = "") -> tuple[AttendanceRequest, Attendance]:
        note = note.strip()
        with self._lock(request_id):
            r = self._pending(request_id)
            reason = f"Absen susulan (pengajuan guru): {r.reason}" + (f" — catatan admin: {note}" if note else "")
            # Gagal (sudah hadir, periode final, kelas nonaktif, …) → pengajuan tetap pending; admin bisa menolak.
            a = self.svc.manual_entry(actor, r.user_id, r.date, r.code, r.kelas, r.mapel, reason,
                                      r.time_hhmm or None)
            done = r.model_copy(update={"status": "approved", "decided_at": self.clock(), "decided_by": actor.user_id,
                                        "decision_note": note, "attendance_id": a.attendance_id})
            self.repo.requests.update(done)
        audit.record(self.repo, self.clock(), actor.user_id, "request.approve", "attendance_request", request_id,
                     r, done, note)
        return done, a

    def reject(self, actor: User, request_id: str, note: str) -> AttendanceRequest:
        note = note.strip()
        if not note:
            raise AppError("REASON_REQUIRED", "Alasan penolakan wajib diisi.", 422)
        with self._lock(request_id):
            r = self._pending(request_id)
            done = r.model_copy(update={"status": "rejected", "decided_at": self.clock(), "decided_by": actor.user_id,
                                        "decision_note": note})
            self.repo.requests.update(done)
        audit.record(self.repo, self.clock(), actor.user_id, "request.reject", "attendance_request", request_id,
                     r, done, note)
        return done
