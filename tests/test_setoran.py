"""Isian Tahfidz harian lewat KelasService (memory + postgres): setoran, target, nilai efektif, PR murajaah, akses."""

from __future__ import annotations

from datetime import timedelta

import pytest

from core.kelas import KelasService, Mark
from core.models import AppError
from core.setoran import SetoranInput
from core.tahfidz import Takaran
from tests.conftest import TODAY, make_user

KELAS = "Umar"
MON, TUE, WED, THU = (TODAY - timedelta(days=4 - i) for i in range(4))  # 9–12 Nov 2026 (TODAY = Jumat 13)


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
    a = ks.add_murid(admin, "Ahmad", KELAS, level=4)
    b = ks.add_murid(admin, "Zaid", KELAS, level=2)
    return {"Ahmad": a, "Zaid": b}


def save(ks, actor, d, mid, status="H", reason="", **kw):
    """Simpan kehadiran + setoran satu murid (keadaan lengkap baris)."""
    s = SetoranInput(mid, **kw) if status == "H" else None
    return ks.save_pertemuan(actor, KELAS, d, "S1", marks=[Mark(mid, status)], setoran=[s] if s else [],
                             reason=reason)


def row(view, mid) -> dict:
    return view.tahfidz[mid]


def b(n: int) -> Takaran:
    return Takaran(baris=n)


# --- nilai efektif & target -------------------------------------------------------------------


