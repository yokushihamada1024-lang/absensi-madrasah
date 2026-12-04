"""Manajemen kelas tahap 1: murid, guru kelas, jadwal modul, pertemuan & absensi murid (memory + postgres)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from core.kelas import EDIT_WINDOW_DAYS, KelasService, Mark
from core.models import AppError, NamedItem, SessionInstance
from tests.conftest import TODAY, make_user

KELAS = "Umar"


def err(fn, *a, **kw) -> AppError:
    with pytest.raises(AppError) as e:
        fn(*a, **kw)
    return e.value


def actions(repo) -> list[str]:
    return [e.action for e in repo.audit.recent(100)]


@pytest.fixture
def ks(repo, clock) -> KelasService:
    return KelasService(repo, clock)


@pytest.fixture
def guru_b(repo):
    return make_user(repo, "Guru B")


@pytest.fixture
def kelas(ks, repo, admin, guru):
    """Kelas Umar: guru A, jadwal S1 tahfidz, 3 murid."""
    ks.set_guru(admin, KELAS, guru.user_id)
    ks.set_jadwal(admin, KELAS, "S1", "tahfidz")
    ms = [ks.add_murid(admin, n, KELAS, nis=str(i)) for i, n in enumerate(["Zaid", "Ahmad", "Fatimah"], 1)]
    return {m.nama: m for m in ms}


# --- murid ------------------------------------------------------------------------------------


def test_murid_crud_and_audit(ks, repo, admin):
    m = ks.add_murid(admin, "  Ahmad  ", KELAS, nis=" 001 ")
    assert (m.nama, m.nis, m.level, m.active, m.kelas) == ("Ahmad", "001", 1, True, KELAS)
    assert repo.murid.get(m.murid_id) == m
    moved = ks.update_murid(admin, m.murid_id, kelas="Ali", nama="Ahmad Z")
    assert moved.kelas == "Ali" and moved.nama == "Ahmad Z"
    off = ks.update_murid(admin, m.murid_id, active=False)
    assert not off.active
    assert ks.update_murid(admin, m.murid_id, active=False) == off  # tanpa perubahan → tidak ada audit baru
    assert actions(repo).count("murid.update") == 2 and "murid.create" in actions(repo)
    assert [x.murid_id for x in ks.list_murid(include_inactive=False)] == []
    assert [x.murid_id for x in ks.list_murid("Ali")] == [m.murid_id]


def test_murid_validation(ks, repo, admin):
    assert err(ks.add_murid, admin, "  ", KELAS).code == "VALIDATION_ERROR"
    assert err(ks.add_murid, admin, "A", KELAS, level=16).code == "VALIDATION_ERROR"
    assert err(ks.add_murid, admin, "A", "Tidak Ada").code == "KELAS_NOT_FOUND"
    repo.meta.save_items("kelas", [NamedItem(name="Ali", active=False)])
    assert err(ks.add_murid, admin, "A", "Ali").code == "KELAS_INACTIVE"
    m = ks.add_murid(admin, "A", KELAS)
    assert err(ks.update_murid, admin, m.murid_id, kelas="Ali").code == "KELAS_INACTIVE"
    assert err(ks.update_murid, admin, "x", nama="B").code == "MURID_NOT_FOUND"


def test_set_level_needs_reason_and_audits(ks, repo, admin):
    m = ks.add_murid(admin, "Ahmad", KELAS)
    assert err(ks.set_level, admin, m.murid_id, 5, "  ").code == "REASON_REQUIRED"
    assert err(ks.set_level, admin, m.murid_id, 16, "x").code == "VALIDATION_ERROR"
    assert ks.set_level(admin, m.murid_id, 5, "Hafalan sudah lebih jauh").level == 5
    e = repo.audit.recent(1)[0]
    assert e.action == "murid.level" and e.reason == "Hafalan sudah lebih jauh"
    assert '"level": 1' in e.before_json and '"level": 5' in e.after_json


# --- guru kelas & jadwal ----------------------------------------------------------------------


def test_set_guru(ks, repo, admin, guru, guru_b):
    ks.set_guru(admin, KELAS, guru.user_id)
    assert repo.kelas.guru_map() == {KELAS: guru.user_id}
    ks.set_guru(admin, KELAS, guru_b.user_id)  # 1 kelas = 1 guru: diganti
    assert repo.kelas.guru_map() == {KELAS: guru_b.user_id}
    ks.set_guru(admin, "Ali", guru_b.user_id)  # 1 guru boleh beberapa kelas
    assert set(repo.kelas.guru_map()) == {KELAS, "Ali"}
    assert err(ks.set_guru, admin, KELAS, admin.user_id).code == "NOT_GURU"
    assert err(ks.set_guru, admin, KELAS, "tidak-ada").code == "NOT_GURU"
    assert err(ks.set_guru, admin, "Tidak Ada", guru.user_id).code == "KELAS_NOT_FOUND"
    ks.set_guru(admin, KELAS, None)
    assert KELAS not in repo.kelas.guru_map()
    assert actions(repo).count("kelas.guru") == 4


def test_guru_kelas_survives_kelas_list_save(ks, repo, admin, guru):
    ks.set_guru(admin, KELAS, guru.user_id)
    repo.meta.save_items("kelas", [NamedItem(name=KELAS, active=False)])
    repo.meta.save_items("kelas", [NamedItem(name=KELAS, active=True)])
    assert repo.kelas.guru_map() == {KELAS: guru.user_id}


def test_inactive_guru_rejected(ks, repo, admin, guru):
    repo.users.update(guru.model_copy(update={"active": False}))
    assert err(ks.set_guru, admin, KELAS, guru.user_id).code == "NOT_GURU"


def test_set_jadwal(ks, repo, admin):
    j = ks.set_jadwal(admin, KELAS, "S1", "tahfidz")
    assert (j.modul, j.active, j.template_id) == ("tahfidz", True, None)
    assert ks.set_jadwal(admin, KELAS, "S1", "tahfidz") == j  # idempoten, tanpa audit baru
    ks.set_jadwal(admin, KELAS, "S1", "template")
    ks.set_jadwal(admin, KELAS, "S1", "template", active=False)
    assert [x.modul for x in ks.list_jadwal(KELAS)] == ["template"] and not ks.list_jadwal(KELAS)[0].active
    assert actions(repo).count("jadwal.update") == 3
    assert err(ks.set_jadwal, admin, KELAS, "S9", "tahfidz").code == "UNKNOWN_SESSION"
    assert err(ks.set_jadwal, admin, KELAS, "S1", "lain").code == "VALIDATION_ERROR"
    assert err(ks.set_jadwal, admin, "Tidak Ada", "S1", "tahfidz").code == "KELAS_NOT_FOUND"


# --- pertemuan & absensi murid ----------------------------------------------------------------


def marks(kelas, **by_name) -> list[Mark]:
    return [Mark(kelas[n].murid_id, s) for n, s in by_name.items()]


def test_guru_opens_and_saves_pertemuan(ks, repo, guru, kelas):
    v = ks.get_pertemuan(guru, KELAS, TODAY, "S1")
    assert not v.exists and v.editable and v.mode == "setoran" and v.modul == "tahfidz"
    assert [r.murid.nama for r in v.rows] == ["Ahmad", "Fatimah", "Zaid"] and v.filled == 0 and v.total == 3
    assert repo.pertemuan.list() == []  # GET tidak menulis

    v = ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H", Zaid="S"))
    assert v.exists and v.filled == 2 and v.total == 3
    assert {r.murid.nama: r.status for r in v.rows} == {"Ahmad": "H", "Fatimah": None, "Zaid": "S"}
    p = repo.pertemuan.find(KELAS, TODAY, "S1")
    assert p.guru_user_id == guru.user_id and p.modul == "tahfidz" and p.mode == "setoran"
    assert actions(repo).count("pertemuan.create") == 1

    # Simpan per baris: menambah satu murid, sisanya tidak tersentuh; hari yang sama → tanpa audit baru.
    v = ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=[Mark(kelas["Fatimah"].murid_id, "I", "izin sakit gigi")])
    assert v.filled == 3 and {r.murid.nama: r.status for r in v.rows}["Ahmad"] == "H"
    assert [r.catatan for r in v.rows if r.murid.nama == "Fatimah"] == ["izin sakit gigi"]
    assert len(repo.pertemuan.list()) == 1 and actions(repo).count("pertemuan.update") == 0

    # Ubah status yang sudah ada.
    v = ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Zaid="H"))
    assert {r.murid.nama: r.status for r in v.rows}["Zaid"] == "H"


def test_save_without_changes_does_not_touch_updated_at(ks, repo, clock, guru, kelas):
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H"))
    t0 = repo.pertemuan.find(KELAS, TODAY, "S1").updated_at
    clock.advance(minutes=5)
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H"))
    assert repo.pertemuan.find(KELAS, TODAY, "S1").updated_at == t0
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="A"))
    assert repo.pertemuan.find(KELAS, TODAY, "S1").updated_at > t0


def test_only_the_kelas_guru_may_access(ks, guru, guru_b, kelas):
    assert err(ks.get_pertemuan, guru_b, KELAS, TODAY, "S1").code == "FORBIDDEN_KELAS"
    assert err(ks.save_pertemuan, guru_b, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H")).code == "FORBIDDEN_KELAS"
    assert err(ks.get_pertemuan, guru, "Ali", TODAY, "S1").code == "FORBIDDEN_KELAS"  # kelas lain
    assert err(ks.get_pertemuan, guru, "Tidak Ada", TODAY, "S1").code == "KELAS_NOT_FOUND"


def test_requires_jadwal_modul(ks, repo, admin, guru, kelas):
    assert err(ks.get_pertemuan, guru, KELAS, TODAY, "S2").code == "JADWAL_NOT_SET"
    assert err(ks.save_pertemuan, guru, KELAS, TODAY, "S2").code == "JADWAL_NOT_SET"
    assert err(ks.get_pertemuan, guru, KELAS, TODAY, "S9").code == "UNKNOWN_SESSION"
    # Jadwal dinonaktifkan: pertemuan yang sudah ada tetap terbaca, yang baru tidak bisa dibuka.
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H"))
    ks.set_jadwal(admin, KELAS, "S1", "tahfidz", active=False)
    assert ks.get_pertemuan(guru, KELAS, TODAY, "S1").exists
    assert err(ks.get_pertemuan, guru, KELAS, TODAY - timedelta(days=1), "S1").code == "JADWAL_NOT_SET"


def test_guru_edit_window_h7_and_future(ks, guru, kelas):
    edge = TODAY - timedelta(days=EDIT_WINDOW_DAYS)
    v = ks.save_pertemuan(guru, KELAS, edge, "S1", marks=marks(kelas, Ahmad="H"))
    assert v.editable and v.edit_deadline == edge
    old = edge - timedelta(days=1)
    assert err(ks.save_pertemuan, guru, KELAS, old, "S1", marks=marks(kelas, Ahmad="H")).code == "PERTEMUAN_LOCKED"
    assert not ks.get_pertemuan(guru, KELAS, old, "S1").editable  # boleh dilihat, tidak boleh diubah
    assert err(ks.save_pertemuan, guru, KELAS, TODAY + timedelta(days=1), "S1").code == "DATE_IN_FUTURE"


def test_admin_correction_needs_reason_and_is_audited(ks, repo, admin, guru, kelas):
    old = TODAY - timedelta(days=30)
    assert err(ks.save_pertemuan, admin, KELAS, old, "S1", marks=marks(kelas, Ahmad="H")).code == "REASON_REQUIRED"
    v = ks.save_pertemuan(admin, KELAS, old, "S1", marks=marks(kelas, Ahmad="H"), reason="Rekap kertas bulan lalu")
    assert v.editable and v.edit_deadline is None
    assert repo.pertemuan.find(KELAS, old, "S1").guru_user_id == guru.user_id  # guru kelas, bukan admin
    ks.save_pertemuan(admin, KELAS, old, "S1", marks=marks(kelas, Ahmad="S"), reason="Ternyata sakit")
    e = repo.audit.recent(1)[0]
    assert e.action == "pertemuan.update" and e.reason == "Ternyata sakit" and e.actor == admin.user_id
    assert '"Ahmad"' not in e.before_json and kelas["Ahmad"].murid_id in e.before_json
    assert err(ks.save_pertemuan, admin, KELAS, TODAY + timedelta(days=1), "S1", reason="x").code == "DATE_IN_FUTURE"


def test_guru_correction_on_past_day_is_audited(ks, repo, guru, kelas):
    yesterday = TODAY - timedelta(days=1)
    ks.save_pertemuan(guru, KELAS, yesterday, "S1", marks=marks(kelas, Ahmad="H"))
    assert "pertemuan.update" not in actions(repo)
    ks.save_pertemuan(guru, KELAS, yesterday, "S1", marks=marks(kelas, Ahmad="A"))
    assert actions(repo).count("pertemuan.update") == 1


def test_mark_validation(ks, repo, admin, guru, kelas):
    other = ks.add_murid(admin, "Murid Ali", "Ali")
    assert err(ks.save_pertemuan, guru, KELAS, TODAY, "S1", marks=[Mark(kelas["Ahmad"].murid_id, "X")]).code \
        == "VALIDATION_ERROR"
    dup = [Mark(kelas["Ahmad"].murid_id, "H"), Mark(kelas["Ahmad"].murid_id, "S")]
    assert err(ks.save_pertemuan, guru, KELAS, TODAY, "S1", marks=dup).code == "VALIDATION_ERROR"
    assert err(ks.save_pertemuan, guru, KELAS, TODAY, "S1", marks=[Mark(other.murid_id, "H")]).code \
        == "MURID_NOT_IN_KELAS"
    assert err(ks.save_pertemuan, guru, KELAS, TODAY, "S1", marks=[Mark("tidak-ada", "H")]).code == "MURID_NOT_FOUND"
    assert repo.pertemuan.list() == []  # gagal validasi → tidak ada pertemuan setengah jadi
    ks.update_murid(admin, kelas["Zaid"].murid_id, active=False)
    assert err(ks.save_pertemuan, guru, KELAS, TODAY, "S1", marks=marks(kelas, Zaid="H")).code == "MURID_INACTIVE"


def test_inactive_or_moved_murid_keeps_old_entries(ks, admin, guru, kelas):
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Zaid="H", Ahmad="H"))
    ks.update_murid(admin, kelas["Zaid"].murid_id, active=False)
    ks.update_murid(admin, kelas["Ahmad"].murid_id, kelas="Ali")  # pindah kelas
    v = ks.get_pertemuan(guru, KELAS, TODAY, "S1")
    by = {r.murid.nama: r for r in v.rows}
    assert by["Zaid"].status == "H" and not by["Zaid"].murid.active  # tetap terlihat di pertemuan lama
    assert by["Ahmad"].status == "H" and by["Ahmad"].murid.kelas == "Ali"
    assert v.total == 1  # hanya Fatimah yang aktif di kelas ini
    # Besok: murid nonaktif/pindah tidak muncul.
    nxt = ks.get_pertemuan(guru, KELAS, TODAY - timedelta(days=1), "S1")
    assert [r.murid.nama for r in nxt.rows] == ["Fatimah"]


def test_mode_and_tajwid_notes(ks, repo, admin, guru, kelas):
    v = ks.save_pertemuan(guru, KELAS, TODAY, "S1", mode="tajwid", catatan_tajwid=" Idgham ", catatan_tahsin="Makhraj",
                          marks=marks(kelas, Ahmad="H"))
    assert (v.mode, v.catatan_tajwid, v.catatan_tahsin) == ("tajwid", "Idgham", "Makhraj")
    v = ks.save_pertemuan(guru, KELAS, TODAY, "S1", mode="setoran")
    assert v.mode == "setoran" and v.catatan_tajwid == "Idgham"  # catatan tidak hilang
    assert err(ks.save_pertemuan, guru, KELAS, TODAY, "S1", mode="umum").code == "VALIDATION_ERROR"
    # Modul umum: mode 'umum', tanpa catatan tajwid/tahsin.
    ks.set_guru(admin, "Ali", guru.user_id)
    ks.set_jadwal(admin, "Ali", "S2", "template")
    u = ks.save_pertemuan(guru, "Ali", TODAY, "S2")
    assert u.mode == "umum" and u.modul == "template"
    assert err(ks.save_pertemuan, guru, "Ali", TODAY, "S2", mode="setoran").code == "VALIDATION_ERROR"
    assert err(ks.save_pertemuan, guru, "Ali", TODAY, "S2", catatan_tajwid="x").code == "VALIDATION_ERROR"


def test_existing_pertemuan_keeps_its_modul(ks, admin, guru, kelas):
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H"))
    ks.set_jadwal(admin, KELAS, "S1", "template")
    v = ks.get_pertemuan(guru, KELAS, TODAY, "S1")
    assert v.modul == "tahfidz" and v.mode == "setoran"


# --- Kelas Saya & ringkasan -------------------------------------------------------------------


def test_mine_lists_only_own_active_kelas(ks, repo, admin, guru, guru_b, kelas):
    ks.set_jadwal(admin, KELAS, "S2", "template")
    ks.set_guru(admin, "Ali", guru_b.user_id)
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H", Zaid="H"))
    out = ks.mine(guru)
    assert [k["name"] for k in out] == [KELAS] and out[0]["murid_count"] == 3
    s1, s2 = out[0]["sessions"]
    assert (s1["code"], s1["modul"], s1["filled"], s1["total"], s1["mode"]) == ("S1", "tahfidz", 2, 3, "setoran")
    assert (s2["code"], s2["modul"], s2["filled"], s2["mode"]) == ("S2", "template", 0, None)
    assert [k["name"] for k in ks.mine(guru_b)] == ["Ali"] and ks.mine(guru_b)[0]["sessions"] == []
    repo.meta.save_items("kelas", [NamedItem(name=KELAS, active=False)])
    assert ks.mine(guru) == []
    assert ks.mine(admin) == []


def open_session(repo, clock, code="S1") -> None:
    now = clock()
    repo.sessions.create(SessionInstance(session_id=f"s-{code}", date=TODAY, code=code, scheduled_start=now,
                                         scheduled_end=now + timedelta(hours=2), opened_at=now, opened_by="a"))


def test_overview_warns_when_today_not_filled(ks, repo, clock, admin, guru, kelas):
    ov = ks.overview("2026-11")
    k = next(x for x in ov["kelas"] if x["name"] == KELAS)
    assert k["guru"]["name"] == guru.name and k["murid_count"] == 3 and k["issues"] == []
    assert k["today"][0]["missing"] is False and not k["today"][0]["due"]  # 13:20, sesi belum selesai
    empty = next(x for x in ov["kelas"] if x["name"] == "Ali")
    assert set(empty["issues"]) == {"Belum ada guru kelas", "Belum ada jadwal modul", "Belum ada murid"}

    clock.set_wib(TODAY, "16:00")  # sesi selesai, tetapi tidak ada sinyal hari belajar → belum ditandai
    assert ks.overview("2026-11")["missing_today"] == 0
    repo.sessions.create(SessionInstance(session_id="s1", date=TODAY, code="S1", scheduled_start=clock(),
                                         scheduled_end=clock(), opened_at=clock(), opened_by="a"))
    ov = ks.overview("2026-11")
    t = next(x for x in ov["kelas"] if x["name"] == KELAS)["today"][0]
    assert t["due"] and t["missing"] and t["filled"] == 0 and ov["missing_today"] == 1

    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H"))
    t = next(x for x in ks.overview("2026-11")["kelas"] if x["name"] == KELAS)["today"][0]
    assert not t["missing"] and t["partial"] and t["filled"] == 1
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Zaid="S", Fatimah="A"))
    t = next(x for x in ks.overview("2026-11")["kelas"] if x["name"] == KELAS)["today"][0]
    assert not t["missing"] and not t["partial"]


def test_overview_filled_elsewhere_is_a_teaching_day_signal(ks, repo, clock, admin, guru, guru_b, kelas):
    ks.set_guru(admin, "Ali", guru_b.user_id)
    ks.set_jadwal(admin, "Ali", "S1", "tahfidz")
    m = ks.add_murid(admin, "Murid Ali", "Ali")
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H"))
    clock.set_wib(TODAY, "16:00")
    ov = ks.overview("2026-11")
    assert next(x for x in ov["kelas"] if x["name"] == "Ali")["today"][0]["missing"]
    assert m.murid_id  # kelas tanpa murid tidak pernah ditandai (lihat di bawah)
    ks.update_murid(admin, m.murid_id, active=False)
    assert not next(x for x in ks.overview("2026-11")["kelas"] if x["name"] == "Ali")["today"][0]["missing"]


def test_absensi_detail_and_percentages(ks, repo, clock, admin, guru, kelas):
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H", Zaid="S", Fatimah="A"))
    clock.advance(days=1)
    ks.save_pertemuan(guru, KELAS, TODAY + timedelta(days=1), "S1", marks=marks(kelas, Ahmad="H", Zaid="H", Fatimah="I"))
    d = ks.absensi_detail(KELAS, "2026-11")
    assert d["totals"] == {"H": 3, "S": 1, "I": 1, "A": 1, "hadir_pct": 60.0}  # 3 ÷ (3+1+1), Sakit dikeluarkan
    assert [p["date"] for p in d["pertemuan"]] == ["2026-11-14", "2026-11-13"]
    assert d["pertemuan"][1]["H"] == 1 and d["pertemuan"][1]["filled"] == 3 and d["pertemuan"][1]["guru_name"] == guru.name
    by = {m["nama"]: m for m in d["murid"]}
    assert by["Ahmad"]["H"] == 2 and by["Ahmad"]["hadir_pct"] == 100.0 and by["Zaid"]["S"] == 1
    assert ks.absensi_detail(KELAS, "2026-10")["pertemuan"] == []
    assert ks.absensi_detail(KELAS, "2026-10")["totals"]["hadir_pct"] is None


def test_overview_counts_month_only(ks, repo, guru, kelas):
    ks.save_pertemuan(guru, KELAS, TODAY, "S1", marks=marks(kelas, Ahmad="H"))
    k = next(x for x in ks.overview("2026-11")["kelas"] if x["name"] == KELAS)
    assert k["pertemuan_count"] == 1 and k["absensi"]["H"] == 1
    k = next(x for x in ks.overview("2026-12")["kelas"] if x["name"] == KELAS)
    assert k["pertemuan_count"] == 0 and k["absensi"]["H"] == 0


def test_created_at_is_utc_aware(ks, admin):
    m = ks.add_murid(admin, "A", KELAS)
    assert m.created_at.tzinfo is not None and m.created_at.astimezone(UTC) == datetime(2026, 11, 13, 6, 20, tzinfo=UTC)
    assert isinstance(TODAY, date)
