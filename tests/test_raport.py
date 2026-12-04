"""Raport bulanan (tahap 5): finalisasi, kenaikan level, kunci data, buka kembali, snapshot, PDF — memory & postgres."""

from __future__ import annotations

import io
import re
import json
import zipfile
from datetime import date, timedelta

import pytest

from core.kelas import KelasService, Mark
from core.models import AppError
from core.raport import level_baru
from core.raport_pdf import build_raport_pdf
from core.setoran import SetoranInput
from core.tahfidz import Takaran
from tests.conftest import TODAY, make_user
from tests.test_dashboard import KELAS, MON, THU, TUE, WED, hari, ujian, zk
from tests.test_dashboard import kelas, ks, terisi  # noqa: F401  (fixture)

PERIOD = "2026-11"


def err(fn, *a, **kw) -> AppError:
    with pytest.raises(AppError) as e:
        fn(*a, **kw)
    return e.value


def levels(repo) -> dict[str, int]:
    return {m.nama: m.level for m in repo.murid.list(KELAS)}


def snap(repo, murid_id, period=PERIOD) -> dict:
    return json.loads(repo.raport.get(period, murid_id).snapshot_json)


# --- murni -------------------------------------------------------------------------------------------


def test_level_baru():
    assert level_baru(4, "ya") == 5
    assert level_baru(15, "ya") == 15  # maksimal 15
    assert level_baru(4, "belum_ujian") == 4 and level_baru(4, "tidak") == 4  # tidak pernah turun


# --- finalisasi & kenaikan level ----------------------------------------------------------------------


def test_finalisasi_kelas_menaikkan_hanya_yang_memenuhi(ks, guru, terisi, repo):
    """terisi: Ahmad (L4) & Zaid (L2) memenuhi 4 syarat; Fatimah gagal kehadiran; Aisyah tanpa ziyadah & ujian."""
    draft = ks.raport.kelas_raport(guru, KELAS, PERIOD)
    assert draft["counts"] == {"total": 4, "final": 0, "draft": 4, "akan_naik": 2}
    rows = {m["nama"]: m for m in draft["murid"]}
    assert (rows["Ahmad"]["level_awal"], rows["Ahmad"]["level_akhir"], rows["Ahmad"]["naik"]) == (4, 5, True)
    assert levels(repo) == {"Ahmad": 4, "Zaid": 2, "Fatimah": 3, "Aisyah": 1}  # draft tidak mengubah level

    r = ks.raport.finalize(guru, KELAS, PERIOD)
    assert r["counts"] == {"final": 4, "naik": 2}
    assert levels(repo) == {"Ahmad": 5, "Zaid": 3, "Fatimah": 3, "Aisyah": 1}
    by = {m.nama: m.murid_id for m in repo.murid.list(KELAS)}
    a = repo.raport.get(PERIOD, by["Ahmad"])
    assert a.status == "final" and (a.level_awal, a.level_akhir, a.naik) == (4, 5, True)
    assert a.finalized_by == guru.user_id and a.finalized_at is not None
    f = repo.raport.get(PERIOD, by["Fatimah"])
    assert (f.level_awal, f.level_akhir, f.naik) == (3, 3, False)
    sf = snap(repo, by["Fatimah"])
    assert sf["kenaikan"]["status"] == "tidak" and sf["kenaikan"]["gagal"] == ["kehadiran"]
    sa = snap(repo, by["Aisyah"])
    assert sa["ujian"] is None and sa["kenaikan"]["gagal"] == ["ziyadah"] and sa["level"]["naik"] is False

    # Snapshot Ahmad: tiga nilai terpisah + peringkat + kehadiran.
    s = snap(repo, by["Ahmad"])
    assert (s["ujian"]["nilai"], s["ziyadah"]["nilai"], s["murajaah"]["nilai"]) == (98.5, 85.0, 82.5)
    assert (s["ujian"]["predikat"], s["ziyadah"]["predikat"], s["murajaah"]["predikat"]) == ("mumtaz", "jayyid",
                                                                                             "jayyid")
    assert s["peringkat"]["overall"] == 1 and s["peringkat"]["jumlah"] == 4 and s["peringkat"]["ujian"] == 3
    assert s["kehadiran"]["H"] == 4 and s["level"] == {"awal": 4, "akhir": 5, "naik": True, "maks": False}
    assert len(s["ujian"]["soal"]) == 4 and s["ujian"]["soal"][0]["salah"] == 3

    # Kenaikan otomatis tercatat di audit → riwayat level di detail murid (tahap 4).
    p = ks.dashboard.murid_profil(guru, KELAS, by["Ahmad"], PERIOD)
    assert p["level_riwayat"][-1]["ke"] == 5 and "raport November 2026" in p["level_riwayat"][-1]["alasan"]
    actions = [e.action for e in repo.audit.recent(200)]
    assert actions.count("raport.finalize") == 4

    # Semua sudah final.
    assert err(ks.raport.finalize, guru, KELAS, PERIOD).code == "NOTHING_TO_FINALIZE"
    assert ks.raport.kelas_raport(guru, KELAS, PERIOD)["counts"]["final"] == 4


