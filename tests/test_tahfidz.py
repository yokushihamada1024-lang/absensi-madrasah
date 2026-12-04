"""Test tabel aturan Tahfidz (fungsi murni): takaran §3.1.1, nilai efektif §3.3, rata-rata §3.7, predikat §2, PR §3.4."""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from core import grades, quran, tahfidz
from core.models import AppError, MurajaahPR
from core.tahfidz import (
    CUKUP,
    DIKONVERSI,
    MAQBUL_FINAL,
    MENUNGGU,
    MURAJAAH,
    RASIB,
    ZIYADAH,
    SetoranRow,
    Takaran,
    evaluate_setoran,
)

# --- predikat ----------------------------------------------------------------------------------


@pytest.mark.parametrize("score,expected", [
    (100, "mumtaz"), (90, "mumtaz"), ("89.99", "jayyid"), (80, "jayyid"), ("79.99", "maqbul"), (70, "maqbul"),
    ("69.99", "rasib"), (0, "rasib"),
])
def test_predikat_of(score, expected):
    assert grades.predikat_of(score) == expected


def test_bobot_and_mean():
    assert [grades.bobot(p) for p in grades.PREDIKAT] == [90, 80, 70, 50]
    assert grades.mean_predikat(["mumtaz", "jayyid"]) == Decimal("85.00")
    assert grades.mean_predikat([]) is None
    assert grades.mean([80, 90, 90]) == Decimal("86.67")  # 86.666… dibulatkan 2 desimal
    assert grades.mean(["0.005"]) == Decimal("0.01")  # setengah ke atas, bukan pembulatan bankir
    assert grades.predikat_of(grades.mean_predikat(["jayyid", "jayyid", "maqbul"])) == "maqbul"  # 76.67


# --- takaran ----------------------------------------------------------------------------------


def test_contoh_49_baris():
    # §3.1.1: 1 lembar 1 halaman 4 baris = 30 + 15 + 4 = 49 baris
    assert tahfidz.to_baris(Takaran(lembar=1, halaman=1, baris=4), ZIYADAH) == 49
    assert tahfidz.split_baris(49, ZIYADAH) == Takaran(0, 1, 1, 4)
    assert tahfidz.format_takaran(49, ZIYADAH) == "1 lembar 1 halaman 4 baris"


@pytest.mark.parametrize("t,kind,total", [
    (Takaran(juz=1), MURAJAAH, 300),
    (Takaran(juz=2, lembar=9, halaman=1, baris=14), MURAJAAH, 600 + 270 + 15 + 14),
    (Takaran(lembar=25), ZIYADAH, 750),  # ziyadah: lembar tanpa batas
    (Takaran(), ZIYADAH, 0),
])
def test_to_baris_and_back(t, kind, total):
    assert tahfidz.to_baris(t, kind) == total
    assert tahfidz.split_baris(total, kind) == t


@pytest.mark.parametrize("t,kind,msg", [
    (Takaran(baris=15), ZIYADAH, "isi 1 halaman 0 baris"),
    (Takaran(baris=15), MURAJAAH, "isi 1 halaman 0 baris"),
    (Takaran(halaman=2), ZIYADAH, "isi 1 lembar 0 halaman"),
    (Takaran(halaman=2), MURAJAAH, "Halaman maksimal 1"),
    (Takaran(juz=1), ZIYADAH, "tidak memakai juz"),
    (Takaran(lembar=10), MURAJAAH, "isi 1 juz 0 lembar"),
    (Takaran(baris=-1), ZIYADAH, "negatif"),
    (Takaran(juz=31), MURAJAAH, "Juz maksimal"),
])
def test_takaran_out_of_bounds(t, kind, msg):
    with pytest.raises(AppError) as e:
        tahfidz.to_baris(t, kind)
    assert e.value.code == "VALIDATION_ERROR" and msg in e.value.message


def test_split_ulang_uses_juz():
    assert tahfidz.split_baris(349, MURAJAAH) == Takaran(1, 1, 1, 4)
    assert tahfidz.split_baris(349, ZIYADAH) == Takaran(0, 11, 1, 4)
    assert tahfidz.format_takaran(0, MURAJAAH) == "0 baris"


