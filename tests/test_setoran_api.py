"""API isian Tahfidz harian (guru & admin) di backend memory."""

from __future__ import annotations

from datetime import timedelta

from tests.conftest import TODAY
from tests.test_api import env, login  # noqa: F401  (fixture env)
from tests.test_kelas_api import KELAS, setup_kelas

YESTERDAY = TODAY - timedelta(days=1)


def url(d, admin=False):
    return f"/api/{'admin/' if admin else ''}kelas/{KELAS}/pertemuan/{d}/S1"


def test_setoran_flow(env):
    client, repo, clock = env
    ha, hg = login(client, "admin"), login(client, "gurua")
    _, ids = setup_kelas(client, ha, hg)
    aid = ids["Ahmad"]
    body = {"absensi": [{"murid_id": aid, "status": "H"}],
            "setoran": [{"murid_id": aid, "jenis": "ziyadah", "dari_surat": 78, "dari_ayat": 1, "sampai_surat": 78,
                         "sampai_ayat": 3, "takaran": {"baris": 0}, "nilai_setoran": "jayyid",
                         "pr_next": ["An-Naba' 1–20"], "catatan": "lancar"}]}
    r = client.put(url(YESTERDAY), headers=hg, json=body)
    assert r.status_code == 200, r.text
    m = next(x for x in r.json()["murid"] if x["murid_id"] == aid)
    s = m["setoran"]
    assert s["eval"]["status"] == "menunggu" and s["catatan_setoran"] == "lancar" and s["pr_next"][0] == "An-Naba' 1–20"
    assert s["target"] == {"minimal": 1, "kurang_kemarin": 0, "target": 1, "kurang_dari": None}

    g = client.get(url(TODAY), headers=hg).json()
    s = next(x for x in g["murid"] if x["murid_id"] == aid)["setoran"]
    assert s["target"] == {"minimal": 1, "kurang_kemarin": 1, "target": 2, "kurang_dari": YESTERDAY.isoformat()}
    assert [p["isi"] for p in s["pr_due"]] == ["An-Naba' 1–20"]
    pr_id = s["pr_due"][0]["pr_id"]

    body = {"absensi": [{"murid_id": aid, "status": "H"}],
            "setoran": [{"murid_id": aid, "takaran": {"lembar": 1, "halaman": 1, "baris": 4}, "nilai_setoran": "mumtaz",
                         "nilai_murajaah": "jayyid", "pr_setor": [{"pr_id": pr_id, "takaran": {"halaman": 1}}]}]}
    r = client.put(url(TODAY), headers=hg, json=body)
    assert r.status_code == 200, r.text
    s = next(x for x in r.json()["murid"] if x["murid_id"] == aid)["setoran"]
    assert s["baris"] == 49 and s["takaran"] == {"juz": 0, "lembar": 1, "halaman": 1, "baris": 4}
    assert s["pr_due"][0]["baris"] == 15

    d = client.get(f"/api/kelas/{KELAS}/murid/{aid}?period=2026-11", headers=hg).json()
    assert d["murid"]["nama"] == "Ahmad" and d["period_label"] == "November 2026"
    assert d["items"][0]["eval"]["alasan"] == "Maqbul otomatis (kurang 1 baris), dikonversi jadi Mumtaz 13/11"
    assert d["ringkasan"]["ziyadah"]["nilai"] == 90.0 and d["ringkasan"]["murajaah"]["nilai"] == 80.0
    lst = client.get(f"/api/kelas/{KELAS}/murid", headers=hg).json()
    assert [x["nama"] for x in lst] == ["Ahmad", "Zaid"]

    # Mode tajwid ditolak selama ada setoran.
    r = client.put(url(TODAY), headers=hg, json={"mode": "tajwid"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "SETORAN_EXISTS"


def test_setoran_validation_and_access(env):
    client, repo, clock = env
    ha, hg, hb = login(client, "admin"), login(client, "gurua"), login(client, "gurub")
    _, ids = setup_kelas(client, ha, hg)
    aid = ids["Ahmad"]
    mk = [{"murid_id": aid, "status": "H"}]
    for st, code in (({"murid_id": aid, "takaran": {"baris": 15}}, "VALIDATION_ERROR"),
                     ({"murid_id": aid, "nilai_setoran": "baik"}, "VALIDATION_ERROR"),
                     ({"murid_id": aid, "takaran": {"x": 1}}, "VALIDATION_ERROR"),
                     ({"murid_id": aid, "dari_surat": 115}, "VALIDATION_ERROR"),
                     ({"murid_id": aid, "pr_setor": [{"pr_id": "nope", "takaran": None}]}, "PR_TIDAK_BERLAKU")):
        r = client.put(url(TODAY), headers=hg, json={"absensi": mk, "setoran": [st]})
        assert r.json()["error"]["code"] == code, (st, r.text)
    r = client.put(url(TODAY), headers=hg, json={"setoran": [{"murid_id": aid}]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "MURID_TIDAK_HADIR"
    r = client.put(url(TODAY), headers=hb, json={"absensi": mk, "setoran": [{"murid_id": aid}]})
    assert r.status_code == 403
    assert client.get(f"/api/kelas/{KELAS}/murid", headers=hb).status_code == 403
    assert client.get(f"/api/kelas/{KELAS}/murid/{aid}?period=2026-13", headers=hg).status_code == 422

    old = TODAY - timedelta(days=10)
    body = {"absensi": mk, "setoran": [{"murid_id": aid, "takaran": {"baris": 2}, "nilai_setoran": "jayyid"}]}
    assert client.put(url(old), headers=hg, json=body).json()["error"]["code"] == "PERTEMUAN_LOCKED"
    r = client.put(url(old, admin=True), headers=ha, json={**body, "reason": "Salin dari buku setoran"})
    assert r.status_code == 200, r.text
    assert next(x for x in r.json()["murid"] if x["murid_id"] == aid)["setoran"]["baris"] == 2
    log = client.get("/api/admin/audit", headers=ha).json()
    assert log[0]["reason"] == "Salin dari buku setoran"
    d = client.get(f"/api/admin/kelas/{KELAS}/murid/{aid}?period=2026-11", headers=ha).json()
    assert d["items"][0]["jumlah"] == "2 baris"