@pytest.fixture
def satu(ks, admin, guru):
    """Satu murid level 4 dengan bulan yang memenuhi semua syarat — tiap test merusak satu syarat."""
    ks.set_guru(admin, KELAS, guru.user_id)
    ks.set_jadwal(admin, KELAS, "S1", "tahfidz")
    return ks.add_murid(admin, "Ahmad", KELAS, level=4)


def bulan_baik(ks, guru, m, *, nilai=("mumtaz", "jayyid", "mumtaz", "jayyid"), mur="jayyid", absen=(),
               klik=(("salah", 1),)):
    for d, z in zip((MON, TUE, WED, THU), nilai, strict=True):
        if d in absen:
            hari(ks, guru, d, {m.murid_id: (absen[d], None)})
        else:
            hari(ks, guru, d, {m.murid_id: ("H", zk(4, z, mur))})
    if klik is not None:
        ujian(ks, guru, m, list(klik))


@pytest.mark.parametrize("kasus,gagal", [
    ("ujian", "ujian"), ("ziyadah", "ziyadah"), ("murajaah", "murajaah"), ("kehadiran", "kehadiran"),
    ("tanpa_ujian", None),
])
def test_tiap_syarat_gagal_tidak_naik(ks, guru, satu, repo, kasus, gagal):
    kw: dict = {}
    if kasus == "ujian":
        kw["klik"] = [("tahu", 1)] * 3  # soal 1 hancur → 75
    elif kasus == "ziyadah":
        kw["nilai"] = ("jayyid", "maqbul", "maqbul", "jayyid")  # 75
    elif kasus == "murajaah":
        kw["mur"] = "maqbul"
    elif kasus == "kehadiran":
        kw["absen"] = {TUE: "A", WED: "I", THU: "A"}  # alpa + izin = 3
    elif kasus == "tanpa_ujian":
        kw["klik"] = None
    bulan_baik(ks, guru, satu, **kw)
    ks.raport.finalize(guru, KELAS, PERIOD)
    r = repo.raport.get(PERIOD, satu.murid_id)
    assert r.status == "final" and not r.naik and r.level_akhir == 4 and repo.murid.get(satu.murid_id).level == 4
    s = snap(repo, satu.murid_id)
    if gagal:
        assert s["kenaikan"]["status"] == "tidak" and s["kenaikan"]["gagal"] == [gagal]
    else:
        assert s["kenaikan"]["status"] == "belum_ujian" and s["ujian"] is None


