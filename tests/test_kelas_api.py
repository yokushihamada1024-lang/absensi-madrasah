"""API kelas (guru & admin): alur lengkap tahap 1 di backend memory (dev server memakai backend yang sama)."""

from __future__ import annotations

from tests.conftest import TODAY
from tests.test_api import env, login, user_id  # noqa: F401  (fixture env)

KELAS = "Abu Bakar"  # sengaja ada spasi: nama kelas dipakai di path URL


def setup_kelas(client, ha, hg, guru_username="gurua"):
    gid = user_id(client, login(client, guru_username))
    assert client.put(f"/api/admin/kelas/{KELAS}/guru", headers=ha, json={"user_id": gid}).status_code == 200
    r = client.put(f"/api/admin/kelas/{KELAS}/jadwal/S1", headers=ha, json={"modul": "tahfidz"})
    assert r.status_code == 200 and r.json()["modul"] == "tahfidz" and r.json()["session_name"] == "Sesi 1"
    ids = {}
    for nama in ("Zaid", "Ahmad"):
        r = client.post("/api/admin/murid", headers=ha, json={"nama": nama, "kelas": KELAS})
        assert r.status_code == 201, r.text
        ids[nama] = r.json()["murid_id"]
    return gid, ids


def test_admin_to_guru_flow(env):
    client, repo, clock = env
    ha, hg = login(client, "admin"), login(client, "gurua")
    gid, ids = setup_kelas(client, ha, hg)

    mine = client.get("/api/kelas/mine", headers=hg).json()
    assert mine["today"] == TODAY.isoformat()
    assert mine["kelas"][0]["name"] == KELAS and mine["kelas"][0]["murid_count"] == 2
    assert mine["kelas"][0]["sessions"][0]["code"] == "S1"

    url = f"/api/kelas/{KELAS}/pertemuan/{TODAY}/S1"
    g = client.get(url, headers=hg).json()
    assert g["exists"] is False and g["mode"] == "setoran" and g["editable"] and g["total"] == 2
    assert [m["nama"] for m in g["murid"]] == ["Ahmad", "Zaid"] and all(m["status"] is None for m in g["murid"])

    r = client.put(url, headers=hg, json={"mode": "tajwid", "catatan_tajwid": "Idgham", "catatan_tahsin": "Makhraj",
                                          "absensi": [{"murid_id": ids["Ahmad"], "status": "H"},
                                                      {"murid_id": ids["Zaid"], "status": "S", "catatan": "demam"}]})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["exists"] and p["mode"] == "tajwid" and p["catatan_tajwid"] == "Idgham" and p["filled"] == 2
    assert {m["nama"]: (m["status"], m["catatan"]) for m in p["murid"]} == {"Ahmad": ("H", ""), "Zaid": ("S", "demam")}

    # Admin melihat hasilnya.
    ov = client.get("/api/admin/kelas/overview?period=2026-11", headers=ha).json()
    k = next(x for x in ov["kelas"] if x["name"] == KELAS)
    assert k["guru"]["user_id"] == gid and k["murid_count"] == 2 and k["absensi"]["H"] == 1 and k["absensi"]["S"] == 1
    assert k["jadwal"][0]["modul"] == "tahfidz" and ov["period_label"] == "November 2026"
    det = client.get(f"/api/admin/kelas/{KELAS}/absensi?period=2026-11", headers=ha).json()
    assert det["totals"]["H"] == 1 and det["pertemuan"][0]["session_name"] == "Sesi 1"
    assert {m["nama"] for m in det["murid"]} == {"Ahmad", "Zaid"}


