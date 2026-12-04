"""API modul umum (tahap 6): template (admin), jadwal dengan template, isian guru, dashboard & raport kelas umum."""

from __future__ import annotations

from datetime import timedelta

from tests.conftest import TODAY
from tests.test_api import env, login, user_id  # noqa: F401  (fixture env)

KELAS = "Abu Bakar"
BASE = f"/api/kelas/{KELAS}"
ADMIN = f"/api/admin/kelas/{KELAS}"
P = "2026-11"
YESTERDAY = TODAY - timedelta(days=1)

FIELDS = [
    {"label": "Materi", "tipe": "teks", "scope": "kelas", "wajib": True},
    {"label": "Hafalan doa", "tipe": "predikat", "wajib": True},
    {"label": "Sikap", "tipe": "pilihan", "opsi": ["Baik", "Cukup"]},
    {"label": "Skor", "tipe": "angka", "min": 0, "max": 100},
]


def setup(client, ha):
    gid = user_id(client, login(client, "gurua"))
    assert client.put(f"/api/admin/kelas/{KELAS}/guru", headers=ha, json={"user_id": gid}).status_code == 200
    r = client.post("/api/admin/template", headers=ha, json={"nama": "Fiqih", "fields": FIELDS})
    assert r.status_code == 201, r.text
    t = r.json()
    r = client.put(f"/api/admin/kelas/{KELAS}/jadwal/S2", headers=ha,
                   json={"modul": "template", "template_id": t["template_id"]})
    assert r.status_code == 200 and r.json()["template_id"] == t["template_id"], r.text
    ids = {}
    for nama in ("Zaid", "Ahmad"):
        ids[nama] = client.post("/api/admin/murid", headers=ha, json={"nama": nama, "kelas": KELAS}).json()["murid_id"]
    return t, ids, {f["label"]: f["key"] for f in t["fields"]}


def test_template_crud_via_api(env):
    client, repo, clock = env
    ha, hg = login(client, "admin"), login(client, "gurua")
    r = client.post("/api/admin/template", headers=ha, json={"nama": "Fiqih", "fields": FIELDS})
    assert r.status_code == 201
    t = r.json()
    assert t["version"] == 1 and [f["key"] for f in t["fields"]] == ["k1", "k2", "k3", "k4"]
    tid = t["template_id"]
    # nama sama → 409; kolom salah → 422 dengan pesan
    assert client.post("/api/admin/template", headers=ha, json={"nama": "fiqih", "fields": FIELDS}).status_code == 409
    r = client.post("/api/admin/template", headers=ha, json={"nama": "X", "fields": [{"label": "A", "tipe": "pilihan",
                                                                                        "opsi": ["satu"]}]})
    assert r.status_code == 422 and "pilihan" in r.json()["error"]["message"]
    assert client.post("/api/admin/template", headers=ha, json={"nama": "X", "fields": []}).status_code == 422
    assert client.post("/api/admin/template", headers=ha, json={"nama": "X", "fields": [
        {"label": "A", "tipe": "teks", "aneh": 1}]}).status_code == 422  # field asing ditolak

    r = client.put(f"/api/admin/template/{tid}", headers=ha,
                   json={"nama": "Fiqih", "fields": t["fields"] + [{"label": "Catatan", "tipe": "teks"}]})
    assert r.status_code == 200 and r.json()["version"] == 2 and r.json()["versions"] == [1, 2]
    assert len(client.get(f"/api/admin/template/{tid}?version=1", headers=ha).json()["fields"]) == 4
    assert client.get(f"/api/admin/template/{tid}?version=9", headers=ha).status_code == 404
    assert client.get("/api/admin/template/nope", headers=ha).status_code == 404
    off = client.put(f"/api/admin/template/{tid}/active", headers=ha, json={"active": False})
    assert off.status_code == 200 and off.json()["active"] is False
    assert client.get("/api/admin/template?include_inactive=false", headers=ha).json() == []
    assert len(client.get("/api/admin/template", headers=ha).json()) == 1
    # hanya admin
    assert client.get("/api/admin/template", headers=hg).status_code == 403
    assert client.post("/api/admin/template", headers=hg, json={"nama": "Z", "fields": FIELDS}).status_code == 403
    assert client.get("/api/admin/template").status_code == 401
    # jadwal dengan template nonaktif ditolak
    r = client.put(f"/api/admin/kelas/{KELAS}/jadwal/S2", headers=ha, json={"modul": "template", "template_id": tid})
    assert r.status_code == 409 and r.json()["error"]["code"] == "TEMPLATE_INACTIVE"