def test_semua_syarat_tepat_di_batas_naik(ks, guru, satu, repo):
    # ziyadah 80, murajaah 80, ujian 80 (hancur 1 dari 5 soal → −20), alpa + izin = 2 → naik.
    hari(ks, guru, MON, {satu.murid_id: ("H", zk(4, "jayyid", "jayyid"))})
    hari(ks, guru, TUE, {satu.murid_id: ("A", None)})
    hari(ks, guru, WED, {satu.murid_id: ("I", None)})
    hari(ks, guru, THU, {satu.murid_id: ("S", None)})  # sakit tidak dihitung
    u = ks.ujian.start(guru, KELAS, satu.murid_id, [{"surat": 78, "ayat": i} for i in range(1, 6)])
    assert ks.ujian.finish(guru, KELAS, u["ujian_id"], [{"soal": 1, "jenis": "tahu"}] * 3)["nilai"] == 80.0
    ks.raport.finalize(guru, KELAS, PERIOD, [satu.murid_id])
    assert repo.murid.get(satu.murid_id).level == 5


def test_level_15_tetap_15(ks, admin, guru, satu, repo):
    ks.set_level(admin, satu.murid_id, 15, "Hafal 30 juz")
    for d in (MON, TUE):
        hari(ks, guru, d, {satu.murid_id: ("H", {"takaran": Takaran(halaman=1), "nilai_setoran": "mumtaz",
                                                 "nilai_murajaah": "mumtaz"})})  # 15 baris = minimal level 15
    ujian(ks, guru, satu, [])
    ks.raport.finalize(guru, KELAS, PERIOD)
    r = repo.raport.get(PERIOD, satu.murid_id)
    assert (r.level_awal, r.level_akhir, r.naik) == (15, 15, False) and repo.murid.get(satu.murid_id).level == 15
    s = snap(repo, satu.murid_id)
    assert s["kenaikan"]["status"] == "ya" and s["level"]["maks"] is True
    assert not any(e.action == "murid.level" and "otomatis" in e.reason for e in repo.audit.recent(100))


def test_finalisasi_per_murid_lalu_sisanya(ks, guru, terisi, repo):
    A = terisi["Ahmad"]
    r = ks.raport.finalize(guru, KELAS, PERIOD, [A.murid_id])
    assert r["final"] == [A.murid_id] and repo.murid.get(A.murid_id).level == 5
    lst = ks.raport.kelas_raport(guru, KELAS, PERIOD)
    assert lst["counts"]["final"] == 1 and lst["counts"]["draft"] == 3
    assert err(ks.raport.finalize, guru, KELAS, PERIOD, [A.murid_id]).code == "RAPORT_FINAL"
    r = ks.raport.finalize(guru, KELAS, PERIOD)  # sekelas: hanya yang belum final
    assert len(r["final"]) == 3 and A.murid_id not in r["final"]
    assert repo.murid.get(A.murid_id).level == 5  # tidak naik dua kali


def test_validasi_finalisasi(ks, admin, guru, terisi, repo, clock):
    A, S = terisi["Ahmad"], terisi["Aisyah"]
    assert err(ks.raport.finalize, admin, KELAS, PERIOD).code == "RAPORT_GURU_ONLY"
    lain = make_user(repo, "Guru B")
    assert err(ks.raport.finalize, lain, KELAS, PERIOD).code == "FORBIDDEN_KELAS"
    assert err(ks.raport.finalize, guru, KELAS, "2026-12").code == "PERIOD_IN_FUTURE"
    assert err(ks.raport.finalize, guru, KELAS, PERIOD, []).code == "VALIDATION_ERROR"
    assert err(ks.raport.finalize, guru, KELAS, PERIOD, [A.murid_id, A.murid_id]).code == "VALIDATION_ERROR"
    ali = ks.add_murid(admin, "Lain", "Ali")
    assert err(ks.raport.finalize, guru, KELAS, PERIOD, [ali.murid_id]).code == "MURID_NOT_IN_KELAS"
    # Ujian masih berjalan → harus diselesaikan/dibatalkan dulu; tidak ada yang ditulis (semua atau tidak sama sekali).
    ks.ujian.start(guru, KELAS, S.murid_id, [{"surat": 78, "ayat": 1}])
    e = err(ks.raport.finalize, guru, KELAS, PERIOD)
    assert e.code == "EXAM_IN_PROGRESS" and "Aisyah" in e.message
    assert repo.raport.list(period=PERIOD) == [] and repo.murid.get(A.murid_id).level == 4
    ks.set_jadwal(admin, "Utsman", "S1", "template")
    assert err(ks.raport.kelas_raport, admin, "Utsman", PERIOD).code == "NOT_TAHFIDZ"