# --- quran ------------------------------------------------------------------------------------


def test_quran_data():
    assert len(quran.SURAH) == 114 and sum(a for _, a in quran.SURAH) == quran.TOTAL_AYAT == 6236
    assert quran.SURAH[0] == ("Al-Fatihah", 7) and quran.SURAH[1][1] == 286 and quran.SURAH[77] == ("An-Naba'", 40)
    assert quran.jumlah_ayat(114) == 6


def test_quran_js_copy_matches():
    src = (Path(__file__).resolve().parents[1] / "web" / "shared" / "quran.js").read_text(encoding="utf-8")
    pairs = re.findall(r'\["((?:[^"\\]|\\.)*)", (\d+)\]', src)
    assert [(n, int(a)) for n, a in pairs] == list(quran.SURAH)


def test_validate_range():
    quran.validate_range(78, 1, 78, 40)
    quran.validate_range(114, 6, 78, 1)  # mundur lintas surat (Juz 30) boleh
    quran.validate_range(2, 286, 3, 1)  # lintas surat maju
    quran.validate_range(None, None, None, None)
    for args, msg in (((115, 1, 1, 1), "1–114"), ((1, 8, 1, 1), "hanya 7 ayat"), ((1, 1, 2, 287), "286 ayat"),
                      ((None, 3, None, None), "Pilih surat"), ((1, 0, 1, 1), "hanya 7 ayat")):
        with pytest.raises(AppError) as e:
            quran.validate_range(*args)
        assert msg in e.value.message
    assert quran.format_range(78, 1, 78, 20) == "An-Naba' 1–20"
    assert quran.format_range(114, 1, 113, 5) == "An-Nas 1 → Al-Falaq 5"
    assert quran.format_range(None, None, None, None) == ""


# --- nilai efektif ziyadah (§3.3) -------------------------------------------------------------

MON = date(2026, 11, 9)


def day(i: int) -> date:
    return MON + timedelta(days=i)


def z(i: int, baris: int, nilai: str, level: int = 4, **kw) -> SetoranRow:
    """Pertemuan setoran ke-i; murid hadir & menyetor ziyadah."""
    return SetoranRow(f"p{i}", day(i), "setoran", "H", "ziyadah", baris, nilai, level, **kw)


def other(i: int, *, mode: str = "setoran", status: str | None = "H", jenis: str | None = None,
          nilai: str | None = None, baris: int = 0) -> SetoranRow:
    return SetoranRow(f"p{i}", day(i), mode, status, jenis, baris, nilai, 4)


def evals(rows):
    ev = evaluate_setoran(rows)
    return ev, {x.pertemuan_id: x for x in ev.ziyadah}


# Tabel §3.3 (level 4, minimal 4): Senin 2 baris Jayyid → Maqbul otomatis, kurang 2, target Selasa 6.
@pytest.mark.parametrize("sel_baris,sel_nilai,senin,senin_status,selasa,selasa_status", [
    (6, "mumtaz", "mumtaz", DIKONVERSI, "mumtaz", CUKUP),
    (6, "jayyid", "jayyid", DIKONVERSI, "jayyid", CUKUP),
    (6, "maqbul", "maqbul", MAQBUL_FINAL, "maqbul", CUKUP),
    (4, "jayyid", "maqbul", MAQBUL_FINAL, "jayyid", CUKUP),
    (3, "jayyid", "maqbul", MAQBUL_FINAL, "maqbul", MENUNGGU),
])
def test_tabel_senin_selasa(sel_baris, sel_nilai, senin, senin_status, selasa, selasa_status):
    ev, r = evals([z(0, 2, "jayyid"), z(1, sel_baris, sel_nilai)])
    mon, tue = r["p0"], r["p1"]
    assert (mon.nilai_guru, mon.kurang, mon.auto) == ("jayyid", 2, True)
    assert (mon.nilai_efektif, mon.status) == (senin, senin_status)
    assert (tue.kurang_kemarin, tue.target, tue.minimal) == (2, 6, 4)
    assert (tue.nilai_efektif, tue.status) == (selasa, selasa_status)
    assert mon.ref_date == day(1)
    assert tue.below_target == (sel_baris < 6)


