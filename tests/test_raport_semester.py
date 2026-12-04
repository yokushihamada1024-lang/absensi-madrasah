"""Raport semester (K76–K80): pengaturan semester, rangkuman dari raport bulanan final, finalisasi, buka kembali."""

from __future__ import annotations

import io
from datetime import date

import pytest

from core.models import AppError
from core.raport_semester import bulan_semester
from tests.test_dashboard import KELAS, kelas, ks, terisi  # noqa: F401  (fixture)


def err(fn, *a, **kw) -> AppError:
    with pytest.raises(AppError) as e:
        fn(*a, **kw)
    return e.value


@pytest.fixture
def sem(ks, admin):
    return ks.semester.create(admin, "Semester Ganjil", date(2026, 10, 15), date(2026, 11, 20))


def test_pengaturan_semester(ks, admin, sem):
    assert sem["bulan"] == ["2026-10", "2026-11"]
    assert bulan_semester(ks.repo.semester.get(sem["semester_id"])) == ["2026-10", "2026-11"]
    # bulan bertabrakan dengan semester aktif lain → ditolak
    assert err(ks.semester.create, admin, "X", date(2026, 11, 25), date(2027, 2, 1)).code == "SEMESTER_OVERLAP"
    assert err(ks.semester.create, admin, "X", date(2026, 12, 1), date(2026, 11, 1)).code == "VALIDATION_ERROR"
    assert err(ks.semester.create, admin, "X", date(2027, 1, 1), date(2028, 1, 1)).code == "VALIDATION_ERROR"
    genap = ks.semester.create(admin, "Semester Genap", date(2026, 12, 1), date(2027, 5, 31))
    assert len(genap["bulan"]) == 6 and [s["nama"] for s in ks.semester.list_semester()] == [
        "Semester Ganjil", "Semester Genap"]
    # nonaktif → bulannya boleh dipakai semester lain
    ks.semester.update(admin, genap["semester_id"], "Semester Genap", date(2026, 12, 1), date(2027, 5, 31), False)
    ks.semester.create(admin, "Pengganti", date(2026, 12, 1), date(2027, 6, 30))


def test_raport_semester_alur_lengkap(ks, admin, guru, terisi, sem):
    sid = sem["semester_id"]
    A, Z = terisi["Ahmad"], terisi["Zaid"]
    d = ks.semester.kelas_raport(guru, KELAS, sid)
    assert d["counts"] == {"total": 4, "final": 0, "draft": 4, "siap": 0}
    a = next(x for x in d["murid"] if x["murid_id"] == A.murid_id)
    assert a["bulan_kurang"] == ["2026-10", "2026-11"]
    assert err(ks.semester.finalize, guru, KELAS, sid).code == "BULAN_BELUM_FINAL"

    # Oktober (kosong) & November final → rangkuman dari snapshot bulanan
    ks.raport.finalize(guru, KELAS, "2026-10")
    ks.raport.finalize(guru, KELAS, "2026-11")
    ks.semester.set_catatan(guru, KELAS, sid, A.murid_id, "Semester yang baik.")
    d = ks.semester.kelas_raport(guru, KELAS, sid)
    rows = {x["murid_id"]: x for x in d["murid"]}
    a = rows[A.murid_id]["data"]
    assert rows[A.murid_id]["bulan_kurang"] == [] and d["counts"]["siap"] == 4
    assert (a["ujian"]["nilai"], a["ziyadah"]["nilai"], a["murajaah"]["nilai"]) == (98.5, 85.0, 82.5)
    assert a["ziyadah"]["hari"] == 4 and a["ziyadah"]["baris"] == 17
    assert a["kehadiran"]["H"] == 4 and a["level"] == {"awal": 4, "akhir": 5, "naik_bulan": ["November 2026"]}
    assert [b["status"] for b in a["bulan"]] == ["final", "final"]
    assert a["peringkat"]["overall"] == 1 and a["catatan_guru"] == "Semester yang baik."
    assert rows[Z.murid_id]["data"]["peringkat"]["overall"] == 2

    # admin tidak memfinalisasi; guru memfinalisasi sekelas
    assert err(ks.semester.finalize, admin, KELAS, sid).code == "RAPORT_GURU_ONLY"
    assert ks.semester.finalize(guru, KELAS, sid)["counts"]["final"] == 4
    assert err(ks.semester.finalize, guru, KELAS, sid).code == "NOTHING_TO_FINALIZE"
    assert err(ks.semester.set_catatan, guru, KELAS, sid, A.murid_id, "x").code == "RAPORT_FINAL"

    # raport bulanan yang sudah dirangkum terkunci; bulan & status semester tidak bisa diubah
    assert err(ks.raport.reopen, admin, KELAS, "2026-11", "salah input").code == "SEMESTER_FINAL"
    assert err(ks.semester.update, admin, sid, "Ganjil", date(2026, 9, 1), date(2026, 11, 20), True).code == \
        "SEMESTER_LOCKED"
    ks.semester.update(admin, sid, "Ganjil 2026", date(2026, 10, 1), date(2026, 11, 30), True)  # bulan sama: boleh

    # PDF per murid & sekelas
    name, pdf = ks.semester.pdf(guru, KELAS, sid, A.murid_id)
    assert name.startswith("raport-semester-Semester-Ganjil-Ahmad")  # nama dari snapshot final and pdf[:4] == b"%PDF"
    from pypdf import PdfReader

    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for want in ("Ahmad", "Semester Ganjil", "RAPORT SEMESTER", "FINAL", "98,5", "Perkembangan per bulan",
                 "Oktober 2026", "November 2026", "Peringkat semester: 1 dari 4", "Semester yang baik."):
        assert want in text, want
    name, pdf = ks.semester.pdf_semua(admin, KELAS, sid)
    assert name.endswith("-semua.pdf") and len(PdfReader(io.BytesIO(pdf)).pages) >= 4

    # buka kembali: alasan wajib; setelah itu raport bulanan bisa dibuka lagi
    assert err(ks.semester.reopen, admin, KELAS, sid, " ").code == "REASON_REQUIRED"
    assert ks.semester.reopen(admin, KELAS, sid, "koreksi nilai", [A.murid_id])["draft"] == [A.murid_id]
    assert err(ks.semester.reopen, guru, KELAS, sid, "x", [A.murid_id]).code == "NOT_FINAL"
    assert err(ks.raport.reopen, admin, KELAS, "2026-11", "salah input").code == "SEMESTER_FINAL"  # murid lain
    ks.semester.reopen(guru, KELAS, sid, "koreksi")
    ks.raport.reopen(admin, KELAS, "2026-11", "salah input")
    acts = [x.action for x in ks.repo.audit.recent(200)]
    assert "raport_semester.finalize" in acts and "raport_semester.reopen" in acts


def test_semester_draft_pdf_bulan_kurang_dan_kelas_umum(ks, admin, guru, terisi, sem):
    sid = sem["semester_id"]
    A = terisi["Ahmad"]
    _, pdf = ks.semester.pdf(guru, KELAS, sid, A.murid_id)
    from pypdf import PdfReader

    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "DRAFT" in text and "belum lengkap" in text and "raport belum final" in text
    # kelas tanpa modul raport → ditolak; semester nonaktif → tidak ditemukan
    assert err(ks.semester.kelas_raport, admin, "Ali", sid).code in ("NOT_TAHFIDZ", "FORBIDDEN")
    ks.semester.update(admin, sid, "Semester Ganjil", date(2026, 10, 15), date(2026, 11, 20), False)
    assert err(ks.semester.kelas_raport, guru, KELAS, sid).code == "SEMESTER_NOT_FOUND"