# --- kunci data ----------------------------------------------------------------------------------------


def test_data_terkunci_setelah_final(ks, admin, guru, terisi, repo, clock):
    A, Z = terisi["Ahmad"], terisi["Zaid"]
    ks.raport.finalize(guru, KELAS, PERIOD, [A.murid_id])

    # Absensi & setoran murid yang final ditolak — guru maupun admin (walau beralasan).
    e = err(ks.save_pertemuan, guru, KELAS, THU, "S1", marks=[Mark(A.murid_id, "S")])
    assert e.code == "RAPORT_FINAL" and e.status == 409 and "Ahmad" in e.message
    assert err(ks.save_pertemuan, admin, KELAS, MON, "S1", marks=[Mark(A.murid_id, "A")],
               reason="koreksi").code == "RAPORT_FINAL"
    assert err(ks.save_pertemuan, guru, KELAS, THU, "S1",
               setoran=[SetoranInput(A.murid_id, takaran=Takaran(baris=9), nilai_setoran="mumtaz")]).code == \
        "RAPORT_FINAL"
    # Isian sekelas (mode, materi tajwid/tahsin) terkunci bila ada satu raport final di kelas itu.
    assert err(ks.save_pertemuan, guru, KELAS, TODAY, "S1", mode="tajwid", catatan_tajwid="Mad").code == \
        "RAPORT_FINAL"
    # Murid lain yang belum final tetap bisa diisi; bulan lain tidak terkunci.
    ks.save_pertemuan(guru, KELAS, THU, "S1", marks=[Mark(Z.murid_id, "S")])
    v = ks.get_pertemuan(guru, KELAS, THU, "S1")
    assert v.raport_final == {A.murid_id} and v.header_locked
    ks.save_pertemuan(admin, KELAS, date(2026, 10, 30), "S1", marks=[Mark(A.murid_id, "H")], reason="susulan")

    # Ujian: tidak bisa mulai / buka kembali / batal untuk murid yang raportnya final.
    uid = next(u.ujian_id for u in repo.ujian.list() if u.murid_id == A.murid_id)
    assert err(ks.ujian.reopen, guru, KELAS, uid, "ulang").code == "RAPORT_FINAL"
    assert err(ks.ujian.reopen, admin, KELAS, uid, "ulang").code == "RAPORT_FINAL"
    ks.ujian.reopen(admin, KELAS, next(u.ujian_id for u in repo.ujian.list() if u.murid_id == Z.murid_id), "ulang")
    ov = ks.ujian.overview(guru, KELAS, PERIOD)
    assert {r["nama"]: r["raport_final"] for r in ov["murid"]}["Ahmad"] is True

    # Catatan raport final ikut terkunci.
    assert err(ks.raport.set_catatan, guru, KELAS, PERIOD, A.murid_id, "x").code == "RAPORT_FINAL"


def test_ujian_baru_ditolak_setelah_final(ks, guru, satu, repo):
    hari(ks, guru, MON, {satu.murid_id: ("H", zk(4, "jayyid", "jayyid"))})
    ks.raport.finalize(guru, KELAS, PERIOD)
    e = err(ks.ujian.start, guru, KELAS, satu.murid_id, [{"surat": 78, "ayat": 1}])
    assert e.code == "RAPORT_FINAL"
    assert repo.ujian.list() == []


# --- buka kembali ---------------------------------------------------------------------------------------


