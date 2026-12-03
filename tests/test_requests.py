"""Absen susulan: guru mengajukan, admin menyetujui/menolak."""

from __future__ import annotations

from datetime import timedelta

import pytest

from core.models import AppError
from core.payroll import finalize
from core.requests import RequestService
from tests.conftest import TODAY
from tests.helpers import scan_submit

YESTERDAY = TODAY - timedelta(days=1)


@pytest.fixture
def reqs(svc) -> RequestService:
    return RequestService(svc)


def err(fn, *a, **kw) -> AppError:
    with pytest.raises(AppError) as e:
        fn(*a, **kw)
    return e.value


def test_create_and_approve_makes_manual_attendance(reqs, svc, repo, clock, admin, guru):
    r = reqs.create(guru, YESTERDAY, "S1", "Umar", "Fikih", "HP mati", "13:40")
    assert r.status == "pending" and r.teacher_name == guru.name
    done, a = reqs.approve(admin, r.request_id, "ok")
    assert done.status == "approved" and done.attendance_id == a.attendance_id and done.decided_by == admin.user_id
    assert a.source == "manual" and a.date == YESTERDAY and a.status == "late" and a.late_min == 10
    assert a.rate_snapshot == 50000
    actions = [e.action for e in repo.audit.recent()]
    assert actions[:2] == ["request.approve", "attendance.manual"] and "request.create" in actions
    assert "HP mati" in repo.audit.recent()[1].reason
    # Sudah diproses → tidak bisa diproses lagi.
    assert err(reqs.approve, admin, r.request_id).code == "REQUEST_DECIDED"
    assert err(reqs.reject, admin, r.request_id, "x").code == "REQUEST_DECIDED"


def test_without_time_is_on_time(reqs, admin, guru):
    r = reqs.create(guru, YESTERDAY, "S2", "Umar", "Fikih", "lupa")
    _, a = reqs.approve(admin, r.request_id)
    assert a.status == "on_time" and a.late_min == 0


def test_reject_requires_note_and_allows_resubmit(reqs, clock, admin, guru):
    r = reqs.create(guru, YESTERDAY, "S1", "Umar", "Fikih", "lupa")
    assert err(reqs.reject, admin, r.request_id, "  ").code == "REASON_REQUIRED"
    done = reqs.reject(admin, r.request_id, "Tidak ada di jadwal")
    assert done.status == "rejected" and done.decision_note == "Tidak ada di jadwal"
    clock.advance(minutes=5)
    again = reqs.create(guru, YESTERDAY, "S1", "Umar", "Fikih", "lupa, saya memang mengajar")
    assert again.status == "pending"
    assert [x.status for x in reqs.list_mine(guru)] == ["pending", "rejected"]


def test_one_pending_per_session(reqs, guru):
    reqs.create(guru, YESTERDAY, "S1", "Umar", "Fikih", "lupa")
    assert err(reqs.create, guru, YESTERDAY, "S1", "Ali", "Iqra", "lagi").code == "REQUEST_PENDING"
    reqs.create(guru, YESTERDAY, "S2", "Umar", "Fikih", "lupa")  # sesi lain boleh


def test_window_and_future(reqs, repo, guru):
    assert err(reqs.create, guru, TODAY + timedelta(days=1), "S1", "Umar", "Fikih", "x").code == "DATE_IN_FUTURE"
    assert err(reqs.create, guru, TODAY - timedelta(days=8), "S1", "Umar", "Fikih", "x").code == "REQUEST_TOO_OLD"
    reqs.create(guru, TODAY - timedelta(days=7), "S1", "Umar", "Fikih", "x")
    repo.settings.save(repo.settings.get().model_copy(update={"request_max_days": 0}))
    assert err(reqs.create, guru, YESTERDAY, "S1", "Umar", "Fikih", "x").code == "REQUESTS_DISABLED"


