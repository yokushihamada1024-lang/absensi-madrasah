"""Dashboard pemantauan (tahap 4): aturan skor overall/peringkat/naik level (murni) + rekap lewat KelasService
(memory + postgres)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import dashboard as dash
from core.dashboard import BELUM_UJIAN, PENUH, SEMENTARA, MuridRekap
from core.kelas import KelasService, Mark
from core.models import AppError
from core.setoran import SetoranInput
from core.tahfidz import SetoranRow, Takaran, evaluate_setoran
from tests.conftest import TODAY, make_user

D = Decimal
KELAS = "Umar"
MON, TUE, WED, THU = (TODAY - timedelta(days=4 - i) for i in range(4))  # 9–12 Nov 2026
PERIOD = "2026-11"


# --- murni -------------------------------------------------------------------------------------------


def mk(nama, level, ujian, z, m, hadir, alpa=0, izin=0, sakit=0) -> MuridRekap:
    pct = dash.hadir_pct(hadir, izin, alpa)
    r = MuridRekap(murid_id=nama.lower(), nama=nama, nis="", level=level, hadir=hadir, alpa=alpa, izin=izin,
                   sakit=sakit, hadir_pct=pct, ujian=None if ujian is None else D(str(ujian)),
                   ziyadah=None if z is None else D(str(z)), murajaah=None if m is None else D(str(m)))
    r.skor_sementara = dash.skor_sementara(r.ziyadah, r.murajaah, pct)
    if r.ujian is not None:
        r.overall, r.overall_mode = dash.skor_penuh(r.ujian, r.ziyadah, r.murajaah, pct), PENUH
    return r


def test_contoh_blueprint_5_1():
    # Ahmad: 27,45 + 26,10 + 25,50 + 9,47 = 88,52 (hadir 18/19 = 94,74%)
    assert dash.hadir_pct(18, 0, 1) == D("94.74")
    ahmad = mk("Ahmad", 8, 91.5, 87.0, 85.0, hadir=18, alpa=1)
    fatimah = mk("Fatimah", 7, 85.0, 88.0, 87.0, hadir=19)
    zaid = mk("Zaid", 9, 88.0, 84.0, 86.5, hadir=17, alpa=2)
    assert (ahmad.overall, fatimah.overall, zaid.overall) == (D("88.52"), D("88.00"), D("86.50"))
    ordered, sementara = dash.rank_overall([zaid, fatimah, ahmad])
    assert not sementara
    assert [(r.nama, r.peringkat) for r in ordered] == [("Ahmad", 1), ("Fatimah", 2), ("Zaid", 3)]
    # Level tidak dibobot: Zaid (level 9) tetap ketiga.
    assert dash.papan(ordered, "level")[0]["nama"] == "Zaid"
    assert [b["nama"] for b in dash.papan(ordered, "ujian")] == ["Ahmad", "Zaid", "Fatimah"]
    assert [b["nilai"] for b in dash.papan(ordered, "ziyadah")] == [88.0, 87.0, 84.0]
    assert [b["nama"] for b in dash.papan(ordered, "murajaah")] == ["Fatimah", "Zaid", "Ahmad"]


def test_seri_skor_sama_level_tertinggi_menang_lalu_seri_penuh():
    a = mk("A", 5, 90, 90, 90, hadir=10)
    b = mk("B", 7, 90, 90, 90, hadir=10)
    c = mk("C", 7, 90, 90, 90, hadir=10)
    d = mk("D", 3, 80, 80, 80, hadir=10)
    assert a.overall == b.overall == c.overall == D("91.00")
    ordered, _ = dash.rank_overall([a, b, c, d])
    # B & C level sama → peringkat sama (1); A level lebih rendah → 3 (bukan 2); D → 4.
    assert [(r.nama, r.peringkat) for r in ordered] == [("B", 1), ("C", 1), ("A", 3), ("D", 4)]


def test_belum_ujian_di_bawah_tanpa_peringkat():
    ujian = mk("Sudah", 1, 70, 70, 70, hadir=5)
    kuat = mk("Kuat", 9, None, 95, 95, hadir=5)  # nilai harian tinggi tetapi belum ujian
    lemah = mk("Lemah", 2, None, 60, 60, hadir=5)
    ordered, sementara = dash.rank_overall([lemah, kuat, ujian])
    assert not sementara
    assert [r.nama for r in ordered] == ["Sudah", "Kuat", "Lemah"]
    assert [r.peringkat for r in ordered] == [1, None, None]
    assert [r.overall_mode for r in ordered] == [PENUH, BELUM_UJIAN, BELUM_UJIAN]
    assert kuat.overall is None


def test_sementara_bila_sekelas_belum_ada_ujian():
    a = mk("A", 2, None, 80, 80, hadir=10)  # 36 + 36 + 10 = 82
    b = mk("B", 4, None, 80, 80, hadir=10)
    c = mk("C", 1, None, 100, None, hadir=5, alpa=5)  # 45 + 0 + 5 = 50
    ordered, sementara = dash.rank_overall([c, a, b])
    assert sementara
    assert [(r.nama, r.overall, r.overall_mode, r.peringkat) for r in ordered] == [
        ("B", D("82.00"), SEMENTARA, 1), ("A", D("82.00"), SEMENTARA, 2), ("C", D("50.00"), SEMENTARA, 3)]


def test_kelas_kosong():
    assert dash.rank_overall([]) == ([], False)


@pytest.mark.parametrize("u,z,m,alpa,izin,status,gagal", [
    (80, 80, 80, 1, 1, "ya", ()),  # tepat di batas
    (79.99, 90, 90, 0, 0, "tidak", ("ujian",)),
    (90, 79.99, 90, 0, 0, "tidak", ("ziyadah",)),
    (90, 90, 79.99, 0, 0, "tidak", ("murajaah",)),
    (90, 90, 90, 2, 1, "tidak", ("kehadiran",)),  # alpa + izin = 3
    (90, None, 90, 0, 0, "tidak", ("ziyadah",)),  # sebulan hanya setoran ulang → tidak ada rata ziyadah
    (90, 90, None, 0, 0, "tidak", ("murajaah",)),
    (None, 90, 90, 0, 0, "belum_ujian", ()),
    (None, 70, 90, 0, 0, "tidak", ("ziyadah",)),  # belum ujian tetapi sudah pasti gagal di syarat lain
    (None, 90, 90, 3, 0, "tidak", ("kehadiran",)),
    (60, 70, 70, 3, 3, "tidak", ("ujian", "ziyadah", "murajaah", "kehadiran")),
])
def test_level_eligibility(u, z, m, alpa, izin, status, gagal):
    def dec(v):
        return None if v is None else D(str(v))

    n = dash.level_eligibility(dec(u), dec(z), dec(m), alpa, izin)
    assert (n.status, n.gagal) == (status, gagal)


def test_sakit_tidak_menurunkan_persen_dan_tidak_membuat_gagal():
    assert dash.hadir_pct(10, 0, 0) == D("100.00")  # sakit tidak ada di penyebut
    assert dash.hadir_pct(0, 0, 0) is None  # hanya sakit / belum diabsen
    r = mk("S", 3, 90, 90, 90, hadir=10, sakit=5)
    assert r.hadir_pct == D("100.00") and r.pertemuan == 15 and r.penyebut == 10


def test_rekap_murid_setoran_ulang_saja_ziyadah_kosong():
    from datetime import UTC, datetime

    from core.models import Murid

    m = Murid(murid_id="m", nama="Umar", kelas=KELAS, level=2, created_at=datetime(2026, 1, 1, tzinfo=UTC))
    rows = [SetoranRow(f"p{i}", date(2026, 11, 2 + i), "setoran", "H", jenis="ulang", baris=30, nilai="mumtaz",
                       level=2, nilai_murajaah="jayyid") for i in range(3)]
    r = dash.rekap_murid(m, rows, evaluate_setoran(rows), D("95"), date(2026, 11, 1), date(2026, 11, 30))
    assert r.ziyadah is None and r.n_ziyadah == 0
    assert r.murajaah == D("85.00")  # (PR 80 + ulang 90) / 2, opsi B
    assert r.naik.status == "tidak" and r.naik.gagal == ("ziyadah",)
    assert r.overall == D("0.30") * D("95") + D("0.30") * D("85") + D("10") and r.hadir == 3


def test_papan_seri_dan_batas():
    rs = [mk(n, lv, 90, 90, 90, hadir=1) for n, lv in (("A", 1), ("B", 5), ("C", 3), ("D", 9))]
    rs[0].ujian = D("99")
    lv = dash.papan(rs, "level", 2)
    assert [(b["nama"], b["rank"]) for b in lv] == [("D", 1), ("B", 2)]
    uj = dash.papan(rs, "ujian", 2)  # B, C, D seri nilai 90 di peringkat 2 → semua ikut tampil (urut level)
    assert [(b["nama"], b["rank"]) for b in uj] == [("A", 1), ("D", 2), ("B", 2), ("C", 2)]
    assert dash.papan([mk("X", 1, None, None, None, hadir=1)], "ziyadah") == []


# --- lewat service (memory + postgres) -----------------------------------------------------------------


def err(fn, *a, **kw) -> AppError:
    with pytest.raises(AppError) as e:
        fn(*a, **kw)
    return e.value


@pytest.fixture
def ks(repo, clock) -> KelasService:
    return KelasService(repo, clock)


@pytest.fixture
def kelas(ks, admin, guru):
    ks.set_guru(admin, KELAS, guru.user_id)
    ks.set_jadwal(admin, KELAS, "S1", "tahfidz")
    return {n: ks.add_murid(admin, n, KELAS, level=lv) for n, lv in
            (("Ahmad", 4), ("Zaid", 2), ("Fatimah", 3), ("Aisyah", 1))}


def hari(ks, actor, d, isi, mode="setoran", kelas=KELAS):
    """isi: {murid_id: (status, kwargs setoran)} dalam satu simpan."""
    marks = [Mark(mid, st) for mid, (st, _) in isi.items()]
    setoran = [SetoranInput(mid, **kw) for mid, (st, kw) in isi.items() if st == "H" and kw is not None]
    return ks.save_pertemuan(actor, kelas, d, "S1", mode=mode, marks=marks, setoran=setoran)


def ujian(ks, guru, murid, klik, kelas=KELAS):
    u = ks.ujian.start(guru, kelas, murid.murid_id, [{"surat": 78, "ayat": i} for i in range(1, 5)])
    return ks.ujian.finish(guru, kelas, u["ujian_id"], [{"soal": s, "jenis": j} for j, s in klik])["nilai"]


def zk(n, nilai, mur=None, **kw):
    return {"takaran": Takaran(baris=n), "nilai_setoran": nilai, "nilai_murajaah": mur, **kw}


@pytest.fixture
def terisi(ks, guru, kelas):
    A, Z, F, S = (kelas[n] for n in ("Ahmad", "Zaid", "Fatimah", "Aisyah"))
    hari(ks, guru, MON, {A.murid_id: ("H", zk(4, "mumtaz", "jayyid")), Z.murid_id: ("H", zk(2, "jayyid", "jayyid")),
                         F.murid_id: ("A", None), S.murid_id: ("H", zk(10, "jayyid", None, jenis="ulang"))})
    hari(ks, guru, TUE, {A.murid_id: ("H", zk(4, "jayyid", "jayyid")), Z.murid_id: ("H", zk(2, "jayyid", "jayyid")),
                         F.murid_id: ("I", None), S.murid_id: ("H", zk(10, "jayyid", None, jenis="ulang"))})
    hari(ks, guru, WED, {A.murid_id: ("H", zk(5, "mumtaz", "mumtaz")), Z.murid_id: ("S", None), F.murid_id: ("A", None),
                         S.murid_id: ("H", zk(10, "jayyid", None, jenis="ulang"))})
    hari(ks, guru, THU, {A.murid_id: ("H", zk(4, "jayyid", "jayyid")), Z.murid_id: ("H", zk(2, "mumtaz", "mumtaz")),
                         F.murid_id: ("H", zk(3, "jayyid", "jayyid")), S.murid_id: ("H", zk(10, "jayyid", None, jenis="ulang"))})
    assert ujian(ks, guru, A, [("salah", 1)] * 3) == 98.5
    assert ujian(ks, guru, Z, [("tahu", 1)]) == 99.0
    assert ujian(ks, guru, F, []) == 100.0
    return kelas


def test_dashboard_kelas_lengkap(ks, guru, terisi):
    d = ks.dashboard.kelas_dashboard(guru, KELAS, PERIOD)
    rows = {r["nama"]: r for r in d["murid"]}
    assert [r["nama"] for r in d["murid"]] == ["Ahmad", "Zaid", "Fatimah", "Aisyah"]
    assert [r["peringkat"] for r in d["murid"]] == [1, 2, 3, None]
    a, z, f, s = rows["Ahmad"], rows["Zaid"], rows["Fatimah"], rows["Aisyah"]

    # Ahmad: ziyadah (90+80+90+80)/4=85, murajaah (80+80+90+80)/4=82,5, hadir 4/4 → 29,55+25,5+24,75+10
    assert (a["ziyadah"]["nilai"], a["murajaah"]["nilai"], a["ujian"]["nilai"]) == (85.0, 82.5, 98.5)
    assert (a["ziyadah"]["predikat"], a["murajaah"]["predikat"], a["ujian"]["predikat"]) == ("jayyid", "jayyid", "mumtaz")
    assert a["overall"] == 89.8 and a["overall_mode"] == "penuh" and a["naik"]["status"] == "ya"
    assert a["hadir"] == {"H": 4, "S": 0, "I": 0, "A": 0, "pertemuan": 4, "penyebut": 4, "pct": 100.0}
    # Zaid: sakit dikeluarkan dari penyebut → 3/3 = 100%.
    assert z["hadir"]["S"] == 1 and z["hadir"]["penyebut"] == 3 and z["hadir"]["pct"] == 100.0
    assert z["overall"] == 89.7 and z["naik"]["status"] == "ya"
    # Fatimah: alpa 2 + izin 1 = 3 → tidak naik walau nilai bagus; hadir 1/4 = 25%.
    assert f["hadir"]["pct"] == 25.0 and f["naik"]["status"] == "tidak" and f["naik"]["gagal"] == ["kehadiran"]
    assert f["overall"] == 80.5
    # Aisyah: sebulan hanya setoran ulang → ziyadah kosong, murajaah dari setoran ulang, belum ujian.
    assert s["ziyadah"]["nilai"] is None and s["murajaah"]["nilai"] == 80.0 and s["ujian"]["nilai"] is None
    assert s["overall"] is None and s["overall_mode"] == "belum_ujian" and s["naik"]["status"] == "tidak"
    assert s["naik"]["gagal"] == ["ziyadah"]

    r = d["ringkasan"]
    assert r["murid"] == 4 and r["pertemuan"] == 4 and (r["ujian_selesai"], r["ujian_total"]) == (3, 4)
    assert r["siap_naik"] == 2 and r["belum_ujian"] == 1 and not r["sementara"] and not d["sementara"]
    assert r["ziyadah"]["nilai"] == 82.78  # rata-rata dari rata-rata murid: (85 + 83,33 + 80) / 3
    assert [t["nama"] for t in d["overall_top"]] == ["Ahmad", "Zaid", "Fatimah"]
    assert [b["nama"] for b in d["papan"]["ujian"]] == ["Fatimah", "Zaid", "Ahmad"]
    assert [b["nama"] for b in d["papan"]["level"]] == ["Ahmad", "Fatimah", "Zaid"]


def test_dashboard_bulan_lain_kosong_dan_sementara(ks, guru, kelas):
    d = ks.dashboard.kelas_dashboard(guru, KELAS, "2026-10")
    assert d["sementara"] and d["ringkasan"]["pertemuan"] == 0
    assert all(r["overall_mode"] == "sementara" and r["naik"]["status"] == "tidak" for r in d["murid"])
    # Tanpa data → semua skor 0, seri penuh menurut level: Ahmad (4) → Fatimah (3) → Zaid (2) → Aisyah (1).
    assert [r["nama"] for r in d["murid"]] == ["Ahmad", "Fatimah", "Zaid", "Aisyah"]
    assert d["papan"]["ziyadah"] == []


def test_sementara_dengan_data(ks, guru, kelas):
    A, Z = kelas["Ahmad"], kelas["Zaid"]
    hari(ks, guru, MON, {A.murid_id: ("H", zk(4, "mumtaz", "jayyid")), Z.murid_id: ("H", zk(2, "jayyid", "mumtaz"))})
    d = ks.dashboard.kelas_dashboard(guru, KELAS, PERIOD)
    rows = {r["nama"]: r for r in d["murid"]}
    assert d["sementara"] and rows["Ahmad"]["overall"] == 0.45 * 90 + 0.45 * 80 + 10  # 86,5
    assert rows["Zaid"]["overall"] == 0.45 * 80 + 0.45 * 90 + 10  # 86,5 → seri skor, Ahmad level lebih tinggi
    assert [(r["nama"], r["peringkat"]) for r in d["murid"][:2]] == [("Ahmad", 1), ("Zaid", 2)]
    # Setelah satu murid ujian, hanya dia yang berperingkat; lainnya "belum ujian".
    ujian(ks, guru, Z, [])
    d = ks.dashboard.kelas_dashboard(guru, KELAS, PERIOD)
    assert not d["sementara"] and d["murid"][0]["nama"] == "Zaid" and d["murid"][0]["peringkat"] == 1
    assert d["murid"][1]["overall_mode"] == "belum_ujian" and d["murid"][1]["peringkat"] is None


def test_tajwid_masuk_kehadiran_tidak_masuk_nilai(ks, guru, kelas):
    A = kelas["Ahmad"]
    hari(ks, guru, MON, {A.murid_id: ("H", zk(4, "jayyid", "jayyid"))})
    hari(ks, guru, TUE, {A.murid_id: ("I", None)}, mode="tajwid")
    d = ks.dashboard.kelas_dashboard(guru, KELAS, PERIOD)
    a = next(r for r in d["murid"] if r["nama"] == "Ahmad")
    assert a["hadir"]["pertemuan"] == 2 and a["hadir"]["I"] == 1 and a["hadir"]["pct"] == 50.0
    assert a["ziyadah"]["n"] == 1 and a["ziyadah"]["nilai"] == 80.0


def test_konversi_nilai_melewati_akhir_bulan_dipakai(ks, guru, kelas, clock, admin):
    """Maqbul otomatis di akhir bulan dikonversi oleh setoran awal bulan berikutnya (rekap memakai riwayat penuh)."""
    A = kelas["Ahmad"]
    clock.set_wib(date(2026, 11, 3), "13:20")
    okt31, nov2 = date(2026, 10, 31), date(2026, 11, 2)
    hari(ks, guru, okt31, {A.murid_id: ("H", zk(2, "jayyid", "jayyid"))})  # level 4, minimal 4 → kurang 2 → Maqbul otomatis
    assert ks.dashboard.rekap(KELAS, "2026-10").murid[0].ziyadah == D("70.00")
    hari(ks, guru, nov2, {A.murid_id: ("H", zk(6, "mumtaz", "jayyid"))})  # target 6 tercapai → dikonversi jadi Mumtaz
    assert ks.dashboard.rekap(KELAS, "2026-10").murid[0].ziyadah == D("90.00")


def test_murid_nonaktif_dan_pindah_tidak_ikut(ks, guru, admin, kelas):
    ks.update_murid(admin, kelas["Zaid"].murid_id, active=False)
    ks.update_murid(admin, kelas["Fatimah"].murid_id, kelas="Ali")
    d = ks.dashboard.kelas_dashboard(guru, KELAS, PERIOD)
    assert {r["nama"] for r in d["murid"]} == {"Ahmad", "Aisyah"}


def test_akses_dan_validasi(ks, admin, guru, kelas, repo):
    lain = make_user(repo, "Guru B")
    assert err(ks.dashboard.kelas_dashboard, lain, KELAS, PERIOD).code == "FORBIDDEN_KELAS"
    assert err(ks.dashboard.murid_profil, lain, KELAS, kelas["Ahmad"].murid_id, PERIOD).code == "FORBIDDEN_KELAS"
    ks.dashboard.kelas_dashboard(admin, KELAS, PERIOD)  # admin boleh membaca
    ks.set_jadwal(admin, "Utsman", "S1", "template")
    assert err(ks.dashboard.kelas_dashboard, admin, "Utsman", PERIOD).code == "NOT_TAHFIDZ"
    assert err(ks.dashboard.kelas_dashboard, admin, "Tidak Ada", PERIOD).code == "KELAS_NOT_FOUND"
    assert err(ks.dashboard.murid_profil, guru, KELAS, "tidak-ada", PERIOD).code == "MURID_NOT_FOUND"
    ali = ks.add_murid(admin, "Lain", "Ali")
    assert err(ks.dashboard.murid_profil, admin, KELAS, ali.murid_id, PERIOD).code == "MURID_NOT_IN_KELAS"


def test_profil_murid(ks, admin, guru, terisi, clock):
    A = terisi["Ahmad"]
    ks.set_level(admin, A.murid_id, 5, "Ujian awal tahun")
    p = ks.dashboard.murid_profil(guru, KELAS, A.murid_id, PERIOD)
    assert p["murid"]["nama"] == "Ahmad" and p["murid"]["level"] == 5 and p["jumlah_murid"] == 4
    assert p["rekap"]["peringkat"] == 1 and p["rekap"]["ziyadah"]["nilai"] == 85.0
    assert [(x["ke"], x["awal"]) for x in p["level_riwayat"]] == [(4, True), (5, False)]
    assert p["level_riwayat"][1]["dari"] == 4 and p["level_riwayat"][1]["alasan"] == "Ujian awal tahun"
    assert [b["period"] for b in p["bulanan"]] == ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
    nov = p["bulanan"][-1]
    assert (nov["ziyadah"], nov["murajaah"], nov["ujian"], nov["hadir_pct"]) == (85.0, 82.5, 98.5, 100.0)
    assert p["bulanan"][0]["ziyadah"] is None and p["bulanan"][0]["ujian"] is None
    assert p["ujian"]["rata"] == 98.5 and p["ujian"]["predikat"] == "mumtaz" and len(p["ujian"]["riwayat"]) == 1
    assert [(k["date"], k["status"]) for k in p["kalender"]] == [(d.isoformat(), "H") for d in (MON, TUE, WED, THU)]
    assert len(p["items"]) == 4 and p["items"][0]["eval"]["nilai_guru"] == "mumtaz"  # daftar setoran + nilai efektif
    assert p["ringkasan"]["ziyadah"]["nilai"] == 85.0

    # Rata-rata ujian lintas bulan: ujian bulan lalu ikut dihitung.
    clock.set_wib(TODAY - timedelta(days=20), "13:20")  # 24 Okt
    ujian(ks, guru, A, [("tahu", 1), ("tahu", 1)])  # 98
    clock.set_wib(TODAY, "13:20")
    p = ks.dashboard.murid_profil(guru, KELAS, A.murid_id, PERIOD)
    assert p["ujian"]["rata"] == 98.25 and [u["period"] for u in p["ujian"]["riwayat"]] == ["2026-10", "2026-11"]
    assert p["bulanan"][-2]["ujian"] == 98.0


def test_admin_overview_lintas_kelas_hanya_tahfidz(ks, admin, guru, terisi, repo):
    g2 = make_user(repo, "Guru C")
    ks.set_guru(admin, "Ali", g2.user_id)
    ks.set_jadwal(admin, "Ali", "S1", "tahfidz")
    ks.set_jadwal(admin, "Utsman", "S1", "template")
    x = ks.add_murid(admin, "Xavier", "Ali", level=9)
    ks.add_murid(admin, "Umum", "Utsman", level=15)
    hari(ks, g2, MON, {x.murid_id: ("H", zk(9, "mumtaz", "mumtaz"))}, kelas="Ali")
    ujian(ks, g2, x, [], kelas="Ali")  # 100
    ov = ks.overview(PERIOD)
    cards = {c["name"]: c for c in ov["kelas"]}
    t = cards[KELAS]["tahfidz"]
    assert t["murid"] == 4 and t["ujian_selesai"] == 3 and t["siap_naik"] == 2 and t["hadir_pct"] is not None
    assert t["ziyadah"]["predikat"] == "jayyid" and t["murajaah"]["nilai"] is not None
    assert cards["Ali"]["tahfidz"]["ujian_selesai"] == 1 and cards["Utsman"]["tahfidz"] is None
    assert cards[KELAS]["absensi"]["H"] == 12  # kartu lama tetap ada

    lt = ov["lintas"]
    assert sorted(lt["kelas_tahfidz"]) == ["Ali", KELAS] and not lt["sementara"]
    p = lt["peringkat"]
    # Xavier: 30 + 27 + 27 + 10 = 94 → teratas, dari kelas Ali; murid kelas non-tahfidz tidak muncul.
    assert [(r["nama"], r["kelas"]) for r in p["overall"]][:2] == [("Xavier", "Ali"), ("Ahmad", KELAS)]
    assert p["overall"][0]["nilai"] == 94.0
    assert "Umum" not in {r["nama"] for k in p.values() for r in k}
    assert p["level"][0]["nama"] == "Xavier" and p["level"][0]["nilai"] == 9
    assert p["ujian"][0]["nilai"] == 100.0
    # Murid belum ujian (Aisyah) tidak ikut overall lintas kelas.
    assert "Aisyah" not in {r["nama"] for r in p["overall"]}