def test_buka_kembali_membatalkan_kenaikan(ks, admin, guru, terisi, repo):
    A, F = terisi["Ahmad"], terisi["Fatimah"]
    ks.raport.finalize(guru, KELAS, PERIOD)
    assert levels(repo)["Ahmad"] == 5
    assert err(ks.raport.reopen, admin, KELAS, PERIOD, "  ").code == "REASON_REQUIRED"
    lain = make_user(repo, "Guru B")
    assert err(ks.raport.reopen, lain, KELAS, PERIOD, "x").code == "FORBIDDEN_KELAS"

    r = ks.raport.reopen(admin, KELAS, PERIOD, "Koreksi absensi Ahmad", [A.murid_id])
    assert r["draft"] == [A.murid_id] and r["level_dikembalikan"] == [A.murid_id]
    assert repo.raport.get(PERIOD, A.murid_id).status == "draft" and levels(repo)["Ahmad"] == 4
    assert err(ks.raport.reopen, admin, KELAS, PERIOD, "lagi", [A.murid_id]).code == "NOT_FINAL"
    e = next(x for x in repo.audit.recent(50) if x.action == "raport.reopen")
    assert e.reason == "Koreksi absensi Ahmad" and json.loads(e.before_json)["status"] == "final"
    assert any(x.action == "murid.level" and "dibuka kembali" in x.reason for x in repo.audit.recent(50))

    # Data Ahmad bisa dikoreksi lagi; murid lain tetap terkunci.
    ks.save_pertemuan(admin, KELAS, MON, "S1", marks=[Mark(A.murid_id, "A")], reason="ternyata alpa")
    assert err(ks.save_pertemuan, admin, KELAS, MON, "S1", marks=[Mark(F.murid_id, "H")],
               reason="x").code == "RAPORT_FINAL"

    # Guru kelas juga boleh membuka kembali (sekelas), Fatimah tidak naik → level tidak berubah.
    r = ks.raport.reopen(guru, KELAS, PERIOD, "Revisi catatan")
    assert sorted(r["draft"]) == sorted(m.murid_id for m in repo.murid.list(KELAS) if m.nama != "Ahmad")
    assert levels(repo) == {"Ahmad": 4, "Zaid": 2, "Fatimah": 3, "Aisyah": 1}
    assert err(ks.raport.reopen, guru, KELAS, PERIOD, "x").code == "NOT_FINAL"


def test_buka_kembali_level_sudah_diubah_manual(ks, admin, guru, terisi, repo):
    A = terisi["Ahmad"]
    ks.raport.finalize(guru, KELAS, PERIOD, [A.murid_id])
    ks.set_level(admin, A.murid_id, 7, "Tes penempatan ulang")
    r = ks.raport.reopen(admin, KELAS, PERIOD, "Koreksi")
    assert r["level_dikembalikan"] == [] and r["level_tidak_dikembalikan"][0]["level"] == 7
    assert repo.murid.get(A.murid_id).level == 7  # keputusan manual admin tidak ditimpa
    e = next(x for x in repo.audit.recent(50) if x.action == "raport.reopen")
    assert "tidak dikembalikan" in e.reason


def test_bulan_berikutnya_final_menolak_buka_kembali(ks, admin, guru, satu, repo, clock):
    bulan_baik(ks, guru, satu)
    ks.raport.finalize(guru, KELAS, PERIOD)
    assert repo.murid.get(satu.murid_id).level == 5
    clock.set_wib(date(2026, 12, 4), "13:20")
    dec = [date(2026, 12, d) for d in (1, 2, 3)]
    for d in dec:
        hari(ks, guru, d, {satu.murid_id: ("H", zk(5, "mumtaz", "mumtaz"))})
    ujian(ks, guru, satu, [])
    ks.raport.finalize(guru, KELAS, "2026-12")
    assert repo.murid.get(satu.murid_id).level == 6
    e = err(ks.raport.reopen, admin, KELAS, PERIOD, "koreksi")
    assert e.code == "LATER_FINAL" and "Desember 2026" in e.message
    # Urutan yang benar: buka Desember dulu (6 → 5), lalu November (5 → 4).
    ks.raport.reopen(admin, KELAS, "2026-12", "koreksi")
    ks.raport.reopen(admin, KELAS, PERIOD, "koreksi")
    assert repo.murid.get(satu.murid_id).level == 4
    # Finalisasi bulan lama ditolak bila bulan sesudahnya sudah final.
    ks.raport.finalize(guru, KELAS, "2026-12")
    assert err(ks.raport.finalize, guru, KELAS, PERIOD).code == "LATER_FINAL"
    lst = ks.raport.kelas_raport(guru, KELAS, PERIOD)
    assert lst["murid"][0]["later_final"] == "2026-12"


