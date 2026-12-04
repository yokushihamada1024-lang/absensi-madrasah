"""API ujian akhir bulan (guru & admin) di backend memory."""

from __future__ import annotations

from tests.conftest import TODAY
from tests.test_api import env, login  # noqa: F401  (fixture env)
from tests.test_kelas_api import KELAS, setup_kelas

BASE = f"/api/kelas/{KELAS}/ujian"
ADMIN = f"/api/admin/kelas/{KELAS}/ujian"
SOAL = [{"surat": 78, "ayat": 1}, {"surat": 79, "ayat": 5}, {"surat": 80, "ayat": 10}, {"surat": 114, "ayat": 1}]
KLIK = [("salah", 1), ("salah", 1), ("tahu", 1), ("salah", 2), ("tahu", 2), ("tahu", 2), ("tahu", 2), ("salah", 3)]


def klik(pairs):
    return [{"soal": s, "jenis": j} for j, s in pairs]


def test_ujian_flow_guru_dan_admin(env):
    client, repo, clock = env
    ha, hg = login(client, "admin"), login(client, "gurua")
    _, ids = setup_kelas(client, ha, hg)
    aid = ids["Ahmad"]

    ov = client.get(BASE, headers=hg).json()
    assert ov["period"] == "2026-11" and ov["tahfidz"] and ov["counts"] == {"murid": 2, "final": 0, "berjalan": 0}
    assert [m["status"] for m in ov["murid"]] == ["belum", "belum"]

    r = client.post(BASE, headers=hg, json={"murid_id": aid, "soal": SOAL})
    assert r.status_code == 201, r.text
    u = r.json()
    uid = u["ujian_id"]
    assert u["status"] == "berjalan" and u["hasil"]["bobot"] == 25.0 and u["soal"][0]["label"] == "An-Naba' 1"

    r = client.put(f"{BASE}/{uid}", headers=hg, json={"klik": klik(KLIK[:3])})
    assert r.status_code == 200 and r.json()["hasil"]["nilai"] == 98.0
    # Undo klik terakhir = kirim urutan yang lebih pendek.
    assert client.put(f"{BASE}/{uid}", headers=hg, json={"klik": klik(KLIK[:2])}).json()["hasil"]["nilai"] == 99.0
    assert client.get(f"{BASE}/{uid}", headers=hg).json()["klik"] == klik(KLIK[:2])

    r = client.post(f"{BASE}/{uid}/finish", headers=hg, json={"klik": klik(KLIK)})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["nilai"], r.json()["predikat"]) == ("final", 72.5, "maqbul")
    assert client.post(f"{BASE}/{uid}/finish", headers=hg, json={}).json()["nilai"] == 72.5  # aman diulang
    r = client.put(f"{BASE}/{uid}", headers=hg, json={"klik": []})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EXAM_NOT_RUNNING"
    r = client.post(BASE, headers=hg, json={"murid_id": aid, "soal": SOAL})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EXAM_ALREADY_FINAL"
    assert r.json()["error"]["ujian_id"] == uid

    # Admin melihat daftar & detail, lalu membuka kembali dengan alasan.
    lst = client.get(ADMIN, headers=ha).json()
    row = next(m for m in lst["murid"] if m["murid_id"] == aid)
    assert (row["status"], row["nilai"], row["predikat"]) == ("final", 72.5, "maqbul") and lst["counts"]["final"] == 1
    assert lst["ujian"][0]["nama"] == "Ahmad" and lst["ujian"][0]["guru_name"]
    assert client.get(f"{ADMIN}/{uid}", headers=ha).json()["hasil"]["soal"][1]["hancur"] is True
    r = client.post(f"{ADMIN}/{uid}/reopen", headers=ha, json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "REASON_REQUIRED"
    r = client.post(f"{ADMIN}/{uid}/reopen", headers=ha, json={"reason": "Murid sakit saat ujian"})
    assert r.status_code == 200 and r.json()["status"] == "dibatalkan"
    lst = client.get(ADMIN, headers=ha).json()
    assert lst["counts"]["final"] == 0 and lst["ujian"][0]["status"] == "dibatalkan"
    log = client.get("/api/admin/audit", headers=ha).json()
    assert log[0]["action"] == "ujian.reopen" and log[0]["reason"] == "Murid sakit saat ujian"
    # Murid boleh diuji ulang; yang lama tetap ada.
    assert client.post(BASE, headers=hg, json={"murid_id": aid, "soal": SOAL[:2]}).status_code == 201
    assert len(client.get(ADMIN, headers=ha).json()["ujian"]) == 2


def test_ujian_akses_dan_validasi(env):
    client, repo, clock = env
    ha, hg, hb = login(client, "admin"), login(client, "gurua"), login(client, "gurub")
    _, ids = setup_kelas(client, ha, hg)
    aid = ids["Ahmad"]
    uid = client.post(BASE, headers=hg, json={"murid_id": aid, "soal": SOAL}).json()["ujian_id"]

    assert client.get(BASE).status_code == 401
    # Guru lain: ditolak di semua endpoint kelas ini.
    for method, path, body in (("get", BASE, None), ("post", BASE, {"murid_id": aid, "soal": SOAL}),
                               ("get", f"{BASE}/{uid}", None), ("put", f"{BASE}/{uid}", {"klik": []}),
                               ("post", f"{BASE}/{uid}/finish", {}), ("post", f"{BASE}/{uid}/cancel", {}),
                               ("post", f"{BASE}/{uid}/reopen", {"reason": "x"})):
        r = getattr(client, method)(path, headers=hb, **({"json": body} if body is not None else {}))
        assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN_KELAS", path
    # Admin tidak memakai endpoint guru; guru tidak memakai endpoint admin.
    assert client.get(BASE, headers=ha).status_code == 403
    assert client.get(ADMIN, headers=hg).status_code == 403
    assert client.post(f"{ADMIN}/{uid}/reopen", headers=hg, json={"reason": "x"}).status_code == 403

    # Validasi masukan.
    for body in ({"murid_id": aid, "soal": []}, {"murid_id": aid, "soal": [{"surat": 115, "ayat": 1}]},
                 {"murid_id": aid, "soal": [{"surat": 1, "ayat": 1}], "x": 1}):
        assert client.post(BASE, headers=hg, json=body).status_code == 422
    r = client.post(BASE, headers=hg, json={"murid_id": aid, "soal": [{"surat": 114, "ayat": 7}]})
    assert r.status_code == 422 and "hanya 6 ayat" in r.json()["error"]["message"]
    r = client.post(BASE, headers=hg, json={"murid_id": aid, "soal": SOAL})  # sudah berjalan
    assert r.status_code == 409 and r.json()["error"]["code"] == "EXAM_IN_PROGRESS"
    r = client.put(f"{BASE}/{uid}", headers=hg, json={"klik": [{"soal": 9, "jenis": "salah"}]})
    assert r.status_code == 422
    r = client.put(f"{BASE}/{uid}", headers=hg, json={"klik": [{"soal": 1, "jenis": "x"}]})
    assert r.status_code == 422
    r = client.put(f"{BASE}/{uid}", headers=hg, json={"klik": klik([("tahu", 1)] * 4)})  # tahu ke-4 pada soal hancur
    assert r.status_code == 422 and "hancur" in r.json()["error"]["message"]
    assert client.get(f"{BASE}/tidak-ada", headers=hg).status_code == 404
    assert client.get(f"/api/kelas/{KELAS}/ujian?period=2026-13", headers=hg).status_code == 422
    r = client.post(BASE, headers=hg, json={"murid_id": ids["Zaid"], "soal": SOAL, "period": "2026-12"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PERIOD_IN_FUTURE"
    assert client.post(f"{BASE}/{uid}/cancel", headers=hg, json={}).json()["status"] == "dibatalkan"
    assert TODAY.isoformat() == client.get(f"{BASE}/{uid}", headers=hg).json()["date"]
