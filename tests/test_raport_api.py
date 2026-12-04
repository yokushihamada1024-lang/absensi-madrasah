"""API raport bulanan (guru & admin) di backend memory: daftar, catatan, finalisasi, kunci, PDF/ZIP, buka kembali."""

from __future__ import annotations

import io
import zipfile
from datetime import timedelta

from tests.conftest import TODAY
from tests.test_api import env, login  # noqa: F401  (fixture env)
from tests.test_kelas_api import KELAS, setup_kelas

YESTERDAY = TODAY - timedelta(days=1)
BASE = f"/api/kelas/{KELAS}"
ADMIN = f"/api/admin/kelas/{KELAS}"
P = "2026-11"


def isi(client, h, ids, d, rows):
    body = {"absensi": [{"murid_id": ids[n], "status": st} for n, (st, _) in rows.items()],
            "setoran": [{"murid_id": ids[n], "takaran": {"baris": b}, "nilai_setoran": z, "nilai_murajaah": m}
                        for n, (st, v) in rows.items() if st == "H" for b, z, m in [v]]}
    return client.put(f"{BASE}/pertemuan/{d}/S1", headers=h, json=body)


def test_raport_alur_lengkap(env):
    client, repo, clock = env
    ha, hg, hb = login(client, "admin"), login(client, "gurua"), login(client, "gurub")
    _, ids = setup_kelas(client, ha, hg)
    assert isi(client, hg, ids, YESTERDAY, {"Ahmad": ("H", (2, "mumtaz", "jayyid")),
                                            "Zaid": ("H", (1, "jayyid", "maqbul"))}).status_code == 200
    u = client.post(f"{BASE}/ujian", headers=hg, json={"murid_id": ids["Ahmad"], "soal": [{"surat": 78, "ayat": 1}]})
    assert client.post(f"{BASE}/ujian/{u.json()['ujian_id']}/finish", headers=hg, json={}).status_code == 200

    lst = client.get(f"{BASE}/raport", headers=hg).json()  # tanpa period → bulan ini
    assert lst["period"] == P and lst["bulan_berjalan"] is True and lst["guru"] == "Guru A"
    assert lst["counts"] == {"total": 2, "final": 0, "draft": 2, "akan_naik": 1}
    row = {m["nama"]: m for m in lst["murid"]}
    assert row["Ahmad"]["naik"] and (row["Ahmad"]["level_awal"], row["Ahmad"]["level_akhir"]) == (1, 2)
    assert row["Zaid"]["data"]["kenaikan"]["gagal"] == ["murajaah"]  # PR Maqbul; ujian belum ada

    r = client.put(f"{BASE}/raport/{P}", headers=hg, json={"murid_id": ids["Ahmad"], "catatan": "  Lancar  "})
    assert r.status_code == 200 and r.json()["catatan_guru"] == "Lancar"
    assert client.put(f"{BASE}/raport/{P}", headers=hg, json={"murid_id": ids["Ahmad"],
                                                              "catatan": "x" * 2001}).status_code == 422

    r = client.get(f"{BASE}/raport/{P}/{ids['Ahmad']}/pdf", headers=hg)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:4] == b"%PDF"
    assert "attachment" in r.headers["content-disposition"] and "raport-2026-11-Ahmad" in r.headers["content-disposition"]

    # Finalisasi per murid, lalu data Ahmad terkunci bagi guru & admin.
    r = client.post(f"{BASE}/raport/{P}/finalize", headers=hg, json={"murid_ids": [ids["Ahmad"]]})
    assert r.status_code == 200 and r.json()["naik"] == [ids["Ahmad"]]
    assert client.get(f"/api/admin/murid?kelas={KELAS}", headers=ha).json()[0]["level"] == 2  # Ahmad (urut nama)
    r = isi(client, hg, ids, YESTERDAY, {"Ahmad": ("S", None)})
    assert r.status_code == 409 and r.json()["error"]["code"] == "RAPORT_FINAL"
    r = client.put(f"{ADMIN}/pertemuan/{YESTERDAY}/S1", headers=ha,
                   json={"absensi": [{"murid_id": ids["Ahmad"], "status": "A"}], "reason": "koreksi"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "RAPORT_FINAL"
    pv = client.get(f"{BASE}/pertemuan/{YESTERDAY}/S1", headers=hg).json()
    assert pv["raport_final"] == [ids["Ahmad"]] and pv["header_locked"] is True
    assert isi(client, hg, ids, YESTERDAY, {"Zaid": ("H", (2, "jayyid", "jayyid"))}).status_code == 200

    # Sisanya sekelas.
    r = client.post(f"{BASE}/raport/{P}/finalize", headers=hg, json={})
    assert r.status_code == 200 and r.json()["final"] == [ids["Zaid"]]
    r = client.post(f"{BASE}/raport/{P}/finalize", headers=hg, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOTHING_TO_FINALIZE"

    # Admin: status semua kelas, daftar, ZIP, PDF.
    st = client.get(f"/api/admin/raport?period={P}", headers=ha).json()
    k = next(x for x in st["kelas"] if x["kelas"] == KELAS)
    assert (k["murid"], k["final"], k["draft"], k["naik"], k["status"]) == (2, 2, 0, 1, "final")
    assert client.get(f"{ADMIN}/raport?period={P}", headers=ha).json()["counts"]["final"] == 2
    r = client.get(f"{ADMIN}/raport/{P}/zip", headers=ha)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 2
    assert client.get(f"{ADMIN}/raport/{P}/{ids['Zaid']}/pdf", headers=ha).content[:4] == b"%PDF"
    assert client.get(f"{BASE}/raport/{P}/zip", headers=hg).status_code == 200
    for url, h in ((f"{ADMIN}/raport/{P}/pdf", ha), (f"{BASE}/raport/{P}/pdf", hg)):
        r = client.get(url, headers=h)
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:4] == b"%PDF"

    # Buka kembali oleh admin: alasan wajib, level kembali.
    r = client.post(f"{ADMIN}/raport/{P}/reopen", headers=ha, json={"murid_ids": [ids["Ahmad"]]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "REASON_REQUIRED"
    r = client.post(f"{ADMIN}/raport/{P}/reopen", headers=ha, json={"murid_ids": [ids["Ahmad"]], "reason": "Koreksi"})
    assert r.status_code == 200 and r.json()["level_dikembalikan"] == [ids["Ahmad"]]
    assert client.get(f"/api/admin/murid?kelas={KELAS}", headers=ha).json()[0]["level"] == 1
    assert isi(client, hg, ids, YESTERDAY, {"Ahmad": ("S", None)}).status_code == 200
    # Guru kelas membuka kembali sisanya.
    r = client.post(f"{BASE}/raport/{P}/reopen", headers=hg, json={"reason": "Revisi"})
    assert r.status_code == 200 and r.json()["draft"] == [ids["Zaid"]]
    log = client.get("/api/admin/audit", headers=ha).json()
    assert any(e["action"] == "raport.reopen" and e["reason"] == "Koreksi" for e in log)

    # Akses & validasi.
    assert client.get(f"{BASE}/raport", headers=hb).status_code == 403
    assert client.post(f"{BASE}/raport/{P}/finalize", headers=hb, json={}).status_code == 403
    assert client.get(f"{BASE}/raport", headers=ha).status_code == 403  # admin memakai endpoint admin
    assert client.post(f"{ADMIN}/raport/{P}/reopen", headers=hg, json={"reason": "x"}).status_code == 403
    assert client.get(f"/api/admin/raport", headers=hg).status_code == 403
    assert client.get(f"{BASE}/raport?period=2026-13", headers=hg).status_code == 422
    r = client.get(f"{BASE}/raport?period=2026-12", headers=hg)
    assert r.status_code == 422 and r.json()["error"]["code"] == "PERIOD_IN_FUTURE"
    assert client.post(f"{BASE}/raport/{P}/finalize", headers=hg, json={"x": 1}).status_code == 422
    assert client.get(f"{BASE}/raport/{P}/tidak-ada/pdf", headers=hg).status_code == 404


def test_raport_semester_api(env):
    client, repo, clock = env
    ha, hg, hb = login(client, "admin"), login(client, "gurua"), login(client, "gurub")
    _, ids = setup_kelas(client, ha, hg)
    assert isi(client, hg, ids, YESTERDAY, {"Ahmad": ("H", (2, "mumtaz", "jayyid")),
                                            "Zaid": ("H", (1, "jayyid", "maqbul"))}).status_code == 200
    # admin mengatur semester; guru tidak bisa
    body = {"nama": "Ganjil", "dari": "2026-10-15", "sampai": "2026-11-30"}
    assert client.post("/api/admin/semester", headers=hg, json=body).status_code in (401, 403)
    sem = client.post("/api/admin/semester", headers=ha, json=body).json()
    assert sem["bulan"] == ["2026-10", "2026-11"]
    r = client.post("/api/admin/semester", headers=ha, json={**body, "nama": "Tabrakan"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "SEMESTER_OVERLAP"
    sid = sem["semester_id"]

    assert [s["nama"] for s in client.get(f"{BASE}/semester", headers=hg).json()["semester"]] == ["Ganjil"]
    assert client.get(f"{BASE}/semester", headers=hb).status_code == 403  # bukan guru kelas ini
    d = client.get(f"{BASE}/semester/{sid}", headers=hg).json()
    assert d["counts"] == {"total": 2, "final": 0, "draft": 2, "siap": 0}
    r = client.post(f"{BASE}/semester/{sid}/finalize", headers=hg, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "BULAN_BELUM_FINAL"

    for p in ("2026-10", P):
        assert client.post(f"{BASE}/raport/{p}/finalize", headers=hg, json={}).status_code == 200
    assert client.put(f"{BASE}/semester/{sid}", headers=hg, json={"murid_id": ids["Ahmad"], "catatan": "Baik"}).status_code == 200
    assert client.post(f"{BASE}/semester/{sid}/finalize", headers=hg, json={}).json()["counts"]["final"] == 2
    for url, h in ((f"{BASE}/semester/{sid}/pdf", hg), (f"{ADMIN}/semester/{sid}/pdf", ha),
                   (f"{ADMIN}/semester/{sid}/{ids['Ahmad']}/pdf", ha)):
        r = client.get(url, headers=h)
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
    r = client.post(f"{ADMIN}/raport/{P}/reopen", headers=ha, json={"reason": "x"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "SEMESTER_FINAL"
    assert client.post(f"{ADMIN}/semester/{sid}/reopen", headers=ha, json={"reason": "koreksi"}).json()["draft"]
    assert client.post(f"{ADMIN}/raport/{P}/reopen", headers=ha, json={"reason": "x"}).status_code == 200
