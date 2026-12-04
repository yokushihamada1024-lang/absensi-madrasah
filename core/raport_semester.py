"""Raport semester: rangkuman raport bulanan final dalam satu semester (K76–K80).

- **Semester** diatur admin: nama + tanggal `dari`–`sampai`. Bulan semester = bulan kalender yang tersentuh rentang
  itu (raport bulanan dihitung per bulan penuh, jadi tanggal hanya menentukan bulan mana yang ikut). Dua semester
  aktif tidak boleh berbagi bulan.
- **Isi** dihitung dari snapshot raport bulanan **final** — tidak ada aturan nilai baru. Rata-rata semester =
  rata-rata nilai bulanan yang ada (ujian, ziyadah, murajaah terpisah, tanpa nilai gabungan); kehadiran dijumlah.
  Peringkat semester (kelas Tahfidz) = rumus overall bulanan atas rata-rata semester, level akhir sebagai penentu seri.
- **Finalisasi** oleh guru kelas, hanya bila semua bulan semester sudah final untuk murid itu. **Buka kembali** oleh
  guru kelas/admin dengan alasan (audit). Raport bulanan yang tercakup raport semester final tidak bisa dibuka kembali.
  Raport semester tidak mengubah level.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterable
from datetime import date
from decimal import Decimal

from core import audit
from core import dashboard as dash
from core.grades import as_float, label, predikat_of, round2
from core.models import AppError, Raport, RaportSemester, Semester, User
from core.repo.base import Repository
from core.tahfidz import MURAJAAH, ZIYADAH, format_takaran
from core.timeutil import Clock, format_date_id, period_label, period_of, to_iso, wib_date

MAX_BULAN = 12
SNAPSHOT_VERSION = 1


def bulan_semester(s: Semester) -> list[str]:
    """Semua periode YYYY-MM yang tersentuh rentang semester, urut."""
    out, y, m = [], s.dari.year, s.dari.month
    while (y, m) <= (s.sampai.year, s.sampai.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def semester_finals_covering(repo: Repository, period: str, murid_ids: Iterable[str]) -> list[tuple[Semester, str]]:
    """(semester, murid_id) untuk raport semester final yang mencakup bulan `period` — dipakai untuk menolak buka
    kembali raport bulanan yang sudah dirangkum."""
    ids = list(murid_ids)
    if not ids:
        return []
    sems = {s.semester_id: s for s in repo.semester.list() if period in bulan_semester(s)}
    if not sems:
        return []
    return [(sems[r.semester_id], r.murid_id) for r in repo.raport_semester.list(murid_ids=ids)
            if r.status == "final" and r.semester_id in sems]


def _avg(vals: list[float]) -> Decimal | None:
    return round2(sum(Decimal(str(v)) for v in vals) / len(vals)) if vals else None


def _nilai(v: Decimal | None) -> dict:
    return {"nilai": as_float(v), "predikat": predikat_of(v) if v is not None else None,
            "label": label(predikat_of(v)) if v is not None else ""}


def _hadir(parts: list[dict]) -> dict:
    tot = {k: sum(int(p.get(k) or 0) for p in parts) for k in ("H", "S", "I", "A")}
    pct = dash.hadir_pct(tot["H"], tot["I"], tot["A"])
    return {**tot, "pertemuan": sum(int(p.get("pertemuan") or 0) for p in parts),
            "penyebut": tot["H"] + tot["I"] + tot["A"], "pct": as_float(pct),
            "absen": sorted((a for p in parts for a in (p.get("absen") or [])), key=lambda a: a["date"])}


def _umum_rata(parts: list[dict]) -> list[dict]:
    """Rata-rata kolom predikat modul umum per bulan → per semester (urut kemunculan kolom)."""
    kolom: dict[str, dict] = {}
    for u in parts:
        for k in u.get("nilai") or []:
            c = kolom.setdefault(k["key"], {"key": k["key"], "label": k.get("label", k["key"]), "vals": []})
            if k.get("nilai") is not None:
                c["vals"].append(k["nilai"])
    out = []
    for c in kolom.values():
        v = _avg(c["vals"])
        out.append({"key": c["key"], "label": c["label"], "n": len(c["vals"]), **_nilai(v),
                    "predikat_label": label(predikat_of(v)) if v is not None else ""})
    return out


class SemesterService:
    def __init__(self, repo: Repository, clock: Clock, raport, lock_for: Callable) -> None:
        self.repo = repo
        self.clock = clock
        self.raport = raport  # RaportService: hak akses, kelas, nama guru
        self._lock_for = lock_for

    # -- pengaturan semester (admin) -------------------------------------------------------------------------

    @staticmethod
    def _out(s: Semester) -> dict:
        b = bulan_semester(s)
        return {"semester_id": s.semester_id, "nama": s.nama, "dari": s.dari.isoformat(), "sampai": s.sampai.isoformat(),
                "active": s.active, "bulan": b, "label": f"{s.nama} ({format_date_id(s.dari)} – "
                                                         f"{format_date_id(s.sampai)})",
                "bulan_label": f"{period_label(b[0])} – {period_label(b[-1])}"}

    def list_semester(self, include_inactive: bool = True) -> list[dict]:
        today = period_of(wib_date(self.clock()))
        return [{**self._out(s), "berjalan": bulan_semester(s)[0] <= today <= bulan_semester(s)[-1]}
                for s in self.repo.semester.list(include_inactive)]

    def _get(self, semester_id: str) -> Semester:
        s = self.repo.semester.get(semester_id)
        if s is None:
            raise AppError("SEMESTER_NOT_FOUND", "Semester tidak ditemukan.", 404)
        return s

    def _validate(self, s: Semester) -> None:
        if s.sampai < s.dari:
            raise AppError("VALIDATION_ERROR", "Tanggal selesai semester harus sesudah tanggal mulai.", 422)
        if len(bulan_semester(s)) > MAX_BULAN:
            raise AppError("VALIDATION_ERROR", f"Satu semester paling lama {MAX_BULAN} bulan.", 422)
        if not s.active:
            return
        mine = set(bulan_semester(s))
        for o in self.repo.semester.list(include_inactive=False):
            if o.semester_id != s.semester_id and mine & set(bulan_semester(o)):
                raise AppError("SEMESTER_OVERLAP", f"Bulannya bertabrakan dengan {o.nama}. Raport semester dihitung "
                               "per bulan penuh, jadi satu bulan hanya boleh masuk satu semester.", 409)

    def create(self, admin: User, nama: str, dari: date, sampai: date) -> dict:
        s = Semester(semester_id=str(uuid.uuid4()), nama=nama.strip(), dari=dari, sampai=sampai, active=True,
                     created_at=self.clock())
        with self._lock_for("semester|config"):
            self._validate(s)
            self.repo.semester.upsert(s)
        audit.record(self.repo, self.clock(), admin.user_id, "semester.create", "semester", s.semester_id, None,
                     self._out(s))
        return self._out(s)

    def update(self, admin: User, semester_id: str, nama: str, dari: date, sampai: date, active: bool) -> dict:
        with self._lock_for("semester|config"):
            old = self._get(semester_id)
            new = old.model_copy(update={"nama": nama.strip(), "dari": dari, "sampai": sampai, "active": active})
            finals = [r for r in self.repo.raport_semester.list(semester_id=semester_id) if r.status == "final"]
            if finals and (bulan_semester(new) != bulan_semester(old) or not active):
                raise AppError("SEMESTER_LOCKED", f"Sudah ada {len(finals)} raport semester final. Buka kembali dulu "
                               "sebelum mengubah bulan atau menonaktifkan semester ini.", 409)
            self._validate(new)
            self.repo.semester.upsert(new)
        audit.record(self.repo, self.clock(), admin.user_id, "semester.update", "semester", semester_id,
                     self._out(old), self._out(new))
        return self._out(new)

    # -- isi raport semester ---------------------------------------------------------------------------------

    def _monthly(self, murid_ids: list[str], months: list[str]) -> dict[str, dict[str, Raport]]:
        out: dict[str, dict[str, Raport]] = {}
        if not murid_ids:
            return out
        for r in self.repo.raport.list(murid_ids=murid_ids):
            if r.period in months and r.status == "final":
                out.setdefault(r.murid_id, {})[r.period] = r
        return out

    def _compose(self, s: Semester, kelas: str, m, finals: dict[str, Raport], catatan: str, guru: str,
                 tahfidz: bool) -> dict:
        months = bulan_semester(s)
        today = period_of(wib_date(self.clock()))
        snaps = {p: json.loads(r.snapshot_json) for p, r in finals.items() if r.snapshot_json}
        bulan, tf, um = [], [], []
        for p in months:
            d = snaps.get(p)
            row = {"period": p, "label": period_label(p),
                   "status": "final" if d else ("belum_berjalan" if p > today else "belum_final")}
            if d and d.get("jenis") != "umum":
                tf.append(d)
                row.update({"ujian": (d.get("ujian") or {}).get("nilai"), "ziyadah": d["ziyadah"]["nilai"],
                            "murajaah": d["murajaah"]["nilai"], "hadir_pct": d["kehadiran"].get("pct"),
                            "baris": d["ziyadah"].get("baris", 0), "jumlah": d["ziyadah"].get("jumlah", ""),
                            "level_awal": d["level"]["awal"], "level_akhir": d["level"]["akhir"],
                            "naik": d["level"]["naik"]})
                if d.get("umum"):
                    um.append(d["umum"])
            elif d:
                um.append(d)
                row.update({"hadir_pct": d["kehadiran"].get("pct")})
            bulan.append(row)
        kurang = [b["period"] for b in bulan if b["status"] != "final"]
        data: dict = {
            "v": SNAPSHOT_VERSION, "jenis": "tahfidz" if tahfidz else "umum",
            "madrasah": self.repo.settings.get().madrasah_name,
            "tahun_ajaran": self.repo.settings.get().tahun_ajaran,
            "semester": self._out(s), "kelas": kelas, "guru": guru,
            "murid": {"murid_id": m.murid_id, "nama": m.nama, "nis": m.nis},
            "bulan": bulan, "bulan_kurang": kurang, "catatan_guru": catatan,
        }
        if tahfidz:
            uj = _avg([d["ujian"]["nilai"] for d in tf if d.get("ujian") and d["ujian"].get("nilai") is not None])
            zi = _avg([d["ziyadah"]["nilai"] for d in tf if d["ziyadah"]["nilai"] is not None])
            mu = _avg([d["murajaah"]["nilai"] for d in tf if d["murajaah"]["nilai"] is not None])
            baris_z = sum(d["ziyadah"].get("baris", 0) for d in tf)
            baris_m = sum(d["murajaah"].get("baris", 0) for d in tf)
            hari = sum(d["ziyadah"].get("hari", d["ziyadah"].get("n", 0)) for d in tf)
            terakhir = next((d["ziyadah"] for d in reversed(tf) if d["ziyadah"].get("surat_terakhir")), {})
            data.update({
                "ujian": {**_nilai(uj), "n": sum(1 for d in tf if d.get("ujian"))},
                "ziyadah": {**_nilai(zi), "baris": baris_z, "jumlah": format_takaran(baris_z, ZIYADAH), "hari": hari,
                            "rata_baris": round(baris_z / hari, 1) if hari else None,
                            "surat_terakhir": terakhir.get("surat_terakhir", ""),
                            "setoran_terakhir": terakhir.get("setoran_terakhir", "")},
                "murajaah": {**_nilai(mu), "baris": baris_m, "jumlah": format_takaran(baris_m, MURAJAAH)},
                "kehadiran": _hadir([d["kehadiran"] for d in tf]),
                "level": {"awal": tf[0]["level"]["awal"] if tf else m.level,
                          "akhir": tf[-1]["level"]["akhir"] if tf else m.level,
                          "naik_bulan": [period_label(d["period"]) for d in tf if d["level"]["naik"]]},
            })
        if um:
            data["umum"] = {"kehadiran": _hadir([u["kehadiran"] for u in um]), "nilai": _umum_rata(um),
                            "pertemuan": sum(int(u.get("pertemuan") or 0) for u in um)}
        return data

    @staticmethod
    def _rank(datas: dict[str, dict]) -> None:
        """Peringkat semester (kelas Tahfidz): rumus overall bulanan atas rata-rata semester."""
        D = lambda v: None if v is None else Decimal(str(v))  # noqa: E731
        reks = []
        for mid, d in datas.items():
            h = d["kehadiran"]
            pct = D(h["pct"])
            r = dash.MuridRekap(murid_id=mid, nama=d["murid"]["nama"], nis="", level=d["level"]["akhir"],
                                hadir_pct=pct, ujian=D(d["ujian"]["nilai"]), ziyadah=D(d["ziyadah"]["nilai"]),
                                murajaah=D(d["murajaah"]["nilai"]))
            r.skor_sementara = dash.skor_sementara(r.ziyadah, r.murajaah, pct)
            if r.ujian is not None:
                r.overall, r.overall_mode = dash.skor_penuh(r.ujian, r.ziyadah, r.murajaah, pct), dash.PENUH
            reks.append(r)
        _, sementara = dash.rank_overall(reks)
        for r in reks:
            datas[r.murid_id]["peringkat"] = {"overall": r.peringkat, "overall_mode": r.overall_mode,
                                              "skor": as_float(r.overall), "sementara": sementara,
                                              "jumlah": len(reks)}

    def _entries(self, kelas: str, s: Semester) -> list[dict]:
        tahfidz = self.raport.dashboard.is_tahfidz(kelas)
        months = bulan_semester(s)
        aktif = sorted(self.repo.murid.list(kelas, include_inactive=False), key=lambda m: (m.nama.lower(), m.murid_id))
        ids = [m.murid_id for m in aktif]
        rows = {x.murid_id: x for x in self.repo.raport_semester.list(semester_id=s.semester_id, kelas=kelas)}
        rows.update({x.murid_id: x for x in self.repo.raport_semester.list(semester_id=s.semester_id, murid_ids=ids)})
        monthly = self._monthly(ids, months)
        guru = self.raport._guru_name(kelas)
        live = {m.murid_id: self._compose(s, kelas, m, monthly.get(m.murid_id, {}),
                                          rows[m.murid_id].catatan_guru if m.murid_id in rows else "", guru, tahfidz)
                for m in aktif}
        if tahfidz and live:
            self._rank(live)
        users = {u.user_id: u.name for u in self.repo.users.list()}
        out = []
        order = ids + sorted((mid for mid, x in rows.items() if mid not in live and x.status == "final"
                              and x.kelas == kelas),
                             key=lambda mid: json.loads(rows[mid].snapshot_json or "{}").get("murid", {}).get("nama", ""))
        for mid in order:
            row = rows.get(mid)
            final = row is not None and row.status == "final"
            data = json.loads(row.snapshot_json) if final and row.snapshot_json else live.get(mid)
            if data is None:
                continue
            out.append({"murid_id": mid, "nama": data["murid"]["nama"], "status": "final" if final else "draft",
                        "aktif": mid in live, "catatan_guru": data["catatan_guru"],
                        "bulan_kurang": data["bulan_kurang"],
                        "finalized_at": to_iso(row.finalized_at) if final and row.finalized_at else None,
                        "finalized_by": users.get(row.finalized_by, row.finalized_by) if final else "",
                        "data": data})
        return out

    def _check(self, actor: User, kelas: str, semester_id: str) -> Semester:
        self.raport._authorize(actor, kelas)
        self.raport._need_raport(kelas)
        s = self._get(semester_id)
        if not s.active:
            raise AppError("SEMESTER_NOT_FOUND", "Semester ini sudah dinonaktifkan admin.", 404)
        return s

    def kelas_raport(self, actor: User, kelas: str, semester_id: str) -> dict:
        s = self._check(actor, kelas, semester_id)
        items = self._entries(kelas, s)
        return {"kelas": kelas, "semester": self._out(s), "guru": self.raport._guru_name(kelas),
                "tahfidz": self.raport.dashboard.is_tahfidz(kelas),
                "counts": {"total": len(items), "final": sum(1 for x in items if x["status"] == "final"),
                           "draft": sum(1 for x in items if x["status"] == "draft"),
                           "siap": sum(1 for x in items if x["status"] == "draft" and not x["bulan_kurang"])},
                "murid": items}

    def entry(self, actor: User, kelas: str, semester_id: str, murid_id: str) -> dict:
        s = self._check(actor, kelas, semester_id)
        e = next((x for x in self._entries(kelas, s) if x["murid_id"] == murid_id), None)
        if e is None:
            raise AppError("RAPORT_NOT_FOUND", "Raport semester murid ini tidak ada di kelas tersebut.", 404)
        return e

    # -- catatan, finalisasi, buka kembali -------------------------------------------------------------------

    def set_catatan(self, actor: User, kelas: str, semester_id: str, murid_id: str, catatan: str) -> dict:
        from core.raport import MAX_CATATAN

        self.raport._guru_only(actor, "Catatan raport")
        s = self._check(actor, kelas, semester_id)
        catatan = catatan.strip()
        if len(catatan) > MAX_CATATAN:
            raise AppError("VALIDATION_ERROR", f"Catatan maksimal {MAX_CATATAN} karakter.", 422)
        self.raport._active_in(kelas, murid_id)
        with self._lock_for(f"semester|{s.semester_id}"):
            row = self.repo.raport_semester.get(s.semester_id, murid_id)
            if row is not None and row.status == "final":
                raise AppError("RAPORT_FINAL", "Raport semester ini sudah final. Buka kembali dulu untuk mengubah "
                               "catatan.", 409)
            new = (row.model_copy(update={"catatan_guru": catatan, "kelas": kelas}) if row else
                   RaportSemester(semester_id=s.semester_id, murid_id=murid_id, kelas=kelas, catatan_guru=catatan))
            self.repo.raport_semester.upsert_many([new])
        return {"murid_id": murid_id, "semester_id": s.semester_id, "catatan_guru": catatan, "status": "draft"}

    def finalize(self, actor: User, kelas: str, semester_id: str, murid_ids: list[str] | None = None) -> dict:
        self.raport._guru_only(actor, "Finalisasi raport")
        s = self._check(actor, kelas, semester_id)
        if murid_ids is not None:
            if not murid_ids or len(set(murid_ids)) != len(murid_ids):
                raise AppError("VALIDATION_ERROR", "Pilih murid yang akan difinalisasi (tanpa duplikat).", 422)
            for mid in murid_ids:
                self.raport._active_in(kelas, mid)
        now = self.clock()
        with self._lock_for(f"semester|{s.semester_id}"):
            items = {e["murid_id"]: e for e in self._entries(kelas, s) if e["aktif"]}
            if murid_ids is None:
                targets = [mid for mid, e in items.items() if e["status"] == "draft"]
                if not targets:
                    raise AppError("NOTHING_TO_FINALIZE", "Semua raport semester ini sudah final.", 409)
            else:
                done = [items[mid]["nama"] for mid in murid_ids if items[mid]["status"] == "final"]
                if done:
                    raise AppError("RAPORT_FINAL", f"Raport semester {', '.join(done)} sudah final.", 409)
                targets = list(murid_ids)
            kurang = {items[mid]["nama"]: items[mid]["bulan_kurang"] for mid in targets if items[mid]["bulan_kurang"]}
            if kurang:
                bulan = sorted({p for ps in kurang.values() for p in ps})
                raise AppError("BULAN_BELUM_FINAL",
                               f"Raport bulanan {', '.join(period_label(p) for p in bulan)} belum final untuk "
                               f"{', '.join(sorted(kurang))}. Raport semester dibuat dari raport bulanan yang sudah "
                               "final.", 409, periods=bulan)
            rows = [RaportSemester(semester_id=s.semester_id, murid_id=mid, kelas=kelas,
                                   catatan_guru=items[mid]["data"]["catatan_guru"], status="final", finalized_at=now,
                                   finalized_by=actor.user_id,
                                   snapshot_json=json.dumps(items[mid]["data"], ensure_ascii=False, sort_keys=True))
                    for mid in targets]
            self.repo.raport_semester.upsert_many(rows)
        for r in rows:
            audit.record(self.repo, now, actor.user_id, "raport_semester.finalize", "raport_semester",
                         f"{s.semester_id}/{r.murid_id}", {"status": "draft"}, {"status": "final"})
        return {"semester_id": s.semester_id, "final": [r.murid_id for r in rows], "counts": {"final": len(rows)}}

    def reopen(self, actor: User, kelas: str, semester_id: str, reason: str, murid_ids: list[str] | None = None) -> dict:
        self.raport._authorize(actor, kelas)
        s = self._get(semester_id)
        reason = reason.strip()
        if not reason:
            raise AppError("REASON_REQUIRED", "Alasan wajib diisi untuk membuka kembali raport.", 422)
        if len(reason) > 500:
            raise AppError("VALIDATION_ERROR", "Alasan terlalu panjang.", 422)
        now = self.clock()
        with self._lock_for(f"semester|{s.semester_id}"):
            finals = {r.murid_id: r for r in self.repo.raport_semester.list(semester_id=s.semester_id, kelas=kelas)
                      if r.status == "final"}
            if murid_ids is None:
                targets = list(finals.values())
            else:
                missing = [mid for mid in murid_ids if mid not in finals]
                if missing:
                    raise AppError("NOT_FINAL", "Raport semester murid itu belum final.", 409, murid_ids=missing)
                targets = [finals[mid] for mid in dict.fromkeys(murid_ids)]
            if not targets:
                raise AppError("NOT_FINAL", "Belum ada raport semester final di kelas ini.", 409)
            rows = [r.model_copy(update={"status": "draft"}) for r in targets]
            self.repo.raport_semester.upsert_many(rows)
        for r in rows:
            audit.record(self.repo, now, actor.user_id, "raport_semester.reopen", "raport_semester",
                         f"{s.semester_id}/{r.murid_id}", {"status": "final"}, {"status": "draft"}, reason)
        return {"semester_id": s.semester_id, "draft": [r.murid_id for r in rows]}

    # -- PDF ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _safe(x: str) -> str:
        return "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in x.replace(" ", "-")).strip("-") or "x"

    def pdf(self, actor: User, kelas: str, semester_id: str, murid_id: str) -> tuple[str, bytes]:
        from core.raport_semester_pdf import build_semester_bundle

        e = self.entry(actor, kelas, semester_id, murid_id)
        sem = self._safe(e["data"]["semester"]["nama"])
        return (f"raport-semester-{sem}-{self._safe(e['nama'])}-{murid_id[:6]}.pdf",
                build_semester_bundle([e], self.clock()))

    def pdf_semua(self, actor: User, kelas: str, semester_id: str) -> tuple[str, bytes]:
        from core.raport_semester_pdf import build_semester_bundle

        s = self._check(actor, kelas, semester_id)
        items = self._entries(kelas, s)
        if not items:
            raise AppError("RAPORT_NOT_FOUND", "Belum ada murid di kelas ini.", 404)
        return (f"raport-semester-{self._safe(s.nama)}-{self._safe(kelas)}-semua.pdf",
                build_semester_bundle(items, self.clock(), title=f"Raport semester {kelas} {s.nama}"))


__all__ = ["SemesterService", "bulan_semester", "semester_finals_covering"]
