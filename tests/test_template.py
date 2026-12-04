"""Modul umum (tahap 6): template kolom, isian per pertemuan, versi, dashboard & raport kelas non-tahfidz.
Berjalan di backend memory & postgres (fixture `repo`)."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

import pytest

from core import template as tpl
from core.kelas import KelasService, Mark
from core.models import AppError
from core.raport_pdf import build_raport_pdf
from core.umum import IsianInput
from tests.conftest import TODAY, make_user

KELAS = "Ali"
CODE = "S2"
PERIOD = "2026-11"
D1, D2, D3 = TODAY - timedelta(days=3), TODAY - timedelta(days=2), TODAY


def err(fn, *a, **kw) -> AppError:
    with pytest.raises(AppError) as e:
        fn(*a, **kw)
    return e.value


def F(label, tipe, scope="murid", wajib=False, **kw) -> dict:
    return {"label": label, "tipe": tipe, "scope": scope, "wajib": wajib, **kw}


FIELDS = [
    F("Materi", "teks", "kelas", True),
    F("Suasana kelas", "predikat", "kelas"),
    F("Hafalan doa", "predikat", "murid", True),
    F("Skor kuis", "angka", "murid", min=0, max=100),
    F("Sikap", "pilihan", "murid", opsi=["Baik", "Cukup", "Kurang"]),
    F("Catatan", "teks", "murid"),
]


@pytest.fixture
def ks(repo, clock) -> KelasService:
    return KelasService(repo, clock)


@pytest.fixture
def guru_b(repo):
    return make_user(repo, "Guru B")


@pytest.fixture
def kelas(ks, repo, admin, guru):
    """Kelas Ali: guru A, sesi S2 = modul umum 'Fiqih', 2 murid."""
    ks.set_guru(admin, KELAS, guru.user_id)
    t = ks.templates.create(admin, "Fiqih", FIELDS)
    ks.set_jadwal(admin, KELAS, CODE, "template", template_id=t["template_id"])
    ms = {n: ks.add_murid(admin, n, KELAS) for n in ("Ahmad", "Zaid")}
    return {"tid": t["template_id"], "keys": {f["label"]: f["key"] for f in t["fields"]}, "murid": ms}


def vals(kelas, **by_label) -> dict:
    keys = kelas["keys"]
    return {keys[k.replace("_", " ")]: v for k, v in by_label.items()}


def isi(ks, actor, kelas, d, hadir=("Ahmad", "Zaid"), isian=None, kv=None, **kw):
    marks = [Mark(kelas["murid"][n].murid_id, "H") for n in hadir]
    return ks.save_pertemuan(actor, KELAS, d, CODE, marks=marks, isian=[
        IsianInput(kelas["murid"][n].murid_id, v) for n, v in (isian or {}).items()], kelas_values=kv, **kw)


# --- definisi template ---------------------------------------------------------------------------------


def test_normalize_fields_valid_dan_kunci_stabil():
    out = tpl.normalize_fields([F("A", "teks"), F("B", "pilihan", opsi=[" x ", "y"]),
                                F("C", "angka", min="1,5", max=10)])
    assert [f["key"] for f in out] == ["k1", "k2", "k3"]
    assert out[1]["opsi"] == ["x", "y"] and (out[2]["min"], out[2]["max"]) == (1.5, 10)
    # pembaruan: kolom lama membawa key, kolom baru mendapat key sesudah yang terbesar
    known = {"k1": ("teks", "murid"), "k2": ("pilihan", "murid"), "k3": ("angka", "murid")}
    again = tpl.normalize_fields([{**out[2]}, F("Baru", "teks"), {**out[0]}], known)
    assert [f["key"] for f in again] == ["k3", "k4", "k1"]


@pytest.mark.parametrize("raw,fragment", [
    ([], "minimal satu kolom"),
    ([F("", "teks")], "nama kolom wajib"),
    ([F("A", "foto")], "tipe harus"),
    ([F("A", "teks", "semua")], "murid atau kelas"),
    ([F("A", "teks"), F("a", "angka")], "dipakai dua kali"),
    ([F("A", "pilihan", opsi=["x"])], "2–20 pilihan"),
    ([F("A", "pilihan", opsi=["x", "X"])], "pilihan yang sama"),
    ([F("A", "angka", min=5, max=1)], "minimum lebih besar"),
    ([F("A", "angka", min="abc")], "harus berupa angka"),
    ([{**F("A", "teks"), "key": "k9"}], "kunci kolom tidak dikenal"),
    ([F("A", "teks", wajib="ya")], "ya/tidak"),
])
def test_normalize_fields_ditolak(raw, fragment):
    e = err(tpl.normalize_fields, raw)
    assert e.code == "VALIDATION_ERROR" and fragment in e.message


def test_template_dibuat_diubah_versi_baru_dinonaktifkan(ks, repo, admin):
    t = ks.templates.create(admin, " Fiqih ", [F("Materi", "teks", "kelas"), F("Nilai", "predikat")])
    assert (t["nama"], t["version"], t["active"], t["versions"]) == ("Fiqih", 1, True, [1])
    assert [f["key"] for f in t["fields"]] == ["k1", "k2"]
    tid = t["template_id"]

    same = ks.templates.update(admin, tid, "Fiqih", t["fields"])  # tanpa perubahan → tidak ada versi baru
    assert same["version"] == 1
    v2 = ks.templates.update(admin, tid, "Fiqih Dasar", [*t["fields"], F("Catatan", "teks")])
    assert (v2["version"], v2["versions"], v2["nama"]) == (2, [1, 2], "Fiqih Dasar")
    assert [f["key"] for f in v2["fields"]] == ["k1", "k2", "k3"]
    assert [f["label"] for f in ks.templates.detail(tid, 1)["fields"]] == ["Materi", "Nilai"]  # v1 utuh
    # kolom boleh dibuang di versi baru; kuncinya tidak dipakai ulang untuk kolom lain
    v3 = ks.templates.update(admin, tid, "Fiqih Dasar", [v2["fields"][0], F("Lain", "teks")])
    assert [f["key"] for f in v3["fields"]] == ["k1", "k4"] and v3["version"] == 3
    # tipe/cakupan kolom yang sudah ada tidak bisa diubah
    bad = {**v3["fields"][0], "tipe": "angka"}
    assert "tidak bisa diubah" in err(ks.templates.update, admin, tid, "X", [bad]).message
    assert err(ks.templates.update, admin, "tidak-ada", "X", [F("A", "teks")]).code == "TEMPLATE_NOT_FOUND"

    off = ks.templates.set_active(admin, tid, False)
    assert off["active"] is False
    assert all(not v.active for v in repo.templates.list() if v.template_id == tid)  # semua versi
    assert ks.templates.list(include_inactive=False) == []
    assert [x["template_id"] for x in ks.templates.list()] == [tid]
    assert ks.templates.set_active(admin, tid, True)["active"] is True
    acts = [e.action for e in repo.audit.recent(50)]
    assert acts.count("template.create") == 1 and acts.count("template.update") == 2
    assert acts.count("template.active") == 2


def test_nama_template_unik(ks, admin):
    ks.templates.create(admin, "Fiqih", [F("A", "teks")])
    assert err(ks.templates.create, admin, "fiqih", [F("A", "teks")]).code == "TEMPLATE_NAME_TAKEN"
    b = ks.templates.create(admin, "Akhlak", [F("A", "teks")])
    assert err(ks.templates.update, admin, b["template_id"], "FIQIH", b["fields"]).code == "TEMPLATE_NAME_TAKEN"
    assert err(ks.templates.create, admin, "  ", [F("A", "teks")]).code == "VALIDATION_ERROR"


def test_pasang_template_ke_jadwal(ks, repo, admin, kelas):
    j = ks.list_jadwal(KELAS)[0]
    assert (j.modul, j.template_id) == ("template", kelas["tid"])
    assert ks.set_jadwal(admin, KELAS, CODE, "template", template_id=kelas["tid"]) == j  # idempoten
    assert err(ks.set_jadwal, admin, KELAS, "S1", "template", template_id="tidak-ada").code == "TEMPLATE_NOT_FOUND"
    assert err(ks.set_jadwal, admin, KELAS, "S1", "tahfidz", template_id=kelas["tid"]).code == "VALIDATION_ERROR"
    ks.templates.set_active(admin, kelas["tid"], False)
    assert err(ks.set_jadwal, admin, KELAS, "S1", "template", template_id=kelas["tid"]).code == "TEMPLATE_INACTIVE"
    # jadwal yang sudah memasangnya boleh disimpan ulang (mis. hanya mengubah active)
    assert ks.set_jadwal(admin, KELAS, CODE, "template", active=False, template_id=kelas["tid"]).active is False
    ks.set_jadwal(admin, KELAS, CODE, "template", template_id=None)  # kembali "absensi saja"
    assert ks.list_jadwal(KELAS)[0].template_id is None
    assert ks.templates.detail(kelas["tid"])["dipakai"] == []


# --- isian: validasi tipe & wajib -----------------------------------------------------------------------


def test_form_otomatis_dari_template(ks, guru, kelas):
    v = ks.get_pertemuan(guru, KELAS, D3, CODE)
    assert v.modul == "template" and v.mode == "umum" and not v.exists
    t = v.umum["template"]
    assert (t["nama"], t["version"], t["bound"]) == ("Fiqih", 1, False)
    assert [(f["label"], f["scope"]) for f in t["fields"]][:2] == [("Materi", "kelas"), ("Suasana kelas", "kelas")]
    assert v.umum["kelas_values"] == {} and v.umum["isian"] == {}


def test_simpan_isian_valid_dan_dibaca_ulang(ks, repo, guru, kelas):
    kv = vals(kelas, Materi="  Wudhu  ", Suasana_kelas="Jayyid")
    v = isi(ks, guru, kelas, D3, isian={"Ahmad": vals(kelas, Hafalan_doa="MUMTAZ", Skor_kuis="85,5", Sikap="Baik",
                                                      Catatan=" rajin ")}, kv=kv)
    a = kelas["murid"]["Ahmad"].murid_id
    assert v.exists and v.umum["template"]["bound"] and v.umum["kelas_values"] == vals(
        kelas, Materi="Wudhu", Suasana_kelas="jayyid")
    assert v.umum["isian"][a] == vals(kelas, Hafalan_doa="mumtaz", Skor_kuis=85.5, Sikap="Baik", Catatan="rajin")
    p = repo.pertemuan.find(KELAS, D3, CODE)
    assert (p.template_id, p.template_version) == (kelas["tid"], 1) and json.loads(p.kelas_values_json)
    again = ks.get_pertemuan(guru, KELAS, D3, CODE)
    assert again.umum["isian"] == v.umum["isian"]


@pytest.mark.parametrize("values,fragment", [
    ({}, None),  # kosong = kosongkan (diterima, lihat test lain)
    ({"Skor_kuis": 50}, "Kolom wajib belum diisi: Hafalan doa"),
    ({"Hafalan_doa": "baik"}, "Mumtaz, Jayyid, Maqbul, atau Rasib"),
    ({"Hafalan_doa": "jayyid", "Skor_kuis": "abc"}, "harus berupa angka"),
    ({"Hafalan_doa": "jayyid", "Skor_kuis": 101}, "maksimal 100"),
    ({"Hafalan_doa": "jayyid", "Skor_kuis": -1}, "minimal 0"),
    ({"Hafalan_doa": "jayyid", "Sikap": "Luar biasa"}, "pilih salah satu"),
    ({"Hafalan_doa": "jayyid", "Catatan": 5}, "harus berupa teks"),
    ({"Hafalan_doa": "jayyid", "Catatan": "x" * 1001}, "maksimal 1000"),
])
def test_validasi_isian_murid(ks, repo, guru, kelas, values, fragment):
    kv = vals(kelas, Materi="M")
    if fragment is None:
        isi(ks, guru, kelas, D3, isian={"Ahmad": {}}, kv=kv)
        return
    e = err(isi, ks, guru, kelas, D3, isian={"Ahmad": vals(kelas, **values)}, kv=kv)
    assert e.code == "VALIDATION_ERROR" and fragment in e.message
    assert repo.pertemuan.find(KELAS, D3, CODE) is None  # tidak ada yang tersimpan sebagian


def test_validasi_isian_kelas_dan_kunci_asing(ks, guru, kelas):
    hf = vals(kelas, Hafalan_doa="jayyid")
    assert "Materi" in err(isi, ks, guru, kelas, D3, kv=vals(kelas, Suasana_kelas="jayyid")).message  # wajib
    e = err(isi, ks, guru, kelas, D3, kv={**vals(kelas, Materi="M"), "k99": "x"})
    assert "tidak ada di template" in e.message
    # kolom per kelas tidak boleh ikut di isian murid, dan sebaliknya
    assert "tidak ada di template" in err(isi, ks, guru, kelas, D3, isian={"Ahmad": {**hf, **vals(kelas, Materi="M")}},
                                           kv=vals(kelas, Materi="M")).message
    assert "tidak ada di template" in err(isi, ks, guru, kelas, D3, kv={**vals(kelas, Materi="M"), **hf}).message


def test_isian_hanya_murid_hadir_dan_murid_kelas_itu(ks, repo, admin, guru, kelas):
    kv = vals(kelas, Materi="M")
    hf = vals(kelas, Hafalan_doa="jayyid")
    e = err(isi, ks, guru, kelas, D3, hadir=("Ahmad",), isian={"Zaid": hf}, kv=kv)
    assert e.code == "MURID_TIDAK_HADIR"
    lain = ks.add_murid(admin, "Lain", "Umar")
    e = err(ks.save_pertemuan, guru, KELAS, D3, CODE, marks=[], isian=[IsianInput(lain.murid_id, hf)])
    assert e.code == "MURID_NOT_IN_KELAS"
    e = err(ks.save_pertemuan, guru, KELAS, D3, CODE, isian=[IsianInput("x", hf), IsianInput("x", hf)])
    assert e.code == "VALIDATION_ERROR"


def test_kosongkan_dan_murid_tidak_lagi_hadir_isiannya_hilang(ks, repo, guru, kelas):
    a, z = (kelas["murid"][n].murid_id for n in ("Ahmad", "Zaid"))
    hf = vals(kelas, Hafalan_doa="jayyid")
    isi(ks, guru, kelas, D3, isian={"Ahmad": hf, "Zaid": hf}, kv=vals(kelas, Materi="M"))
    v = ks.save_pertemuan(guru, KELAS, D3, CODE, isian=[IsianInput(a, {})])  # kosongkan
    assert a not in v.umum["isian"] and z in v.umum["isian"]
    v = ks.save_pertemuan(guru, KELAS, D3, CODE, marks=[Mark(z, "S")])  # Zaid sakit → isian dikosongkan
    assert v.umum["isian"] == {}
    v = ks.save_pertemuan(guru, KELAS, D3, CODE, isian=[IsianInput(a, hf)])  # isi lagi
    assert a in v.umum["isian"]


def test_isian_untuk_modul_lain_ditolak(ks, repo, admin, guru, kelas):
    ks.set_jadwal(admin, KELAS, "S1", "tahfidz")
    e = err(ks.save_pertemuan, guru, KELAS, D3, "S1", isian=[IsianInput(kelas["murid"]["Ahmad"].murid_id, {})])
    assert e.code == "VALIDATION_ERROR" and "modul umum" in e.message
    # setoran sungguhan di modul umum
    from core.setoran import SetoranInput

    e = err(ks.save_pertemuan, guru, KELAS, D3, CODE, marks=[Mark(kelas["murid"]["Ahmad"].murid_id, "H")],
            setoran=[SetoranInput(kelas["murid"]["Ahmad"].murid_id)])
    assert "Tahfidz" in e.message


def test_tanpa_template_hanya_absensi(ks, repo, admin, guru, kelas):
    ks.set_jadwal(admin, KELAS, CODE, "template", template_id=None)
    v = ks.get_pertemuan(guru, KELAS, D3, CODE)
    assert v.umum["template"] is None and "belum memasang" in v.umum["alasan"]
    a = kelas["murid"]["Ahmad"].murid_id
    ks.save_pertemuan(guru, KELAS, D3, CODE, marks=[Mark(a, "H")])  # absensi tetap jalan
    e = err(ks.save_pertemuan, guru, KELAS, D3, CODE, isian=[IsianInput(a, {"k1": "x"})])
    assert e.code == "TEMPLATE_NOT_SET"
    assert repo.pertemuan.find(KELAS, D3, CODE).template_version is None


# --- versi template -----------------------------------------------------------------------------------------


def test_isian_lama_tetap_memakai_versi_saat_diisi(ks, repo, admin, guru, kelas):
    a = kelas["murid"]["Ahmad"].murid_id
    isi(ks, guru, kelas, D1, hadir=("Ahmad",), isian={"Ahmad": vals(kelas, Hafalan_doa="jayyid")},
        kv=vals(kelas, Materi="Wudhu"))
    # Pertemuan lain: hanya absensi, belum ada isian → belum terikat versi.
    isi(ks, guru, kelas, D2, hadir=("Ahmad",))
    assert repo.pertemuan.find(KELAS, D2, CODE).template_version is None

    fields = ks.templates.detail(kelas["tid"])["fields"]
    new = [{**f, "label": "Doa harian"} if f["label"] == "Hafalan doa" else f for f in fields]
    new.append(F("Kehadiran buku", "predikat"))
    v2 = ks.templates.update(admin, kelas["tid"], "Fiqih", new)
    assert v2["version"] == 2

    old = ks.get_pertemuan(guru, KELAS, D1, CODE).umum
    assert old["template"]["version"] == 1 and old["template"]["bound"]
    assert "Hafalan doa" in [f["label"] for f in old["template"]["fields"]] and old["isian"][a]
    fresh = ks.get_pertemuan(guru, KELAS, D2, CODE).umum
    assert fresh["template"]["version"] == 2 and not fresh["template"]["bound"]  # belum ada isian → ikut terbaru
    # Mengisi pertemuan D2 mengikatnya ke versi 2; D1 diedit tetap sesuai versi 1 (kolom baru ditolak).
    keys2 = {f["label"]: f["key"] for f in v2["fields"]}
    ks.save_pertemuan(guru, KELAS, D2, CODE, isian=[IsianInput(a, {keys2["Doa harian"]: "mumtaz"})],
                      kelas_values={keys2["Materi"]: "Shalat"})
    assert repo.pertemuan.find(KELAS, D2, CODE).template_version == 2
    e = err(ks.save_pertemuan, guru, KELAS, D1, CODE,
            isian=[IsianInput(a, {keys2["Doa harian"]: "mumtaz", keys2["Kehadiran buku"]: "jayyid"})])
    assert "tidak ada di template" in e.message
    assert repo.pertemuan.find(KELAS, D1, CODE).template_version == 1


def test_template_dinonaktifkan_pertemuan_baru_tanpa_form_lama_tetap_bisa_diedit(ks, repo, admin, guru, kelas):
    a = kelas["murid"]["Ahmad"].murid_id
    isi(ks, guru, kelas, D1, hadir=("Ahmad",), isian={"Ahmad": vals(kelas, Hafalan_doa="jayyid")},
        kv=vals(kelas, Materi="M"))
    ks.templates.set_active(admin, kelas["tid"], False)
    v = ks.get_pertemuan(guru, KELAS, D2, CODE)
    assert v.umum["template"] is None and "dinonaktifkan" in v.umum["alasan"]
    assert err(ks.save_pertemuan, guru, KELAS, D2, CODE, marks=[Mark(a, "H")],
               isian=[IsianInput(a, vals(kelas, Hafalan_doa="jayyid"))]).code == "TEMPLATE_NOT_SET"
    ks.save_pertemuan(guru, KELAS, D1, CODE, isian=[IsianInput(a, vals(kelas, Hafalan_doa="mumtaz"))])  # terikat v1
    assert ks.get_pertemuan(guru, KELAS, D1, CODE).umum["isian"][a] == vals(kelas, Hafalan_doa="mumtaz")


# --- akses, batas H-7, admin, kunci raport ------------------------------------------------------------------


def test_akses_batas_h7_dan_koreksi_admin(ks, repo, admin, guru, guru_b, kelas):
    hf = vals(kelas, Hafalan_doa="jayyid")
    kv = vals(kelas, Materi="M")
    assert err(isi, ks, guru_b, kelas, D3, isian={"Ahmad": hf}, kv=kv).code == "FORBIDDEN_KELAS"
    assert err(ks.get_pertemuan, guru_b, KELAS, D3, CODE).code == "FORBIDDEN_KELAS"
    lama = TODAY - timedelta(days=8)
    assert err(isi, ks, guru, kelas, lama, isian={"Ahmad": hf}, kv=kv).code == "PERTEMUAN_LOCKED"
    assert err(isi, ks, admin, kelas, lama, isian={"Ahmad": hf}, kv=kv).code == "REASON_REQUIRED"
    v = isi(ks, admin, kelas, lama, isian={"Ahmad": hf}, kv=kv, reason="Dari buku catatan")
    assert kelas["murid"]["Ahmad"].murid_id in v.umum["isian"]
    e = repo.audit.recent(1)[0]
    assert e.action == "pertemuan.create" and e.reason == "Dari buku catatan" and "isian" in e.after_json
    # koreksi admin berikutnya dicatat dengan sebelum/sesudah
    isi(ks, admin, kelas, lama, isian={"Ahmad": vals(kelas, Hafalan_doa="rasib")}, kv=kv, reason="Salah catat")
    e = repo.audit.recent(1)[0]
    assert e.action == "pertemuan.update" and "jayyid" in e.before_json and "rasib" in e.after_json


def test_raport_final_mengunci_isian(ks, repo, admin, guru, kelas):
    a = kelas["murid"]["Ahmad"].murid_id
    hf = vals(kelas, Hafalan_doa="jayyid")
    isi(ks, guru, kelas, D3, isian={"Ahmad": hf}, kv=vals(kelas, Materi="M"))
    ks.raport.finalize(guru, KELAS, PERIOD, [a])
    e = err(ks.save_pertemuan, guru, KELAS, D3, CODE, isian=[IsianInput(a, vals(kelas, Hafalan_doa="mumtaz"))])
    assert e.code == "RAPORT_FINAL"
    # kolom per kelas berlaku sekelas → ikut terkunci
    e = err(ks.save_pertemuan, guru, KELAS, D3, CODE, kelas_values=vals(kelas, Materi="Lain"))
    assert e.code == "RAPORT_FINAL"
    # murid lain yang belum final tidak terkunci untuk isiannya sendiri? kolom kelas terkunci, isian murid tidak
    z = kelas["murid"]["Zaid"].murid_id
    ks.save_pertemuan(guru, KELAS, D3, CODE, marks=[Mark(z, "H")], isian=[IsianInput(z, hf)])
    ks.raport.reopen(guru, KELAS, PERIOD, "koreksi", [a])
    ks.save_pertemuan(guru, KELAS, D3, CODE, isian=[IsianInput(a, vals(kelas, Hafalan_doa="mumtaz"))])


# --- dashboard ----------------------------------------------------------------------------------------------


def isi_tiga_hari(ks, guru, kelas):
    """Ahmad: Mumtaz (90), Maqbul (70) → 80 Jayyid; Zaid: Rasib (50) sekali, hadir sekali, sakit sekali."""
    h = lambda n: vals(kelas, Hafalan_doa=n)  # noqa: E731
    isi(ks, guru, kelas, D1, isian={"Ahmad": {**h("mumtaz"), **vals(kelas, Sikap="Baik")}, "Zaid": h("rasib")},
        kv=vals(kelas, Materi="Wudhu", Suasana_kelas="mumtaz"))
    isi(ks, guru, kelas, D2, isian={"Ahmad": h("maqbul")}, hadir=("Ahmad",),
        kv=vals(kelas, Materi="Shalat", Suasana_kelas="maqbul"))
    ks.save_pertemuan(guru, KELAS, D2, CODE, marks=[Mark(kelas["murid"]["Zaid"].murid_id, "S")])


def test_dashboard_rata_rata_predikat_dan_tanpa_peringkat(ks, repo, admin, guru, kelas):
    isi_tiga_hari(ks, guru, kelas)
    d = ks.dashboard.kelas_dashboard(guru, KELAS, PERIOD)
    assert d["tahfidz"] is False and "papan" not in d and "overall_top" not in d
    u = d["umum"]
    assert (u["pertemuan"], u["murid"]) == (2, 2)
    rows = {r["nama"]: r for r in u["baris"]}
    h = rows["Ahmad"]["nilai"][kelas["keys"]["Hafalan doa"]]
    assert (h["nilai"], h["predikat"], h["n"]) == (80.0, "jayyid", 2)  # (90 + 70) / 2
    assert rows["Zaid"]["nilai"][kelas["keys"]["Hafalan doa"]]["predikat"] == "rasib"
    assert rows["Ahmad"]["hadir"]["H"] == 2 and rows["Zaid"]["hadir"] == {
        "H": 1, "S": 1, "I": 0, "A": 0, "pertemuan": 2, "penyebut": 1, "pct": 100.0}
    kol = u["kolom"][0]
    assert kol["label"] == "Hafalan doa" and kol["rata"]["nilai"] == 65.0 and kol["rata"]["predikat"] == "rasib"
    assert kol["murid_ternilai"] == 2  # rata kelas = rata-rata dari rata-rata murid: (80 + 50) / 2
    kk = u["kolom_kelas"][0]
    assert (kk["label"], kk["nilai"], kk["predikat"]) == ("Suasana kelas", 80.0, "jayyid")  # (90 + 70) / 2
    assert [r["items"][0]["tampil"] for r in u["ringkasan_kelas"]] == ["Wudhu", "Shalat"]
    assert u["hadir_pct"] == 100.0
    assert "papan" not in ks.dashboard.kelas_dashboard(admin, KELAS, PERIOD)


def test_kelas_umum_tidak_ikut_peringkat_lintas_kelas(ks, repo, admin, guru, kelas):
    isi_tiga_hari(ks, guru, kelas)
    ks.set_jadwal(admin, "Umar", "S1", "tahfidz")
    ks.add_murid(admin, "Ibrahim", "Umar")
    ov = ks.overview(PERIOD)
    cards = {k["name"]: k for k in ov["kelas"]}
    assert cards[KELAS]["tahfidz"] is None and cards[KELAS]["umum"]["pertemuan"] == 2
    assert cards["Umar"]["tahfidz"] is not None and cards["Umar"]["umum"] is None
    assert ov["lintas"]["kelas_tahfidz"] == ["Umar"]
    ids = {r["murid_id"] for k in ov["lintas"]["peringkat"].values() for r in k}
    assert not ids & {m.murid_id for m in kelas["murid"].values()}


def test_dashboard_tahfidz_tidak_berubah_tanpa_modul_umum(ks, repo, admin, guru):
    ks.set_guru(admin, "Umar", guru.user_id)
    ks.set_jadwal(admin, "Umar", "S1", "tahfidz")
    ks.add_murid(admin, "Ibrahim", "Umar")
    d = ks.dashboard.kelas_dashboard(guru, "Umar", PERIOD)
    assert d["tahfidz"] is True and "umum" not in d


def test_kelas_campuran_tahfidz_dan_umum(ks, repo, admin, guru, kelas):
    ks.set_jadwal(admin, KELAS, "S1", "tahfidz")  # kelas Ali: S1 tahfidz + S2 modul umum
    d = ks.dashboard.kelas_dashboard(guru, KELAS, PERIOD)
    assert d["tahfidz"] is True and "umum" not in d  # belum ada pertemuan modul umum bulan ini
    isi_tiga_hari(ks, guru, kelas)
    d = ks.dashboard.kelas_dashboard(guru, KELAS, PERIOD)
    assert d["tahfidz"] is True and d["umum"]["pertemuan"] == 2 and "papan" in d
    e = ks.raport.entry(guru, KELAS, PERIOD, kelas["murid"]["Ahmad"].murid_id)["data"]
    assert "ziyadah" in e and e["umum"]["nilai"][0]["nilai"] == 80.0 and e["umum"]["kelas_nilai"]
    build_raport_pdf({"status": "draft", "data": e, "murid_id": "x", "finalized_at": None}, ks.clock())


# --- raport -------------------------------------------------------------------------------------------------


def test_raport_umum_draft_final_dan_level_tak_berubah(ks, repo, admin, guru, kelas):
    isi_tiga_hari(ks, guru, kelas)
    a, z = (kelas["murid"][n].murid_id for n in ("Ahmad", "Zaid"))
    r = ks.raport.kelas_raport(guru, KELAS, PERIOD)
    assert r["counts"] == {"total": 2, "final": 0, "draft": 2, "akan_naik": 0}
    e = {m["nama"]: m for m in r["murid"]}["Ahmad"]
    d = e["data"]
    assert d["jenis"] == "umum" and d["v"] == 2 and d["kelas"] == KELAS and d["guru"] == "Guru A"
    assert (d["level"]["awal"], d["level"]["akhir"], d["level"]["naik"]) == (1, 1, False)
    n = d["nilai"][0]
    assert (n["label"], n["nilai"], n["predikat"], n["n"]) == ("Hafalan doa", 80.0, "jayyid", 2)
    assert d["kehadiran"]["H"] == 2 and d["kehadiran"]["pct"] == 100.0
    assert [(x["date"], [i["tampil"] for i in x["items"]]) for x in d["ringkasan"]][0] == (
        D1.isoformat(), ["Mumtaz", "Baik"])
    assert [x["items"][0]["tampil"] for x in d["kelas_ringkasan"]] == ["Wudhu", "Shalat"]
    assert "peringkat" not in d and "ujian" not in d and "ziyadah" not in d

    ks.raport.set_catatan(guru, KELAS, PERIOD, a, "Aktif bertanya")
    res = ks.raport.finalize(guru, KELAS, PERIOD)
    assert res["counts"] == {"final": 2, "naik": 0}
    assert {m.nama: m.level for m in repo.murid.list(KELAS)} == {"Ahmad": 1, "Zaid": 1}
    row = repo.raport.get(PERIOD, a)
    snap = json.loads(row.snapshot_json)
    assert row.status == "final" and not row.naik and snap["catatan_guru"] == "Aktif bertanya"
    assert snap["nilai"][0]["nilai"] == 80.0
    # raport final = snapshot beku, walau murid dinonaktifkan sesudahnya
    ks.update_murid(admin, z, active=False)
    again = ks.raport.kelas_raport(guru, KELAS, PERIOD)
    assert {m["nama"]: m["status"] for m in again["murid"]} == {"Ahmad": "final", "Zaid": "final"}
    name, pdf = ks.raport.pdf(guru, KELAS, PERIOD, a)
    assert name.startswith("raport-2026-11-Ahmad") and pdf[:4] == b"%PDF" and len(pdf) > 3000
    zname, zbytes = ks.raport.zip(guru, KELAS, PERIOD)
    assert zname == "raport-2026-11-Ali.zip" and zbytes[:2] == b"PK"
    assert [x.action for x in repo.audit.recent(5)].count("raport.finalize") == 2
    ks.raport.reopen(admin, KELAS, PERIOD, "ralat", None)
    assert repo.raport.get(PERIOD, a).status == "draft"
    assert {m.level for m in repo.murid.list(KELAS, include_inactive=True)} == {1}


def test_raport_umum_hanya_untuk_kelas_bertemplate(ks, repo, admin, guru, kelas):
    ks.set_jadwal(admin, "Umar", "S1", "template")  # "absensi saja" → tetap tanpa raport
    assert err(ks.raport.kelas_raport, admin, "Umar", PERIOD).code == "NOT_TAHFIDZ"
    assert err(ks.dashboard.kelas_dashboard, admin, "Umar", PERIOD).code == "NOT_TAHFIDZ"
    st = ks.raport.admin_status(PERIOD)
    assert [k["kelas"] for k in st["kelas"]] == [KELAS]


def test_pdf_raport_umum_bulan_kosong_dan_isi(ks, repo, admin, guru, kelas):
    e = ks.raport.entry(guru, KELAS, PERIOD, kelas["murid"]["Ahmad"].murid_id)  # belum ada pertemuan
    assert e["data"]["nilai"] == [] and e["data"]["ringkasan"] == []
    assert build_raport_pdf(e, ks.clock())[:4] == b"%PDF"
    isi_tiga_hari(ks, guru, kelas)
    e = ks.raport.entry(guru, KELAS, PERIOD, kelas["murid"]["Ahmad"].murid_id)
    assert build_raport_pdf(e, ks.clock())[:4] == b"%PDF"


def test_rata_rata_memakai_bobot_grades():
    from core.grades import mean_predikat

    assert mean_predikat(["mumtaz", "maqbul"]) == Decimal("80.00")
    assert mean_predikat(["jayyid", "rasib", "rasib"]) == Decimal("60.00")