def test_selasa_kurang_lagi_tidak_menumpuk():
    # Selasa 3 baris Jayyid → kurang 1 (terhadap minimal 4, bukan target 6); target Rabu 4 + 1 = 5.
    ev, r = evals([z(0, 2, "jayyid"), z(1, 3, "jayyid")])
    assert r["p1"].kurang == 1
    assert (ev.carry_end.kurang, ev.carry_end.dari) == (1, day(1))
    assert tahfidz.target_info(ev, None, 4) == {"minimal": 4, "kurang_kemarin": 1, "target": 5,
                                                 "kurang_dari": day(1).isoformat()}
    ev, r = evals([z(0, 2, "jayyid"), z(1, 3, "jayyid"), z(2, 5, "mumtaz")])
    assert (r["p1"].status, r["p1"].nilai_efektif) == (DIKONVERSI, "mumtaz")  # Selasa jadi Mumtaz
    assert r["p0"].status == MAQBUL_FINAL  # Senin tetap Maqbul final
    assert (r["p2"].target, r["p2"].kurang_kemarin) == (5, 1)


def test_senin_rasib_tetap():
    ev, r = evals([z(0, 2, "rasib"), z(1, 6, "mumtaz")])
    assert (r["p0"].nilai_efektif, r["p0"].status, r["p0"].kurang, r["p0"].auto) == ("rasib", RASIB, 2, False)
    assert "tidak bisa dikonversi" in r["p0"].alasan
    assert (r["p1"].target, r["p1"].kurang_kemarin) == (4, 0)  # Rasib tidak membawa kekurangan


def test_cukup_memakai_nilai_guru_termasuk_rasib():
    _, r = evals([z(0, 4, "mumtaz"), z(1, 10, "rasib")])
    assert (r["p0"].nilai_efektif, r["p0"].status, r["p0"].below_target) == ("mumtaz", CUKUP, False)
    assert (r["p1"].nilai_efektif, r["p1"].status) == ("rasib", CUKUP)


def test_menunggu_bila_belum_ada_h_plus_1():
    ev, r = evals([z(0, 2, "jayyid")])
    assert (r["p0"].nilai_efektif, r["p0"].status) == ("maqbul", MENUNGGU)
    assert "menunggu" in r["p0"].alasan and ev.carry_end.kurang == 2


def test_jumat_ke_senin_dihitung_besok():
    fri = SetoranRow("fri", date(2026, 11, 6), "setoran", "H", "ziyadah", 1, "mumtaz", 4)
    mon = SetoranRow("mon", date(2026, 11, 9), "setoran", "H", "ziyadah", 7, "mumtaz", 4)
    _, r = evals([fri, mon])
    assert (r["fri"].status, r["fri"].nilai_efektif) == (DIKONVERSI, "mumtaz")
    assert r["fri"].alasan == "Maqbul otomatis (kurang 3 baris), dikonversi jadi Mumtaz 09/11"


def test_tajwid_dilewati():
    _, r = evals([z(0, 2, "jayyid"), other(1, mode="tajwid"), z(2, 6, "jayyid")])
    assert (r["p0"].status, r["p0"].nilai_efektif, r["p0"].ref_date) == (DIKONVERSI, "jayyid", day(2))
    assert r["p2"].target == 6


def test_setoran_ulang_dilewati():
    rows = [z(0, 2, "jayyid"), other(1, jenis="ulang", nilai="mumtaz", baris=300), z(2, 6, "mumtaz")]
    _, r = evals(rows)
    assert "p1" not in r  # setoran ulang tidak ikut aturan minimal / auto-Maqbul
    assert (r["p0"].status, r["p0"].nilai_efektif) == (DIKONVERSI, "mumtaz")
    assert (r["p2"].kurang_kemarin, r["p2"].target) == (2, 6)


def test_setoran_ulang_kurang_baris_tidak_auto_maqbul():
    _, r = evals([other(0, jenis="ulang", nilai="mumtaz", baris=1)])
    assert r == {}