# --- snapshot ---------------------------------------------------------------------------------------------


def test_snapshot_beku_dan_maqbul_menunggu(ks, admin, guru, satu, repo, clock):
    """Setoran ziyadah terakhir bulan itu yang masih menunggu konversi dihitung Maqbul di snapshot; setoran bulan
    berikutnya (yang mengonversinya di hitungan langsung) dan perubahan data lain tidak mengubah raport final."""
    nov30, dec1 = date(2026, 11, 30), date(2026, 12, 1)
    hari(ks, guru, MON, {satu.murid_id: ("H", zk(4, "jayyid", "jayyid"))})
    clock.set_wib(nov30, "13:20")
    hari(ks, guru, nov30, {satu.murid_id: ("H", zk(2, "mumtaz", "jayyid"))})  # kurang 2 → Maqbul otomatis
    ujian(ks, guru, satu, [])
    ks.raport.set_catatan(guru, KELAS, PERIOD, satu.murid_id, "Tingkatkan setoran")
    ks.raport.finalize(guru, KELAS, PERIOD)
    s1 = repo.raport.get(PERIOD, satu.murid_id).snapshot_json
    d = json.loads(s1)
    assert d["ziyadah"]["nilai"] == 75.0 and d["ziyadah"]["menunggu"] == [nov30.isoformat()]  # (80 + 70) / 2
    assert d["kenaikan"]["status"] == "tidak" and d["catatan_guru"] == "Tingkatkan setoran"

    # Desember: setoran mencapai target 6 dengan Mumtaz → hitungan langsung mengonversi November jadi Mumtaz.
    clock.set_wib(dec1, "13:20")
    hari(ks, guru, dec1, {satu.murid_id: ("H", zk(6, "mumtaz", "jayyid"))})
    assert ks.dashboard.rekap(KELAS, PERIOD).murid[0].ziyadah == pytest.approx(85)
    ks.update_murid(admin, satu.murid_id, nama="Ahmad Baru")
    assert repo.raport.get(PERIOD, satu.murid_id).snapshot_json == s1
    lst = ks.raport.kelas_raport(guru, KELAS, PERIOD)
    m = lst["murid"][0]
    assert m["status"] == "final" and m["data"]["ziyadah"]["nilai"] == 75.0 and m["nama"] == "Ahmad"

    # Buka kembali → draft dihitung ulang dari data sekarang; finalisasi ulang membekukan angka baru.
    ks.raport.reopen(admin, KELAS, PERIOD, "Setoran 1 Des sudah menebus")
    m = ks.raport.kelas_raport(guru, KELAS, PERIOD)["murid"][0]
    assert m["status"] == "draft" and m["data"]["ziyadah"]["nilai"] == 85.0 and m["nama"] == "Ahmad Baru"
    assert m["catatan_guru"] == "Tingkatkan setoran"  # catatan tetap
    ks.raport.finalize(guru, KELAS, PERIOD)
    d2 = snap(repo, satu.murid_id)
    assert d2["ziyadah"]["nilai"] == 85.0 and d2["ziyadah"]["menunggu"] == [] and d2["murid"]["nama"] == "Ahmad Baru"
    # Snapshot pertama tetap bisa ditelusuri di audit finalisasi sebelumnya.
    assert sum(1 for e in repo.audit.recent(100) if e.action == "raport.finalize") == 2


def test_murid_pindah_kelas_tetap_tampil_dengan_raport_final(ks, admin, guru, terisi, repo):
    A = terisi["Ahmad"]
    ks.raport.finalize(guru, KELAS, PERIOD, [A.murid_id])
    ks.update_murid(admin, A.murid_id, kelas="Ali")
    lst = ks.raport.kelas_raport(admin, KELAS, PERIOD)
    a = next(m for m in lst["murid"] if m["murid_id"] == A.murid_id)
    assert a["status"] == "final" and a["aktif"] is False and lst["counts"]["total"] == 4


