"""Ujian akhir bulan: `exam_score` (fungsi murni, §3.5) dan alur UjianService di memory + postgres."""

from __future__ import annotations

from decimal import Decimal

import pytest

from core.kelas import KelasService
from core.models import AppError
from core.ujian import SALAH, TAHU, Klik, exam_score, parse_soal, validate_klik
from tests.conftest import TODAY, make_user

D = Decimal


def err(fn, *a, **kw) -> AppError:
    with pytest.raises(AppError) as e:
        fn(*a, **kw)
    return e.value


def K(*pairs) -> list[tuple[int, str]]:
    return list(pairs)


# --- exam_score: fungsi murni --------------------------------------------------------------------


def test_contoh_blueprint_empat_soal_72_5_maqbul():
    # soal 1 = 2× salah + 1× dikasih tahu (−2); soal 2 = 1× salah lalu 3× dikasih tahu → hancur (−25);
    # soal 3 = 1× salah (−0,5); soal 4 lancar. Nilai = 100 − 27,5 = 72,5.
    klik = K((1, SALAH), (1, SALAH), (1, TAHU), (2, SALAH), (2, TAHU), (2, TAHU), (2, TAHU), (3, SALAH))
    r = exam_score(4, klik)
    assert [s.potongan for s in r.soal] == [D("2.00"), D("25.00"), D("0.50"), D("0.00")]
    assert [s.hancur for s in r.soal] == [False, True, False, False]
    assert r.total_potongan == D("27.50") and r.nilai == D("72.50") and r.predikat == "maqbul"
    assert r.bobot == D("25.00")
    # Potongan salah sebelum hancur tidak ikut (soal 2: 1 salah + 3 tahu tetap −25, bukan −25,5 atau −28).
    assert (r.soal[1].salah, r.soal[1].tahu, r.soal[1].nilai_sementara) == (1, 3, D("0.00"))


def test_tanpa_klik_nilai_100_mumtaz():
    r = exam_score(5, [])
    assert r.nilai == D("100.00") and r.predikat == "mumtaz" and r.total_potongan == D("0.00")
    assert all(s.nilai_sementara == D("20.00") for s in r.soal)


def test_satu_soal_hancur_dari_tiga_soal():
    r = exam_score(3, K((2, TAHU), (2, TAHU), (2, TAHU)))
    assert r.bobot == D("33.33") and r.soal[1].potongan == D("33.33") and r.total_potongan == D("33.33")
    assert r.nilai == D("66.67") and r.predikat == "rasib"


def test_semua_soal_hancur_nilai_nol_tanpa_selisih_pembulatan():
    # 3 × 33,333… = 100 tepat (bukan 99,99 atau 100,01): hitungan pecahan tepat.
    r = exam_score(3, K(*[(no, TAHU) for no in (1, 2, 3) for _ in range(3)]))
    assert r.nilai == D("0.00") and r.total_potongan == D("100.00") and r.predikat == "rasib"
    assert all(s.hancur for s in r.soal)


def test_potongan_soal_tidak_hancur_dibatasi_bobot():
    # n=10 → bobot 10. 30 salah di satu soal = −15 mentah, dibatasi −10. Dua tahu + banyak salah juga dibatasi.
    r = exam_score(10, K(*[(1, SALAH)] * 30))
    assert r.soal[0].potongan == D("10.00") and not r.soal[0].hancur and r.nilai == D("90.00")
    r = exam_score(20, K(*[(1, SALAH)] * 4 + [(1, TAHU)] * 2))  # bobot 5; mentah 2 + 2 = 4 < 5 → tidak dibatasi
    assert r.soal[0].potongan == D("4.00")
    r = exam_score(20, K(*[(1, SALAH)] * 8 + [(1, TAHU)] * 2))  # mentah 4 + 2 = 6 > 5 → 5
    assert r.soal[0].potongan == D("5.00") and not r.soal[0].hancur


def test_batas_tepat_bobot_tanpa_hancur():
    # n=4 (bobot 25): 50 salah = 25 tepat, bukan hancur; nilai total 75.
    r = exam_score(4, K(*[(1, SALAH)] * 50))
    assert r.soal[0].potongan == D("25.00") and not r.soal[0].hancur and r.nilai == D("75.00")