@pytest.mark.parametrize("status", ["S", "I", "A"])
def test_murid_tidak_hadir_maqbul_final(status):
    ev, r = evals([z(0, 2, "jayyid"), other(1, status=status), z(2, 6, "mumtaz")])
    assert (r["p0"].status, r["p0"].nilai_efektif, r["p0"].ref_date) == (MAQBUL_FINAL, "maqbul", day(1))
    assert "tidak hadir" in r["p0"].alasan
    assert (r["p2"].target, r["p2"].kurang_kemarin) == (4, 0)  # kekurangan tidak terbawa lewat absen
    assert ev.carry_at["p1"].kurang == 2 and ev.carry_at["p2"].kurang == 0


def test_absen_di_tajwid_tidak_memutus():
    # Tidak hadir di pertemuan TAJWID bukan "tidak hadir di pertemuan setoran berikutnya".
    _, r = evals([z(0, 2, "jayyid"), other(1, mode="tajwid", status="A"), z(2, 6, "jayyid")])
    assert r["p0"].status == DIKONVERSI


def test_isian_belum_lengkap_dilewati():
    # Belum diabsen (None) dan hadir tanpa nilai: bukan H+1.
    rows = [z(0, 2, "jayyid"), other(1, status=None), other(2, jenis="ziyadah", baris=6), z(3, 6, "jayyid")]
    ev, r = evals(rows)
    assert (r["p0"].status, r["p0"].ref_date) == (DIKONVERSI, day(3))
    assert ev.carry_at["p2"].kurang == 2


def test_level_berbeda_di_h_plus_1():
    # Target H+1 = minimal H+1 (level baru) + kekurangan H.
    _, r = evals([z(0, 3, "jayyid", level=4), z(1, 6, "jayyid", level=5)])
    assert (r["p1"].minimal, r["p1"].target) == (5, 6)
    assert r["p0"].status == DIKONVERSI


def test_auto_maqbul_dari_nilai_maqbul_bisa_dikonversi():
    # Aturan 3 berlaku untuk semua nilai selain Rasib, termasuk guru memberi Maqbul.
    _, r = evals([z(0, 2, "maqbul"), z(1, 6, "jayyid")])
    assert (r["p0"].status, r["p0"].nilai_efektif) == (DIKONVERSI, "jayyid")


def test_koreksi_h_plus_1_memperbarui_h():
    rows = [z(0, 2, "jayyid"), z(1, 6, "jayyid")]
    assert evals(rows)[1]["p0"].nilai_efektif == "jayyid"
    rows[1] = z(1, 5, "jayyid")  # guru mengoreksi Selasa jadi 5 baris
    assert evals(rows)[1]["p0"].nilai_efektif == "maqbul"


# --- rata-rata ---------------------------------------------------------------------------------


def test_rata_murajaah_contoh_85():
    # §3.7: 10 nilai PR rata-rata 80 + 2 setoran ulang rata-rata 90 → (80 + 90) / 2 = 85.
    rm = tahfidz.rata_murajaah(["jayyid"] * 10, ["mumtaz", "mumtaz"])
    assert (rm.pr, rm.ulang, rm.nilai, rm.predikat, rm.n_pr, rm.n_ulang) == (
        Decimal("80.00"), Decimal("90.00"), Decimal("85.00"), "jayyid", 10, 2)


def test_rata_murajaah_satu_sisi_dan_kosong():
    assert tahfidz.rata_murajaah(["jayyid", "mumtaz"], []).nilai == Decimal("85.00")
    assert tahfidz.rata_murajaah([], ["maqbul"]).nilai == Decimal("70.00")
    rm = tahfidz.rata_murajaah([], [])
    assert rm.nilai is None and rm.predikat is None


def test_rata_murajaah_bulatkan_rincian_dulu():
    # rata PR 76,666… → 76,67 (angka di rincian); (76,67 + 90) / 2 = 83,335 → 83,34.
    rm = tahfidz.rata_murajaah(["jayyid", "jayyid", "maqbul"], ["mumtaz"])
    assert (rm.pr, rm.nilai) == (Decimal("76.67"), Decimal("83.34"))