# --- PDF ------------------------------------------------------------------------------------------------


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)


def test_pdf_murid_lengkap_dan_tanpa_ujian(ks, guru, terisi, clock):
    A, S = terisi["Ahmad"], terisi["Aisyah"]
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", mode="tajwid", catatan_tajwid="Idgham bighunnah",
                      catatan_tahsin="Makhraj huruf halq", marks=[Mark(A.murid_id, "H")])
    ks.raport.set_catatan(guru, KELAS, PERIOD, A.murid_id, "Hafalan lancar, pertahankan.")
    name, pdf = ks.raport.pdf(guru, KELAS, PERIOD, A.murid_id)
    assert name.startswith("raport-2026-11-Ahmad") and pdf[:4] == b"%PDF"
    text = _pdf_text(pdf)
    for want in ("Ahmad", "November 2026", "DRAFT", "98,5", "Mumtaz", "85", "82,5", "Peringkat 1 dari 4",
                 "Idgham bighunnah", "Makhraj huruf halq", "Hafalan lancar", "Kepala madrasah", "Guru kelas",
                 "Rincian ujian", "4 → 5"):
        assert want in text, want

    name, pdf = ks.raport.pdf(guru, KELAS, PERIOD, S.murid_id)  # murid tanpa ujian & tanpa ziyadah
    text = _pdf_text(pdf)
    assert "Aisyah" in text and "Belum ujian bulan ini" in text and "belum mengikuti ujian" in text

    ks.raport.finalize(guru, KELAS, PERIOD)
    _, pdf = ks.raport.pdf(guru, KELAS, PERIOD, A.murid_id)
    assert "FINAL" in _pdf_text(pdf) and "DRAFT" not in _pdf_text(pdf)

    name, z = ks.raport.zip(guru, KELAS, PERIOD)
    assert name == "raport-2026-11-Umar.zip"
    with zipfile.ZipFile(io.BytesIO(z)) as f:
        names = f.namelist()
        assert len(names) == 4 and all(n.endswith(".pdf") and f.read(n)[:4] == b"%PDF" for n in names)
    assert err(ks.raport.pdf, guru, KELAS, PERIOD, "tidak-ada").code == "RAPORT_NOT_FOUND"


def test_pdf_snapshot_menunggu_dan_kosong(clock):
    """Builder PDF langsung dari snapshot minimal (murid tanpa data sama sekali + catatan panjang)."""
    entry = {"murid_id": "x" * 8, "status": "final", "finalized_at": "2026-11-30T07:00:00Z", "data": {
        "madrasah": "MDA Test", "period": PERIOD, "period_label": "November 2026", "kelas": KELAS, "guru": "",
        "murid": {"murid_id": "x", "nama": "Murid <Baru> & Co", "nis": ""},
        "level": {"awal": 1, "akhir": 1, "naik": False, "maks": False},
        "kenaikan": {"status": "tidak", "gagal": ["ziyadah", "murajaah"], "syarat": [
            {"kode": "ujian", "label": "Ujian ≥ 80", "nilai": None, "lulus": None},
            {"kode": "ziyadah", "label": "Rata-rata ziyadah ≥ 80", "nilai": None, "lulus": False},
            {"kode": "murajaah", "label": "Rata-rata murajaah ≥ 80", "nilai": None, "lulus": False},
            {"kode": "kehadiran", "label": "Alpa + izin ≤ 2", "nilai": 0, "lulus": True}]},
        "kehadiran": {"H": 0, "S": 0, "I": 0, "A": 0, "pertemuan": 0, "penyebut": 0, "pct": None},
        "ujian": None,
        "ziyadah": {"nilai": 70.0, "predikat": "maqbul", "label": "Maqbul", "n": 1, "baris": 2,
                    "jumlah": "2 baris", "rentang": "", "menunggu": ["2026-11-30"]},
        "murajaah": {"nilai": None, "predikat": None, "label": "", "pr": {"nilai": None}, "n_pr": 0,
                     "ulang": {"nilai": None}, "n_ulang": 0, "baris_pr": 0, "baris_ulang": 0, "baris": 0,
                     "jumlah": "0 baris", "jumlah_pr": "0 baris", "jumlah_ulang": "0 baris"},
        "peringkat": {"overall": None, "overall_mode": "belum_ujian", "sementara": False, "jumlah": 1,
                      "ujian": None, "ziyadah": 1, "murajaah": None},
        "materi": [], "catatan_guru": "Baris satu\n" + "panjang " * 200,
    }}
    text = _pdf_text(build_raport_pdf(entry, clock()))
    assert "Murid <Baru> & Co" in text and "30 November 2026" in text and "dihitung Maqbul" in text
    assert "Tidak ada catatan materi" in text