def test_satu_soal_n1():
    assert exam_score(1, []).nilai == D("100.00")
    assert exam_score(1, K((1, SALAH))).nilai == D("99.50")
    assert exam_score(1, K((1, TAHU), (1, TAHU))).nilai == D("98.00")
    r = exam_score(1, K((1, TAHU), (1, SALAH), (1, TAHU), (1, TAHU)))  # ke-3 → hancur → seluruh bobot 100
    assert r.nilai == D("0.00") and r.soal[0].hancur and r.predikat == "rasib"


def test_nilai_tidak_pernah_di_bawah_nol():
    r = exam_score(2, K(*[(1, TAHU)] * 3, *[(2, TAHU)] * 3, *[(2, SALAH)] * 5))
    assert r.nilai == D("0.00") and r.total_potongan == D("100.00")


@pytest.mark.parametrize("n,klik,nilai,predikat", [
    (10, K(*[(i, SALAH) for i in range(1, 11)]), D("95.00"), "mumtaz"),  # 10 × −0,5
    (10, K(*[(i, TAHU) for i in range(1, 11)]), D("90.00"), "mumtaz"),  # batas tepat 90
    (10, K(*[(i, TAHU) for i in range(1, 12 - 1)], (1, TAHU)), D("89.00"), "jayyid"),  # 11 tahu → 89
    (20, K(*[(i, TAHU) for i in range(1, 21)], *[(i, TAHU) for i in range(1, 11)]), D("70.00"), "maqbul"),  # 30 → 70
    (20, K(*[(i, TAHU) for i in range(1, 21)], *[(i, TAHU) for i in range(1, 11)], (11, SALAH)), D("69.50"), "rasib"),
])
def test_batas_predikat(n, klik, nilai, predikat):
    r = exam_score(n, klik)
    assert (r.nilai, r.predikat) == (nilai, predikat)


def test_pembulatan_setengah_ke_atas_dua_desimal():
    # n=3, bobot 33,333…; 1 salah = −0,5 → 99,50. n=7: 1 hancur = 14,2857… → nilai 85,71.
    assert exam_score(3, K((1, SALAH))).nilai == D("99.50")
    r = exam_score(7, K(*[(1, TAHU)] * 3))
    assert r.soal[0].potongan == D("14.29") and r.nilai == D("85.71")


def test_klik_tidak_valid():
    with pytest.raises(ValueError):
        exam_score(0, [])
    with pytest.raises(ValueError):
        exam_score(2, K((3, SALAH)))
    with pytest.raises(ValueError):
        exam_score(2, K((1, "x")))


def test_validate_klik():
    ok = [Klik(1, SALAH), Klik(1, TAHU), Klik(1, TAHU), Klik(1, TAHU), Klik(2, SALAH)]
    validate_klik(2, ok)
    assert "hancur" in err(validate_klik, 2, ok + [Klik(1, SALAH)]).message  # setelah hancur tidak bisa diklik lagi
    assert "tidak ada" in err(validate_klik, 2, [Klik(3, SALAH)]).message
    assert err(validate_klik, 2, [Klik(1, "lain")]).code == "VALIDATION_ERROR"
    assert err(validate_klik, 1, [Klik(1, SALAH)] * 2001).code == "VALIDATION_ERROR"


def test_parse_soal_validasi_quran():
    s = parse_soal([{"surat": 78, "ayat": 1}, {"surat": 114, "ayat": 6}])  # boleh pindah surat
    assert [(x.nomor, x.surat, x.ayat) for x in s] == [(1, 78, 1), (2, 114, 6)]
    assert "hanya 6 ayat" in err(parse_soal, [{"surat": 114, "ayat": 7}]).message
    assert "Soal 2" in err(parse_soal, [{"surat": 1, "ayat": 1}, {"surat": 115, "ayat": 1}]).message
    assert "Soal 1" in err(parse_soal, [{"surat": 1}]).message  # ayat wajib
    assert err(parse_soal, []).code == "VALIDATION_ERROR"
    assert err(parse_soal, [{"surat": 1, "ayat": 1}] * 41).code == "VALIDATION_ERROR"
    assert err(parse_soal, [{"surat": "1", "ayat": 1}]).code == "VALIDATION_ERROR"