def test_rata_ziyadah_pakai_nilai_efektif_dan_ringkasan():
    rows = [z(0, 2, "jayyid"), z(1, 6, "mumtaz"), z(2, 1, "mumtaz"),
            other(3, jenis="ulang", nilai="mumtaz", baris=30), other(4, status="A"),
            SetoranRow("p5", day(5), "setoran", "H", "ziyadah", 4, "jayyid", 4, nilai_murajaah="jayyid")]
    ev = evaluate_setoran(rows)
    # Senin dikonversi Mumtaz (90), Selasa Mumtaz (90), Rabu auto Maqbul → absen → Maqbul final (70), Sabtu Jayyid (80)
    assert [x.nilai_efektif for x in ev.ziyadah] == ["mumtaz", "mumtaz", "maqbul", "jayyid"]
    assert tahfidz.rata_ziyadah(ev.ziyadah) == Decimal("82.50")
    rk = tahfidz.ringkasan(rows, ev, day(0), day(5))
    assert rk["ziyadah"]["nilai"] == Decimal("82.50") and rk["ziyadah"]["predikat"] == "jayyid"
    assert rk["ziyadah"]["n"] == 4 and rk["ziyadah"]["baris"] == 2 + 6 + 1 + 4
    assert (rk["murajaah"]["pr"], rk["murajaah"]["ulang"], rk["murajaah"]["nilai"]) == (
        Decimal("80.00"), Decimal("90.00"), Decimal("85.00"))
    # Hanya setoran ulang (tanpa ziyadah) → rata ziyadah kosong.
    only = [other(0, jenis="ulang", nilai="mumtaz")]
    assert tahfidz.ringkasan(only, evaluate_setoran(only), day(0), day(0))["ziyadah"]["nilai"] is None


# --- PR murajaah (§3.4) ------------------------------------------------------------------------


def pr(pid: str, slot: int, at: str, **kw) -> MurajaahPR:
    return MurajaahPR(pr_id=pid, murid_id="m", slot=slot, isi=pid, assigned_pertemuan_id=at, **kw)


ORDER = {f"p{i}": (day(i), "13:30", "S1", f"p{i}") for i in range(6)}


def test_derive_pr_status():
    prs = [pr("a", 1, "p0"), pr("b", 1, "p1"), pr("c", 2, "p0", disetor_pertemuan_id="p1", disetor_baris=30),
           pr("d", 2, "p1"), pr("e", 3, "p1", status="batal"), pr("f", 3, "p0")]
    out = tahfidz.derive_pr_status(prs, ORDER)
    assert (out["a"].status, out["a"].diganti_pertemuan_id) == ("diganti", "p1")  # tidak disetor, diganti PR baru
    assert out["b"].status == "aktif"
    assert out["c"].status == "disetor" and out["d"].status == "aktif"
    assert out["e"].status == "batal" and out["f"].status == "aktif"  # PR batal tidak menggantikan


def test_due_prs():
    prs = list(tahfidz.derive_pr_status([pr("a", 1, "p0"), pr("b", 2, "p0", disetor_pertemuan_id="p2"),
                                         pr("c", 1, "p2")], ORDER).values())
    # p1 (dilihat belakangan): a masih berlaku (baru diganti di p2) → boleh dilengkapi; b sudah disetor di p2
    assert [x.pr_id for x in tahfidz.due_prs(prs, "p1", ORDER)] == ["a"]
    assert [x.pr_id for x in tahfidz.due_prs(prs, "p2", ORDER)] == ["a", "b"]  # a diganti di p2, b disetor di p2
    assert [x.pr_id for x in tahfidz.due_prs(prs, "p3", ORDER)] == ["c"]
    assert tahfidz.due_prs(prs, "p0", ORDER) == []
    # Diganti SEBELUM pertemuan ini → tidak berlaku lagi.
    assert [x.pr_id for x in tahfidz.due_prs(prs, "p4", ORDER)] == ["c"]


def test_pr_pindah_lewat_absen():
    # PR aktif tetap terisi di pertemuan mana pun sesudahnya sampai disetor/diganti (absen & tajwid tidak menyentuh).
    prs = [pr("a", 1, "p0")]
    for p in ("p1", "p2", "p3"):
        assert [x.pr_id for x in tahfidz.due_prs(prs, p, ORDER)] == ["a"]