# --- detail tambahan raport (contoh raport madrasah) ------------------------------------------------------


def test_tanggal_absen_dan_keterangan_level():
    from core.raport_pdf import _tanggal_absen, keterangan_level

    assert _tanggal_absen([{"date": "2026-10-23", "status": "A"}, {"date": "2026-10-05", "status": "A"},
                           {"date": "2026-10-12", "status": "S"}]) == "Alpa 5 & 23 Okt · Sakit 12 Okt"
    assert _tanggal_absen([]) == ""
    syarat = [{"kode": "ujian", "nilai": 67.0, "lulus": False}, {"kode": "ziyadah", "nilai": 93.6, "lulus": True},
              {"kode": "murajaah", "nilai": 81.6, "lulus": True}, {"kode": "kehadiran", "nilai": 3, "lulus": False}]
    d = {"level": {"awal": 7, "akhir": 7, "naik": False, "maks": False},
         "kenaikan": {"status": "tidak", "syarat": syarat}}
    judul, alasan = keterangan_level(d, final=True)
    assert judul == "Kenaikan level ditangguhkan, ananda tetap di Level 7."
    assert alasan == ("Alasan: ujian akhir bulan Rasib (67) masih di bawah standar minimal Jayyid; "
                      "alpa + izin 3 kali (maksimal 2).")
    for s in syarat:
        s["lulus"] = True
    syarat[0]["nilai"], syarat[3]["nilai"] = 92.5, 0
    d = {"level": {"awal": 5, "akhir": 6, "naik": True, "maks": False}, "kenaikan": {"status": "ya", "syarat": syarat}}
    judul, alasan = keterangan_level(d, final=True)
    assert judul == "Alhamdulillah, ananda memenuhi syarat naik dari Level 5 ke Level 6."
    assert alasan.startswith("Ujian akhir bulan Mumtaz (92,5), rata-rata ziyadah Mumtaz (93,6)")


def test_raport_ringkasan_hafalan_absen_dan_pdf_semua(ks, guru, terisi, repo):
    s = repo.settings.get()
    s.tahun_ajaran = "Ke-2"
    repo.settings.save(s)
    F = terisi["Fatimah"]
    e = ks.raport.entry(guru, KELAS, PERIOD, F.murid_id)["data"]
    assert e["tahun_ajaran"] == "Ke-2"
    assert [a["status"] for a in e["kehadiran"]["absen"]] == ["A", "I", "A"]
    assert (e["ziyadah"]["hari"], e["ziyadah"]["rata_baris"]) == (1, 3.0)

    name, pdf = ks.raport.pdf_semua(guru, KELAS, PERIOD)
    assert name == "raport-2026-11-Umar-semua.pdf" and pdf[:4] == b"%PDF"
    from pypdf import PdfReader

    pages = [p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages]
    text = "\n".join(pages)
    for want in ("Ahmad", "Zaid", "Fatimah", "Aisyah", "Tahun Ajaran Ke-2", "Ringkasan capaian hafalan",
                 "Tidak hadir:", "Alpa 9 & 11 Nov · Izin 10 Nov", "Kenaikan level ditangguhkan"):
        assert want in text, want
    # tiap murid mulai di halaman baru dengan nomor halaman sendiri
    assert sum(1 for p in pages if "RAPORT MURID" in p) == 4
    assert [bool(re.search(r"Halaman 1\b", p)) for p in pages].count(True) == 4