def test_klik_acak_konsisten_dengan_hitungan_manual():
    # Properti: urutan klik tidak mengubah nilai; nilai = 100 − Σ min(bobot, 0,5·salah + tahu) (soal hancur = bobot).
    import random

    rng = random.Random(7)
    for _ in range(200):
        n = rng.randint(1, 12)
        counts = {no: [0, 0] for no in range(1, n + 1)}
        klik = []
        for _ in range(rng.randint(0, 40)):
            no = rng.randint(1, n)
            jenis = rng.choice((SALAH, TAHU))
            if jenis == TAHU and counts[no][1] >= 3:
                continue
            counts[no][0 if jenis == SALAH else 1] += 1
            klik.append((no, jenis))
        a = exam_score(n, klik)
        b = exam_score(n, list(reversed(klik)))
        assert a.nilai == b.nilai and D("0") <= a.nilai <= D("100")
        bobot = 100 / n
        manual = 100 - sum(bobot if t >= 3 else min(bobot, s * 0.5 + t) for s, t in counts.values())
        assert abs(float(a.nilai) - max(0.0, manual)) < 0.006, (n, counts)


# --- UjianService (memory + postgres) -----------------------------------------------------------

KELAS = "Umar"
SOAL = [{"surat": 78, "ayat": 1}, {"surat": 79, "ayat": 5}, {"surat": 80, "ayat": 10}, {"surat": 114, "ayat": 1}]
EMPAT_SOAL = K((1, SALAH), (1, SALAH), (1, TAHU), (2, SALAH), (2, TAHU), (2, TAHU), (2, TAHU), (3, SALAH))


def kl(pairs) -> list[dict]:
    return [{"soal": s, "jenis": j} for s, j in pairs]


@pytest.fixture
def ks(repo, clock) -> KelasService:
    return KelasService(repo, clock)


@pytest.fixture
def kelas(ks, admin, guru):
    ks.set_guru(admin, KELAS, guru.user_id)
    ks.set_jadwal(admin, KELAS, "S1", "tahfidz")
    return {"Ahmad": ks.add_murid(admin, "Ahmad", KELAS, level=4), "Zaid": ks.add_murid(admin, "Zaid", KELAS, level=2)}


PERIOD = TODAY.strftime("%Y-%m")