def test_guru_mengisi_modul_umum(env):
    client, repo, clock = env
    ha, hg, hb = login(client, "admin"), login(client, "gurua"), login(client, "gurub")
    t, ids, k = setup(client, ha)
    url = f"{BASE}/pertemuan/{YESTERDAY}/S2"
    g = client.get(url, headers=hg).json()
    assert g["modul"] == "template" and g["mode"] == "umum" and g["umum"]["template"]["nama"] == "Fiqih"
    assert [f["label"] for f in g["umum"]["template"]["fields"]] == ["Materi", "Hafalan doa", "Sikap", "Skor"]
    assert all(m["isian"] is None for m in g["murid"])

    body = {"absensi": [{"murid_id": ids["Ahmad"], "status": "H"}, {"murid_id": ids["Zaid"], "status": "H"}],
            "kelas_values": {k["Materi"]: "Wudhu"},
            "isian": [{"murid_id": ids["Ahmad"], "values": {k["Hafalan doa"]: "mumtaz", k["Skor"]: "88,5"}}]}
    r = client.put(url, headers=hg, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    ahmad = next(m for m in out["murid"] if m["nama"] == "Ahmad")
    assert ahmad["isian"] == {k["Hafalan doa"]: "mumtaz", k["Skor"]: 88.5}
    assert out["umum"]["kelas_values"] == {k["Materi"]: "Wudhu"} and out["umum"]["template"]["bound"]

    # validasi di server: wajib, tipe, pilihan, kunci asing
    bad = lambda v: client.put(url, headers=hg, json={"isian": [{"murid_id": ids["Zaid"], "values": v}]})  # noqa: E731
    for v, frag in (({k["Skor"]: 5}, "Kolom wajib"), ({k["Hafalan doa"]: "oke"}, "Mumtaz"),
                    ({k["Hafalan doa"]: "rasib", k["Skor"]: "x"}, "angka"),
                    ({k["Hafalan doa"]: "rasib", k["Sikap"]: "Buruk"}, "pilih salah satu"),
                    ({k["Hafalan doa"]: "rasib", "k77": 1}, "tidak ada di template")):
        r = bad(v)
        assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR", (v, r.text)
        assert frag in r.json()["error"]["message"]
    assert client.put(url, headers=hg, json={"kelas_values": {}}).status_code == 200  # kosongkan kolom kelas
    assert client.put(url, headers=hg, json={"isian": [{"murid_id": ids["Zaid"], "values": {"a": [1]}}]}
                      ).status_code == 422  # tipe nilai tidak didukung

    # akses & batas
    assert client.get(url, headers=hb).status_code == 403
    assert client.put(url, headers=hb, json=body).status_code == 403
    r = client.put(f"{BASE}/pertemuan/2026-10-01/S2", headers=hg, json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "PERTEMUAN_LOCKED"
    r = client.put(f"{ADMIN}/pertemuan/2026-10-01/S2", headers=ha, json=body)
    assert r.status_code == 422  # alasan wajib
    r = client.put(f"{ADMIN}/pertemuan/2026-10-01/S2", headers=ha, json={**body, "reason": "Dari buku"})
    assert r.status_code == 200 and r.json()["umum"]["kelas_values"]


def test_dashboard_dan_raport_kelas_umum_via_api(env):
    client, repo, clock = env
    ha, hg = login(client, "admin"), login(client, "gurua")
    t, ids, k = setup(client, ha)
    for d, nilai in ((YESTERDAY - timedelta(days=1), "mumtaz"), (YESTERDAY, "maqbul")):
        body = {"absensi": [{"murid_id": ids["Ahmad"], "status": "H"}],
                "kelas_values": {k["Materi"]: f"Materi {d}"},
                "isian": [{"murid_id": ids["Ahmad"], "values": {k["Hafalan doa"]: nilai}}]}
        assert client.put(f"{BASE}/pertemuan/{d}/S2", headers=hg, json=body).status_code == 200

    dash = client.get(f"{BASE}/dashboard", headers=hg).json()
    assert dash["tahfidz"] is False and dash["umum"]["pertemuan"] == 2
    row = next(r for r in dash["umum"]["baris"] if r["nama"] == "Ahmad")
    assert row["nilai"][k["Hafalan doa"]]["nilai"] == 80.0 and row["nilai"][k["Hafalan doa"]]["predikat"] == "jayyid"
    assert client.get(f"/api/admin/kelas/{KELAS}/dashboard", headers=ha).json()["umum"]["murid"] == 2
    assert client.get(f"/api/kelas/{KELAS}/dashboard", headers=login(client, "gurub")).status_code == 403
    ov = client.get(f"/api/admin/kelas/overview?period={P}", headers=ha).json()
    card = next(x for x in ov["kelas"] if x["name"] == KELAS)
    assert card["umum"]["pertemuan"] == 2 and card["tahfidz"] is None and ov["lintas"]["kelas_tahfidz"] == []

    lst = client.get(f"{BASE}/raport", headers=hg).json()
    assert lst["counts"]["total"] == 2
    e = next(m for m in lst["murid"] if m["nama"] == "Ahmad")
    assert e["data"]["jenis"] == "umum" and e["data"]["nilai"][0]["nilai"] == 80.0
    r = client.get(f"{BASE}/raport/{P}/{ids['Ahmad']}/pdf", headers=hg)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    r = client.get(f"{ADMIN}/raport/{P}/zip", headers=ha)
    assert r.status_code == 200 and r.content[:2] == b"PK"
    r = client.post(f"{BASE}/raport/{P}/finalize", headers=hg, json={})
    assert r.status_code == 200 and r.json()["counts"] == {"final": 2, "naik": 0}
    r = client.put(f"{BASE}/pertemuan/{YESTERDAY}/S2", headers=hg,
                   json={"isian": [{"murid_id": ids["Ahmad"], "values": {k["Hafalan doa"]: "rasib"}}]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "RAPORT_FINAL"
    st = client.get(f"/api/admin/raport?period={P}", headers=ha).json()
    assert [(x["kelas"], x["status"]) for x in st["kelas"]] == [(KELAS, "final")]
    r = client.post(f"{ADMIN}/raport/{P}/reopen", headers=ha, json={"reason": "koreksi"})
    assert r.status_code == 200
    assert client.get("/api/admin/murid", headers=ha).json()[0]["level"] == 1  # level Tahfidz tidak tersentuh