def test_session_not_over_today(reqs, svc, clock, admin, guru):
    clock.set_wib(TODAY, "14:00")
    assert err(reqs.create, guru, TODAY, "S1", "Umar", "Fikih", "x").code == "SESSION_NOT_OVER"
    s = svc.open_session(admin, "S1")
    assert err(reqs.create, guru, TODAY, "S1", "Umar", "Fikih", "x").code == "SESSION_NOT_OVER"
    svc.close_session(admin, s.session_id)  # ditutup lebih awal oleh admin → boleh susulan
    assert reqs.create(guru, TODAY, "S1", "Umar", "Fikih", "x").status == "pending"


def test_s2_before_end_rejected(reqs, clock, guru):
    clock.set_wib(TODAY, "17:00")
    assert err(reqs.create, guru, TODAY, "S2", "Umar", "Fikih", "x").code == "SESSION_NOT_OVER"
    clock.set_wib(TODAY, "17:31")
    assert reqs.create(guru, TODAY, "S2", "Umar", "Fikih", "x").status == "pending"


def test_time_must_be_in_session(reqs, guru):
    e = err(reqs.create, guru, YESTERDAY, "S1", "Umar", "Fikih", "x", "12:00")
    assert e.code == "TIME_OUT_OF_SESSION"
    assert err(reqs.create, guru, YESTERDAY, "S1", "Umar", "Fikih", "x", "15:46").code == "TIME_OUT_OF_SESSION"
    assert reqs.create(guru, YESTERDAY, "S1", "Umar", "Fikih", "x", "13:10").status == "pending"  # buka lebih awal


def test_already_attended_blocks_create_and_approve(reqs, svc, clock, admin, guru):
    clock.set_wib(TODAY, "13:25")
    s = svc.open_session(admin, "S1")
    # Pengajuan masuk, lalu admin terlanjur input manual: approve gagal dan pengajuan tetap pending.
    svc.close_session(admin, s.session_id)
    pending = reqs.create(guru, TODAY, "S1", "Umar", "Fikih", "lupa")
    svc.manual_entry(admin, guru.user_id, TODAY, "S1", "Umar", "Fikih", "diinput admin")
    assert err(reqs.approve, admin, pending.request_id).code == "ALREADY_ATTENDED"
    assert svc.repo.requests.get(pending.request_id).status == "pending"
    assert reqs.reject(admin, pending.request_id, "sudah diinput").status == "rejected"
    assert err(reqs.create, guru, TODAY, "S1", "Umar", "Fikih", "x").code == "ALREADY_ATTENDED"


def test_scanned_guru_cannot_request(reqs, svc, clock, admin, guru):
    clock.set_wib(TODAY, "13:25")
    s = svc.open_session(admin, "S1")
    scan_submit(svc, clock, guru, s)
    clock.set_wib(TODAY, "16:00")
    assert err(reqs.create, guru, TODAY, "S1", "Umar", "Fikih", "x").code == "ALREADY_ATTENDED"


def test_final_period_blocks(reqs, repo, clock, admin, guru):
    finalize(repo, "2026-11", guru.user_id, admin, clock())
    assert err(reqs.create, guru, YESTERDAY, "S1", "Umar", "Fikih", "x").code == "PERIOD_FINAL"


def test_validation(reqs, admin, guru):
    assert err(reqs.create, guru, YESTERDAY, "S9", "Umar", "Fikih", "x").code == "SESSION_DEF_NOT_FOUND"
    assert err(reqs.create, guru, YESTERDAY, "S1", "Nope", "Fikih", "x").code == "INVALID_KELAS"
    assert err(reqs.create, guru, YESTERDAY, "S1", "Umar", "Fikih", " ").code == "REASON_REQUIRED"
    assert err(reqs.create, admin, YESTERDAY, "S1", "Umar", "Fikih", "x").code == "FORBIDDEN"
    assert err(reqs.approve, admin, "tidak-ada").code == "REQUEST_NOT_FOUND"