def test_alur_penuh_mulai_klik_selesai(ks, guru, kelas, repo):
    aid = kelas["Ahmad"].murid_id
    ov = ks.ujian.overview(guru, KELAS, PERIOD)
    assert ov["tahfidz"] and ov["counts"] == {"murid": 2, "final": 0, "berjalan": 0}
    assert [(r["nama"], r["status"]) for r in ov["murid"]] == [("Ahmad", "belum"), ("Zaid", "belum")]

    u = ks.ujian.start(guru, KELAS, aid, SOAL)
    assert u["status"] == "berjalan" and u["jumlah_soal"] == 4 and u["date"] == TODAY.isoformat()
    assert u["soal"][1]["label"] == "An-Nazi'at 5" and u["hasil"]["nilai"] == 100.0 and u["nilai"] is None
    uid = u["ujian_id"]
    assert ks.ujian.overview(guru, KELAS, PERIOD)["murid"][0]["status"] == "berjalan"

    u = ks.ujian.save_progress(guru, KELAS, uid, kl(EMPAT_SOAL[:3]))
    assert u["hasil"]["nilai"] == 98.0 and len(u["klik"]) == 3  # -2 sejauh ini (2 salah + 1 tahu)
    # Simpan ulang keadaan yang sama = aman (idempoten), dan undo = kirim daftar lebih pendek.
    assert ks.ujian.save_progress(guru, KELAS, uid, kl(EMPAT_SOAL[:3]))["hasil"]["nilai"] == 98.0
    assert ks.ujian.save_progress(guru, KELAS, uid, kl(EMPAT_SOAL[:2]))["hasil"]["nilai"] == 99.0

    done = ks.ujian.finish(guru, KELAS, uid, kl(EMPAT_SOAL))
    assert done["status"] == "final" and done["nilai"] == 72.5 and done["predikat"] == "maqbul"
    assert done["hasil"]["soal"][1]["hancur"] is True
    assert repo.ujian.get(uid).nilai == D("72.50")
    # Selesai dua kali = hasil yang sama; klik berbeda ditolak.
    assert ks.ujian.finish(guru, KELAS, uid)["nilai"] == 72.5
    assert err(ks.ujian.finish, guru, KELAS, uid, kl(EMPAT_SOAL[:2])).code == "EXAM_NOT_RUNNING"
    assert err(ks.ujian.save_progress, guru, KELAS, uid, []).code == "EXAM_NOT_RUNNING"

    ov = ks.ujian.overview(guru, KELAS, PERIOD)
    r = ov["murid"][0]
    assert (r["status"], r["nilai"], r["predikat"], r["jumlah_soal"]) == ("final", 72.5, "maqbul", 4)
    assert ov["counts"]["final"] == 1 and ov["ujian"][0]["nama"] == "Ahmad"
    assert ks.ujian.final_scores([aid], PERIOD) == {aid: D("72.50")}
    audit = [e for e in repo.audit.recent() if e.action == "ujian.final"]
    assert len(audit) == 1 and '"nilai": "72.50"' in audit[0].after_json


def test_satu_final_per_murid_per_bulan_dan_buka_kembali(ks, guru, admin, kelas, repo, clock):
    aid = kelas["Ahmad"].murid_id
    uid = ks.ujian.start(guru, KELAS, aid, SOAL)["ujian_id"]
    e = err(ks.ujian.start, guru, KELAS, aid, SOAL)  # sudah berjalan
    assert e.code == "EXAM_IN_PROGRESS" and e.extra["ujian_id"] == uid
    ks.ujian.finish(guru, KELAS, uid, kl(EMPAT_SOAL))
    e = err(ks.ujian.start, guru, KELAS, aid, SOAL)
    assert e.code == "EXAM_ALREADY_FINAL" and e.extra["ujian_id"] == uid

    # Buka kembali: wajib alasan; ujian lama tetap ada (dibatalkan) + audit; murid boleh diuji ulang.
    assert err(ks.ujian.reopen, guru, KELAS, uid, "  ").code == "REASON_REQUIRED"
    r = ks.ujian.reopen(guru, KELAS, uid, "Murid sakit saat ujian")
    assert r["status"] == "dibatalkan" and r["nilai"] == 72.5 and len(r["klik"]) == 8
    assert err(ks.ujian.reopen, guru, KELAS, uid, "lagi").code == "EXAM_NOT_FINAL"
    log = next(e for e in repo.audit.recent() if e.action == "ujian.reopen")
    assert log.reason == "Murid sakit saat ujian" and '"status": "final"' in log.before_json

    clock.advance(minutes=5)  # ujian kedua dibuat belakangan → urutan riwayat (terbaru dulu) pasti
    uid2 = ks.ujian.start(guru, KELAS, aid, SOAL[:2])["ujian_id"]
    assert uid2 != uid
    ks.ujian.finish(guru, KELAS, uid2, kl([(1, SALAH)]))
    ov = ks.ujian.overview(admin, KELAS, PERIOD)
    assert ov["murid"][0]["nilai"] == 99.5 and ov["murid"][0]["dibatalkan"] == 1
    assert [(x["status"], x["nilai"]) for x in ov["ujian"]] == [("final", 99.5), ("dibatalkan", 72.5)]
    # Hanya satu ujian final tersisa → nilai bulan itu = yang baru.
    assert ks.ujian.final_scores([aid], PERIOD) == {aid: D("99.50")}