def test_contoh_senin_selasa_lewat_service(ks, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    v = save(ks, guru, MON, aid, takaran=b(2), nilai_setoran="jayyid", dari_surat=78, dari_ayat=1, sampai_surat=78,
             sampai_ayat=5)
    r = row(v, aid)
    assert (r["baris"], r["takaran"], r["level_snapshot"]) == (2, {"juz": 0, "lembar": 0, "halaman": 0, "baris": 2}, 4)
    assert r["eval"]["status"] == "menunggu" and r["eval"]["nilai_efektif"] == "maqbul" and r["eval"]["below_target"]
    assert r["target"] == {"minimal": 4, "kurang_kemarin": 0, "target": 4, "kurang_dari": None}

    # Selasa sebelum diisi: "minimal 4 · target 6 (kurang kemarin 2)" — pertemuan belum ada pun sudah terhitung.
    v = ks.get_pertemuan(guru, KELAS, TUE, "S1")
    assert not v.exists
    assert row(v, aid)["target"] == {"minimal": 4, "kurang_kemarin": 2, "target": 6, "kurang_dari": MON.isoformat()}
    assert row(v, kelas["Zaid"].murid_id)["target"]["target"] == 2

    save(ks, guru, TUE, aid, takaran=b(6), nilai_setoran="mumtaz")
    mon = row(ks.get_pertemuan(guru, KELAS, MON, "S1"), aid)["eval"]
    assert (mon["status"], mon["nilai_efektif"], mon["ref_date"]) == ("dikonversi", "mumtaz", TUE.isoformat())
    assert mon["alasan"] == "Maqbul otomatis (kurang 2 baris), dikonversi jadi Mumtaz 10/11"

    # Koreksi Selasa jadi 5 baris → Senin otomatis jadi Maqbul final (nilai efektif tidak disimpan).
    save(ks, guru, TUE, aid, takaran=b(5), nilai_setoran="mumtaz")
    mon = row(ks.get_pertemuan(guru, KELAS, MON, "S1"), aid)["eval"]
    assert (mon["status"], mon["nilai_efektif"]) == ("maqbul_final", "maqbul")

    d = ks.murid_detail(guru, KELAS, aid, "2026-11")
    assert [i["date"] for i in d["items"]] == [MON.isoformat(), TUE.isoformat()]
    assert d["items"][0]["rentang"] == "An-Naba' 1–5" and d["items"][0]["jumlah"] == "2 baris"
    assert d["items"][0]["eval"]["nilai_guru"] == "jayyid" and "Maqbul final" in d["items"][0]["eval"]["alasan"]
    assert d["ringkasan"]["ziyadah"]["nilai"] == 80.0 and d["ringkasan"]["ziyadah"]["predikat"] == "jayyid"


def test_absen_di_pertemuan_setoran_berikutnya_maqbul_final(ks, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    save(ks, guru, MON, aid, takaran=b(1), nilai_setoran="jayyid")
    save(ks, guru, TUE, aid, status="S")
    save(ks, guru, WED, aid, takaran=b(10), nilai_setoran="mumtaz")
    mon = row(ks.get_pertemuan(guru, KELAS, MON, "S1"), aid)["eval"]
    assert (mon["status"], mon["ref_date"]) == ("maqbul_final", TUE.isoformat())
    assert row(ks.get_pertemuan(guru, KELAS, WED, "S1"), aid)["target"]["target"] == 4


def test_tajwid_dan_setoran_ulang_dilewati(ks, guru, kelas):
    aid, zid = kelas["Ahmad"].murid_id, kelas["Zaid"].murid_id
    save(ks, guru, MON, aid, takaran=b(2), nilai_setoran="jayyid")
    ks.save_pertemuan(guru, KELAS, TUE, "S1", mode="tajwid", marks=[Mark(aid, "H"), Mark(zid, "H")])
    v = save(ks, guru, WED, aid, jenis="ulang", takaran=Takaran(juz=1, lembar=2), nilai_setoran="mumtaz")
    assert row(v, aid)["takaran"] == {"juz": 1, "lembar": 2, "halaman": 0, "baris": 0} and row(v, aid)["eval"] is None
    v = ks.get_pertemuan(guru, KELAS, THU, "S1")
    assert row(v, aid)["target"]["target"] == 6  # Selasa tajwid & Rabu setoran ulang dilewati
    save(ks, guru, THU, aid, takaran=b(6), nilai_setoran="jayyid")
    assert row(ks.get_pertemuan(guru, KELAS, MON, "S1"), aid)["eval"]["nilai_efektif"] == "jayyid"
    d = ks.murid_detail(guru, KELAS, aid, "2026-11")
    assert d["ringkasan"]["murajaah"]["ulang"] == 90.0 and d["ringkasan"]["murajaah"]["nilai"] == 90.0
    assert d["ringkasan"]["murajaah"]["baris"] == 360
    assert [i["mode"] for i in d["items"]] == ["setoran", "tajwid", "setoran", "setoran"]


def test_level_snapshot_tetap(ks, admin, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    save(ks, guru, MON, aid, takaran=b(4), nilai_setoran="jayyid")
    ks.set_level(admin, aid, 6, "Naik level")
    v = save(ks, guru, MON, aid, takaran=b(4), nilai_setoran="mumtaz")
    assert row(v, aid)["level_snapshot"] == 4 and row(v, aid)["eval"]["status"] == "cukup"
    assert row(ks.get_pertemuan(guru, KELAS, TUE, "S1"), aid)["target"]["minimal"] == 6


# --- PR murajaah ------------------------------------------------------------------------------


def test_pr_terisi_otomatis_disetor_dan_diganti(ks, repo, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    save(ks, guru, MON, aid, takaran=b(4), nilai_setoran="jayyid", pr_next=["An-Naba' 1–20", "An-Nazi'at 1–10"])
    v = ks.get_pertemuan(guru, KELAS, TUE, "S1")
    due = row(v, aid)["pr_due"]
    assert [(p["slot"], p["isi"], p["assigned_date"], p["takaran"]) for p in due] == [
        (1, "An-Naba' 1–20", MON.isoformat(), None), (2, "An-Nazi'at 1–10", MON.isoformat(), None)]
    p1 = due[0]["pr_id"]
    v = save(ks, guru, TUE, aid, takaran=b(4), nilai_setoran="jayyid", nilai_murajaah="mumtaz",
             pr_setor={p1: Takaran(halaman=1, baris=5)}, pr_next=["'Abasa 1–42"])
    r = row(v, aid)
    assert r["pr_due"][0]["takaran"] == {"juz": 0, "lembar": 0, "halaman": 1, "baris": 5}
    assert r["pr_due"][0]["baris"] == 20 and r["pr_due"][1]["takaran"] is None
    assert r["pr_next"] == ["'Abasa 1–42", "", ""] and r["nilai_murajaah"] == "mumtaz"
    st = {p.isi: p for p in repo.murajaah_pr.list_for([aid])}
    assert (st["An-Naba' 1–20"].status, st["An-Naba' 1–20"].disetor_baris) == ("disetor", 20)
    assert st["An-Nazi'at 1–10"].status == "aktif"  # slot 2 tidak disetor & tidak diganti → pindah

    # Rabu: PR slot 1 (baru) + slot 2 (lama, belum disetor) terisi otomatis.
    due = row(ks.get_pertemuan(guru, KELAS, WED, "S1"), aid)["pr_due"]
    assert [p["isi"] for p in due] == ["'Abasa 1–42", "An-Nazi'at 1–10"]
    # PR baru di slot 2 padahal yang lama belum disetor → yang lama "diganti" (tidak disetor).
    save(ks, guru, WED, aid, takaran=b(4), nilai_setoran="jayyid", pr_next=["", "An-Naba' 21–40"])
    st = {p.isi: p for p in repo.murajaah_pr.list_for([aid])}
    assert st["An-Nazi'at 1–10"].status == "diganti"
    assert st["'Abasa 1–42"].status == "aktif" and st["An-Naba' 21–40"].status == "aktif"
    d = ks.murid_detail(guru, KELAS, aid, "2026-11")
    wed = d["items"][2]
    assert [p["isi"] for p in wed["pr_tidak_disetor"]] == ["An-Nazi'at 1–10"]
    assert d["items"][1]["pr_setor"] == [{"slot": 1, "isi": "An-Naba' 1–20", "baris": 20, "jumlah": "1 halaman 5 baris"}]
    assert d["ringkasan"]["murajaah"]["pr"] == 90.0 and d["ringkasan"]["murajaah"]["baris"] == 20

    # Menghapus PR yang diberikan hari Rabu → batal; PR lama slot 2 aktif lagi.
    save(ks, guru, WED, aid, takaran=b(4), nilai_setoran="jayyid", pr_next=["", ""])
    st = {p.isi: p for p in repo.murajaah_pr.list_for([aid])}
    assert st["An-Naba' 21–40"].status == "batal" and st["An-Nazi'at 1–10"].status == "aktif"


def test_pr_pindah_saat_absen_dan_tajwid(ks, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    save(ks, guru, MON, aid, takaran=b(4), nilai_setoran="jayyid", pr_next=["Al-Mulk"])
    save(ks, guru, TUE, aid, status="A")
    ks.save_pertemuan(guru, KELAS, WED, "S1", mode="tajwid", marks=[Mark(aid, "H")])
    due = row(ks.get_pertemuan(guru, KELAS, THU, "S1"), aid)["pr_due"]
    assert [p["isi"] for p in due] == ["Al-Mulk"]


def test_lengkapi_pr_di_pertemuan_lalu(ks, repo, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    save(ks, guru, MON, aid, takaran=b(4), nilai_setoran="jayyid", pr_next=["A"])
    save(ks, guru, TUE, aid, takaran=b(4), nilai_setoran="jayyid")  # lupa mengisi setoran PR
    save(ks, guru, WED, aid, takaran=b(4), nilai_setoran="jayyid", pr_next=["B"])  # A diganti di Rabu
    assert {p.isi: p.status for p in repo.murajaah_pr.list_for([aid])} == {"A": "diganti", "B": "aktif"}
    pa = row(ks.get_pertemuan(guru, KELAS, TUE, "S1"), aid)["pr_due"][0]["pr_id"]
    save(ks, guru, TUE, aid, takaran=b(4), nilai_setoran="jayyid", pr_setor={pa: b(10)})
    st = {p.isi: p for p in repo.murajaah_pr.list_for([aid])}
    assert (st["A"].status, st["A"].disetor_pertemuan_id is not None) == ("disetor", True) and st["B"].status == "aktif"
    # PR B dari Rabu sudah terisi otomatis di Kamis; PR A tidak lagi.
    assert [p["isi"] for p in row(ks.get_pertemuan(guru, KELAS, THU, "S1"), aid)["pr_due"]] == ["B"]
    # PR yang sudah disetor di pertemuan sesudahnya tidak bisa dihapus dari pertemuan pemberinya.
    save(ks, guru, THU, aid, takaran=b(4), nilai_setoran="jayyid",
         pr_setor={row(ks.get_pertemuan(guru, KELAS, THU, "S1"), aid)["pr_due"][0]["pr_id"]: b(3)})
    e = err(save, ks, guru, WED, aid, takaran=b(4), nilai_setoran="jayyid", pr_next=[])
    assert e.code == "PR_SUDAH_DISETOR"


# --- perubahan kehadiran & mode -----------------------------------------------------------------


def test_ubah_hadir_ke_sakit_mengosongkan_setoran(ks, repo, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    save(ks, guru, MON, aid, takaran=b(4), nilai_setoran="jayyid", pr_next=["A"])
    pa = row(ks.get_pertemuan(guru, KELAS, TUE, "S1"), aid)["pr_due"][0]["pr_id"]
    save(ks, guru, TUE, aid, takaran=b(2), nilai_setoran="jayyid", nilai_murajaah="jayyid", pr_setor={pa: b(5)},
         pr_next=["B"])
    v = save(ks, guru, TUE, aid, status="S")
    r = row(v, aid)
    assert (r["baris"], r["nilai_setoran"], r["nilai_murajaah"], r["pr_next"]) == (0, None, None, ["", "", ""])
    assert {p.isi: p.status for p in repo.murajaah_pr.list_for([aid])} == {"A": "aktif", "B": "batal"}
    assert row(ks.get_pertemuan(guru, KELAS, WED, "S1"), aid)["pr_due"][0]["isi"] == "A"


def test_mode_tajwid_ditolak_bila_ada_setoran(ks, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    save(ks, guru, MON, aid, takaran=b(4), nilai_setoran="jayyid")
    assert err(ks.save_pertemuan, guru, KELAS, MON, "S1", mode="tajwid").code == "SETORAN_EXISTS"
    save(ks, guru, MON, aid)  # kosongkan isian
    assert ks.save_pertemuan(guru, KELAS, MON, "S1", mode="tajwid").mode == "tajwid"
    v = ks.get_pertemuan(guru, KELAS, MON, "S1")
    assert v.tahfidz is None  # mode tajwid: tidak ada isian setoran
    e = err(save, ks, guru, MON, aid, takaran=b(4), nilai_setoran="jayyid")
    assert e.code == "MODE_TAJWID"


# --- validasi & akses -----------------------------------------------------------------------------


def test_validasi(ks, guru, kelas):
    aid, zid = kelas["Ahmad"].murid_id, kelas["Zaid"].murid_id
    e = err(ks.save_pertemuan, guru, KELAS, MON, "S1", setoran=[SetoranInput(aid, nilai_setoran="jayyid")])
    assert e.code == "MURID_TIDAK_HADIR"
    ks.save_pertemuan(guru, KELAS, MON, "S1", marks=[Mark(zid, "I")])
    e = err(ks.save_pertemuan, guru, KELAS, MON, "S1", setoran=[SetoranInput(zid, takaran=b(1))])
    assert e.code == "MURID_TIDAK_HADIR"  # Zaid izin
    for kw, msg in ((dict(takaran=b(15)), "isi 1 halaman 0 baris"), (dict(takaran=Takaran(juz=1)), "juz"),
                    (dict(jenis="ulang", takaran=Takaran(lembar=10)), "isi 1 juz"),
                    (dict(dari_surat=1, dari_ayat=8), "hanya 7 ayat"), (dict(nilai_setoran="bagus"), "Nilai"),
                    (dict(pr_next=["a", "b", "c", "d"]), "paling banyak 3")):
        e = err(save, ks, guru, MON, aid, **kw)
        assert e.code == "VALIDATION_ERROR" and msg in e.message, (kw, e.message)
    e = err(save, ks, guru, MON, aid, pr_setor={"tidak-ada": b(1)})
    assert e.code == "PR_TIDAK_BERLAKU"
    # Isian belum lengkap boleh disimpan (simpan otomatis per baris): baris tanpa nilai.
    v = save(ks, guru, MON, aid, takaran=b(3))
    assert row(v, aid)["baris"] == 3 and row(v, aid)["eval"] is None


def test_validasi_awal_tidak_menulis(ks, repo, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    err(save, ks, guru, MON, aid, takaran=b(15))
    assert repo.pertemuan.find(KELAS, MON, "S1") is None  # tidak ada pertemuan hantu


def test_akses_h7_admin_audit(ks, repo, admin, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    other = make_user(repo, "Guru B")
    assert err(save, ks, other, MON, aid, takaran=b(4)).code == "FORBIDDEN_KELAS"
    old = TODAY - timedelta(days=8)
    assert err(save, ks, guru, old, aid, takaran=b(4), nilai_setoran="jayyid").code == "PERTEMUAN_LOCKED"
    assert err(save, ks, admin, old, aid, takaran=b(4), nilai_setoran="jayyid").code == "REASON_REQUIRED"
    save(ks, admin, old, aid, takaran=b(4), nilai_setoran="jayyid", reason="Dari buku setoran")
    e = repo.audit.recent(1)[0]
    assert e.action == "pertemuan.create" and e.reason == "Dari buku setoran" and '"nilai_setoran": "jayyid"' in e.after_json
    # Guru mengubah setoran hari yang sudah lewat → diaudit; hari ini → tidak.
    save(ks, guru, MON, aid, takaran=b(4), nilai_setoran="jayyid")
    n = len(repo.audit.recent(100))
    save(ks, guru, MON, aid, takaran=b(5), nilai_setoran="jayyid")
    log = repo.audit.recent(100)
    assert len(log) == n + 1 and log[0].action == "pertemuan.update" and '"baris": 5' in log[0].after_json
    save(ks, guru, TODAY, aid, takaran=b(5), nilai_setoran="jayyid")  # create
    n = len(repo.audit.recent(100))
    save(ks, guru, TODAY, aid, takaran=b(6), nilai_setoran="jayyid")
    assert len(repo.audit.recent(100)) == n
    # Simpan ulang tanpa perubahan tidak menulis apa pun.
    save(ks, guru, MON, aid, takaran=b(5), nilai_setoran="jayyid")
    assert len(repo.audit.recent(100)) == n


def test_murid_detail_akses(ks, repo, admin, guru, kelas):
    aid = kelas["Ahmad"].murid_id
    assert [m.nama for m in ks.murid_of_kelas(guru, KELAS)] == ["Ahmad", "Zaid"]
    other = make_user(repo, "Guru B")
    assert err(ks.murid_detail, other, KELAS, aid, "2026-11").code == "FORBIDDEN_KELAS"
    ks.update_murid(admin, aid, kelas="Ali")
    assert err(ks.murid_detail, guru, KELAS, aid, "2026-11").code == "MURID_NOT_IN_KELAS"
    assert ks.murid_detail(admin, KELAS, aid, "2026-11")["items"] == []