def test_admin_correction_via_api(env):
    client, repo, clock = env
    ha, hg = login(client, "admin"), login(client, "gurua")
    _, ids = setup_kelas(client, ha, hg)
    url = f"/api/admin/kelas/{KELAS}/pertemuan/2026-10-01/S1"
    body = {"absensi": [{"murid_id": ids["Ahmad"], "status": "H"}]}
    r = client.put(url, headers=ha, json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"  # alasan wajib
    r = client.put(url, headers=ha, json={**body, "reason": "Dari buku absensi"})
    assert r.status_code == 200 and r.json()["filled"] == 1
    assert client.get(url, headers=ha).json()["murid"][0]["status"] == "H"
    log = client.get("/api/admin/audit", headers=ha).json()
    assert log[0]["action"] == "pertemuan.create" and log[0]["reason"] == "Dari buku absensi"
    # Guru sudah lewat H-7 untuk tanggal itu.
    r = client.put(f"/api/kelas/{KELAS}/pertemuan/2026-10-01/S1", headers=hg, json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "PERTEMUAN_LOCKED"


def test_access_control(env):
    client, repo, clock = env
    ha, hg, hb = login(client, "admin"), login(client, "gurua"), login(client, "gurub")
    setup_kelas(client, ha, hg)
    url = f"/api/kelas/{KELAS}/pertemuan/{TODAY}/S1"
    r = client.get(url, headers=hb)  # guru lain bukan guru kelas ini
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN_KELAS"
    assert client.put(url, headers=hb, json={}).status_code == 403
    assert client.get("/api/kelas/mine", headers=hb).json()["kelas"] == []
    assert client.get(url).status_code == 401
    assert client.get("/api/kelas/mine", headers=ha).status_code == 403  # admin memakai endpoint admin
    for method, path in (("get", "/api/admin/murid"), ("get", "/api/admin/kelas/overview"),
                         ("put", f"/api/admin/kelas/{KELAS}/guru"), ("post", "/api/admin/murid"),
                         ("get", f"/api/admin/kelas/{KELAS}/absensi")):
        assert getattr(client, method)(path, headers=hg, **({"json": {}} if method != "get" else {})).status_code == 403


def test_validation_and_errors(env):
    client, repo, clock = env
    ha, hg = login(client, "admin"), login(client, "gurua")
    _, ids = setup_kelas(client, ha, hg)
    url = f"/api/kelas/{KELAS}/pertemuan/{TODAY}/S1"
    bad = client.put(url, headers=hg, json={"absensi": [{"murid_id": ids["Ahmad"], "status": "X"}]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.put(url, headers=hg, json={"absensi": [], "x": 1}).status_code == 422  # field asing ditolak
    assert client.get(f"/api/kelas/{KELAS}/pertemuan/bukan-tanggal/S1", headers=hg).status_code == 422
    r = client.get(f"/api/kelas/{KELAS}/pertemuan/{TODAY}/S2", headers=hg)  # sesi tanpa jadwal modul
    assert r.status_code == 409 and r.json()["error"]["code"] == "JADWAL_NOT_SET"
    r = client.put(f"/api/kelas/{KELAS}/pertemuan/2026-11-20/S1", headers=hg, json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "DATE_IN_FUTURE"
    r = client.post("/api/admin/murid", headers=ha, json={"nama": "A", "kelas": KELAS, "level": 99})
    assert r.status_code == 422
    r = client.get("/api/admin/kelas/overview?period=2026-13", headers=ha)
    assert r.status_code == 422


def test_murid_endpoints(env):
    client, repo, clock = env
    ha = login(client, "admin")
    r = client.post("/api/admin/murid", headers=ha, json={"nama": "Ahmad", "kelas": "Umar", "nis": "7"})
    mid = r.json()["murid_id"]
    assert r.json()["level"] == 1 and r.json()["nis"] == "7"
    assert client.patch(f"/api/admin/murid/{mid}", headers=ha, json={"kelas": "Ali"}).json()["kelas"] == "Ali"
    r = client.post(f"/api/admin/murid/{mid}/level", headers=ha, json={"level": 4, "reason": "Pindahan dari madrasah lain"})
    assert r.status_code == 200 and r.json()["level"] == 4
    assert client.post(f"/api/admin/murid/{mid}/level", headers=ha, json={"level": 5}).status_code == 422
    assert [m["nama"] for m in client.get("/api/admin/murid?kelas=Ali", headers=ha).json()] == ["Ahmad"]
    client.patch(f"/api/admin/murid/{mid}", headers=ha, json={"active": False})
    assert client.get("/api/admin/murid?include_inactive=false", headers=ha).json() == []
    assert client.patch("/api/admin/murid/nope", headers=ha, json={"nama": "x"}).status_code == 404
    assert client.get("/api/admin/kelas/Tidak%20Ada/jadwal", headers=ha).status_code == 404
