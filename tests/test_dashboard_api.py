"""API dashboard pemantauan (guru & admin) di backend memory."""

from __future__ import annotations

from datetime import timedelta

from tests.conftest import TODAY
from tests.test_api import env, login  # noqa: F401  (fixture env)
from tests.test_kelas_api import KELAS, setup_kelas

YESTERDAY = TODAY - timedelta(days=1)
BASE = f"/api/kelas/{KELAS}"
ADMIN = f"/api/admin/kelas/{KELAS}"


def isi(client, h, ids, d, rows):
    body = {"absensi": [{"murid_id": ids[n], "status": st} for n, (st, _) in rows.items()],
            "setoran": [{"murid_id": ids[n], "takaran": {"baris": b}, "nilai_setoran": z, "nilai_murajaah": m}
                        for n, (st, v) in rows.items() if st == "H" for b, z, m in [v]]}
    r = client.put(f"{BASE}/pertemuan/{d}/S1", headers=h, json=body)
    assert r.status_code == 200, r.text


def test_dashboard_guru_dan_admin(env):
    client, repo, clock = env
    ha, hg, hb = login(client, "admin"), login(client, "gurua"), login(client, "gurub")
    _, ids = setup_kelas(client, ha, hg)
    isi(client, hg, ids, YESTERDAY, {"Ahmad": ("H", (2, "mumtaz", "jayyid")), "Zaid": ("H", (2, "jayyid", "jayyid"))})
    isi(client, hg, ids, TODAY, {"Ahmad": ("H", (3, "jayyid", "jayyid")), "Zaid": ("S", None)})

    d = client.get(f"{BASE}/dashboard", headers=hg).json()  # tanpa period → bulan ini
    assert d["period"] == "2026-11" and d["period_label"] == "November 2026" and d["tahfidz"]
    assert d["sementara"] and [m["nama"] for m in d["murid"]] == ["Ahmad", "Zaid"]
    a = d["murid"][0]
    assert a["level"] == 1 and a["ziyadah"] == {"nilai": 85.0, "predikat": "jayyid", "n": 2, "baris": 5}
    assert a["overall_mode"] == "sementara" and a["overall"] == 0.45 * 85 + 0.45 * 80 + 10
    assert d["ringkasan"]["murid"] == 2 and d["ringkasan"]["ujian_selesai"] == 0

    # Detail murid.
    p = client.get(f"{BASE}/murid/{ids['Ahmad']}/profil?period=2026-11", headers=hg).json()
    assert p["murid"]["nama"] == "Ahmad" and len(p["bulanan"]) == 6 and len(p["kalender"]) == 2
    assert p["items"][0]["eval"]["nilai_guru"] == "mumtaz" and p["level_riwayat"][0]["awal"] is True
    assert p["rekap"]["peringkat"] == 1 and p["ujian"]["riwayat"] == []

    # Admin: dashboard dan profil yang sama (baca), ringkasan + peringkat lintas kelas.
    assert client.get(f"{ADMIN}/dashboard?period=2026-11", headers=ha).json()["murid"] == d["murid"]
    assert client.get(f"{ADMIN}/murid/{ids['Ahmad']}/profil", headers=ha).json()["rekap"] == p["rekap"]
    ov = client.get("/api/admin/kelas/overview?period=2026-11", headers=ha).json()
    card = next(c for c in ov["kelas"] if c["name"] == KELAS)
    assert card["tahfidz"]["murid"] == 2 and card["tahfidz"]["ziyadah"]["predikat"] == "jayyid"
    assert ov["lintas"]["kelas_tahfidz"] == [KELAS] and ov["lintas"]["sementara"]
    assert ov["lintas"]["peringkat"]["overall"][0]["nama"] == "Ahmad"
    assert next(c for c in ov["kelas"] if c["name"] == "Utsman")["tahfidz"] is None

    # Akses & validasi.
    assert client.get(f"{BASE}/dashboard").status_code == 401
    for path in ("/dashboard", f"/murid/{ids['Ahmad']}/profil"):
        r = client.get(BASE + path, headers=hb)
        assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN_KELAS"
        assert client.get(BASE + path, headers=ha).status_code == 403  # admin pakai endpoint admin
        assert client.get(ADMIN + path, headers=hg).status_code == 403
    assert client.get(f"{BASE}/dashboard?period=2026-13", headers=hg).status_code == 422
    assert client.get(f"{BASE}/murid/tidak-ada/profil", headers=hg).status_code == 404
    r = client.get("/api/kelas/Utsman/dashboard", headers=hg)
    assert r.status_code == 403  # bukan guru kelas itu
    r = client.get("/api/admin/kelas/Utsman/dashboard", headers=ha)
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOT_TAHFIDZ"