def test_batalkan_ujian_berjalan(ks, guru, admin, kelas, repo):
    aid = kelas["Ahmad"].murid_id
    uid = ks.ujian.start(guru, KELAS, aid, SOAL)["ujian_id"]
    assert ks.ujian.cancel(guru, KELAS, uid)["status"] == "dibatalkan"  # guru: alasan opsional
    assert err(ks.ujian.cancel, guru, KELAS, uid).code == "EXAM_NOT_RUNNING"
    uid2 = ks.ujian.start(guru, KELAS, aid, SOAL)["ujian_id"]  # setelah batal boleh mulai lagi
    assert err(ks.ujian.cancel, admin, KELAS, uid2).code == "REASON_REQUIRED"  # admin: alasan wajib
    ks.ujian.cancel(admin, KELAS, uid2, "Salah pilih murid")
    assert [e.action for e in repo.audit.recent()][:2] == ["ujian.cancel", "ujian.cancel"]
    # Tidak bisa membatalkan lewat cancel bila sudah final.
    uid3 = ks.ujian.start(guru, KELAS, aid, SOAL)["ujian_id"]
    ks.ujian.finish(guru, KELAS, uid3, [])
    assert err(ks.ujian.cancel, guru, KELAS, uid3).code == "EXAM_NOT_RUNNING"
    assert ks.ujian.get(guru, KELAS, uid3)["nilai"] == 100.0


def test_hak_akses(ks, guru, admin, kelas, repo):
    aid, zid = kelas["Ahmad"].murid_id, kelas["Zaid"].murid_id
    lain = make_user(repo, "Guru B")
    uid = ks.ujian.start(guru, KELAS, aid, SOAL)["ujian_id"]
    for fn, args in ((ks.ujian.start, (KELAS, aid, SOAL)), (ks.ujian.overview, (KELAS, PERIOD)),
                     (ks.ujian.get, (KELAS, uid)), (ks.ujian.save_progress, (KELAS, uid, [])),
                     (ks.ujian.finish, (KELAS, uid)), (ks.ujian.cancel, (KELAS, uid)),
                     (ks.ujian.reopen, (KELAS, uid, "x"))):
        assert err(fn, lain, *args).code == "FORBIDDEN_KELAS"
    # Admin tidak menguji, tetapi boleh melihat.
    for fn, args in ((ks.ujian.start, (KELAS, aid, SOAL)), (ks.ujian.save_progress, (KELAS, uid, [])),
                     (ks.ujian.finish, (KELAS, uid))):
        assert err(fn, admin, *args).code == "EXAM_GURU_ONLY"
    assert ks.ujian.get(admin, KELAS, uid)["status"] == "berjalan"
    # Ujian milik kelas lain tidak bisa dibuka lewat kelas ini.
    assert err(ks.ujian.get, admin, "Ali", uid).code == "UJIAN_NOT_FOUND"
    assert err(ks.ujian.get, guru, KELAS, "tidak-ada").code == "UJIAN_NOT_FOUND"
    # Murid harus murid aktif kelas ini.
    other = ks.add_murid(admin, "Umar B", "Ali")
    assert err(ks.ujian.start, guru, KELAS, other.murid_id, SOAL).code == "MURID_NOT_IN_KELAS"
    ks.update_murid(admin, zid, active=False)
    assert err(ks.ujian.start, guru, KELAS, zid, SOAL).code == "MURID_NOT_IN_KELAS"


def test_kelas_bukan_tahfidz_dan_validasi(ks, guru, admin, kelas):
    aid = kelas["Ahmad"].murid_id
    ks.set_jadwal(admin, KELAS, "S1", "template")
    assert err(ks.ujian.start, guru, KELAS, aid, SOAL).code == "NOT_TAHFIDZ"
    assert ks.ujian.overview(guru, KELAS, PERIOD)["tahfidz"] is False
    ks.set_jadwal(admin, KELAS, "S1", "tahfidz")
    assert err(ks.ujian.start, guru, KELAS, aid, [{"surat": 114, "ayat": 99}]).code == "VALIDATION_ERROR"
    uid = ks.ujian.start(guru, KELAS, aid, SOAL[:1])["ujian_id"]
    assert err(ks.ujian.save_progress, guru, KELAS, uid, kl([(2, SALAH)])).code == "VALIDATION_ERROR"  # soal 2 tak ada
    hancur = kl([(1, TAHU)] * 3 + [(1, SALAH)])
    assert err(ks.ujian.save_progress, guru, KELAS, uid, hancur).code == "VALIDATION_ERROR"
    assert err(ks.ujian.save_progress, guru, KELAS, uid, [{"soal": "x"}]).code == "VALIDATION_ERROR"
    # Klik yang ditolak tidak mengubah isi tersimpan.
    assert ks.ujian.get(guru, KELAS, uid)["klik"] == []


def test_periode_dan_jendela_edit(ks, guru, admin, kelas, clock):
    aid = kelas["Ahmad"].murid_id
    assert err(ks.ujian.start, guru, KELAS, aid, SOAL, "2026-12").code == "PERIOD_IN_FUTURE"
    assert err(ks.ujian.start, guru, KELAS, aid, SOAL, "2026-09").code == "PERIOD_LOCKED"
    uid = ks.ujian.start(guru, KELAS, aid, SOAL, "2026-10")["ujian_id"]  # bulan lalu boleh (ujian di awal bulan)
    ks.ujian.finish(guru, KELAS, uid, [])
    assert ks.ujian.overview(guru, KELAS, "2026-10")["murid"][0]["status"] == "final"
    assert ks.ujian.overview(guru, KELAS, PERIOD)["murid"][0]["status"] == "belum"
    # 8 hari kemudian: guru tidak bisa lagi membuka kembali; admin bisa (alasan wajib).
    clock.advance(days=8)
    assert err(ks.ujian.reopen, guru, KELAS, uid, "koreksi").code == "UJIAN_LOCKED"
    assert err(ks.ujian.reopen, admin, KELAS, uid, "").code == "REASON_REQUIRED"
    assert ks.ujian.reopen(admin, KELAS, uid, "Koreksi admin")["status"] == "dibatalkan"


def test_murid_pindah_kelas_ujian_tetap_terbaca(ks, guru, admin, kelas):
    aid = kelas["Ahmad"].murid_id
    uid = ks.ujian.start(guru, KELAS, aid, SOAL)["ujian_id"]
    ks.ujian.finish(guru, KELAS, uid, [])
    ks.update_murid(admin, aid, kelas="Ali")
    assert ks.ujian.get(admin, "Ali", uid)["status"] == "final"  # lewat kelas barunya
    assert ks.ujian.get(admin, KELAS, uid)["nilai"] == 100.0  # dan lewat kelas saat ujian
    assert [r["nama"] for r in ks.ujian.overview(admin, KELAS, PERIOD)["murid"]] == ["Zaid"]


def test_dua_ujian_final_ditolak_database(ks, guru, kelas, repo):
    """Jaring pengaman terakhir: unique index (Postgres) / peniru di memory menolak final ganda."""
    from core.repo.base import DuplicateUjianError

    aid = kelas["Ahmad"].murid_id
    uid = ks.ujian.start(guru, KELAS, aid, SOAL)["ujian_id"]
    ks.ujian.finish(guru, KELAS, uid, [])
    first = repo.ujian.get(uid)
    with pytest.raises(DuplicateUjianError):
        repo.ujian.create(first.model_copy(update={"ujian_id": "dup-final"}))
    with pytest.raises(DuplicateUjianError):
        repo.ujian.create(first.model_copy(update={"ujian_id": "dup-run", "status": "final"}))
    run = first.model_copy(update={"ujian_id": "r1", "status": "berjalan", "nilai": None})
    repo.ujian.create(run)
    with pytest.raises(DuplicateUjianError):
        repo.ujian.create(run.model_copy(update={"ujian_id": "r2"}))
    # Dua ujian dibatalkan boleh banyak.
    for i in range(3):
        repo.ujian.create(first.model_copy(update={"ujian_id": f"c{i}", "status": "dibatalkan"}))
    assert sum(1 for u in repo.ujian.list() if u.status == "dibatalkan") == 3
