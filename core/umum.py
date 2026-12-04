"""Isian modul umum (tahap 6): menyimpan isian kolom template per pertemuan & per murid, dan merekapnya per bulan
untuk dashboard (kelas non-tahfidz) serta raport.

- Isian per murid = tabel `isian_umum` (hanya murid berstatus Hadir); isian per kelas = `pertemuan.kelas_values_json`.
- Versi template: pertemuan terikat ke (template_id, versi) pada **isian pertama** yang disimpan, lalu beku. Sebelum
  itu pertemuan mengikuti template yang kini dipasang di jadwal (versi terbaru). Isian lama tidak pernah berubah
  walau template diubah.
- Kolom bertipe `predikat` dirata-rata dengan bobot 90/80/70/50 (`core/grades.py`) per murid; kolom predikat per
  kelas dirata-rata per bulan. Tidak ada peringkat (kelas non-tahfidz tidak ikut peringkat lintas kelas).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from core.grades import as_float, label as predikat_label, mean_predikat, predikat_of, round2
from core.models import AppError, IsianUmum, JadwalModul, Pertemuan
from core.repo.base import PertemuanFilter, Repository
from core.template import (
    TemplateService,
    clean_values,
    display_value,
    dump_values,
    field_out,
    parse_fields,
    parse_values,
    values_blank,
)
from core.timeutil import period_bounds


@dataclass
class IsianInput:
    """Keadaan lengkap isian kolom per murid (bukan tambalan). `values` kosong = kosongkan isian murid itu."""

    murid_id: str
    values: dict = field(default_factory=dict)


@dataclass
class Resolved:
    """Template yang berlaku untuk satu pertemuan."""

    template_id: str
    version: int
    nama: str
    fields: list[dict]
    bound: bool  # sudah terikat ke pertemuan (ada isian) → versi beku
    active: bool


@dataclass
class UmumPlan:
    pertemuan_id: str
    rows: list[IsianUmum] = field(default_factory=list)
    before: dict[str, dict] = field(default_factory=dict)  # murid_id → isian lama
    after: dict[str, dict] = field(default_factory=dict)
    kelas_before: dict | None = None
    kelas_after: dict | None = None  # None = kolom kelas tidak berubah
    bind: tuple[str, int] | None = None  # (template_id, versi) yang diikat ke pertemuan

    @property
    def murid_ids(self) -> list[str]:
        return [r.murid_id for r in self.rows]

    @property
    def changed(self) -> bool:
        return bool(self.rows) or self.kelas_after is not None

    def pertemuan_update(self, p: Pertemuan) -> dict:
        upd: dict = {}
        if self.kelas_after is not None:
            upd["kelas_values_json"] = dump_values(self.kelas_after)
        if self.bind and (p.template_id, p.template_version) != (self.bind[0], self.bind[1]):
            upd["template_id"], upd["template_version"] = self.bind
        return upd


def hadir_pct(h: int, i: int, a: int) -> Decimal | None:
    """Persen hadir = H ÷ (H + I + A); sakit dikeluarkan dari penyebut (sama dengan Tahfidz)."""
    denom = h + i + a
    return round2(Decimal(h) * 100 / denom) if denom else None


def _nilai(vals: list[str]) -> dict:
    m = mean_predikat(vals)
    return {"nilai": as_float(m), "predikat": predikat_of(m) if m is not None else None,
            "predikat_label": predikat_label(predikat_of(m)) if m is not None else "", "n": len(vals)}


class UmumStore:
    def __init__(self, repo: Repository, templates: TemplateService) -> None:
        self.repo = repo
        self.templates = templates

    # -- template yang berlaku -----------------------------------------------------------------------

    def resolve(self, p: Pertemuan | None, jadwal: JadwalModul | None) -> tuple[Resolved | None, str]:
        """Template untuk pertemuan ini + alasan bila tidak ada. Terikat (ada isian) → versi itu; selain itu →
        versi terbaru template yang kini dipasang di jadwal."""
        if p is not None and p.template_version is not None and p.template_id:
            t = self.templates.find(p.template_id, p.template_version)
            if t is not None:
                latest = self.templates.find(p.template_id)
                return Resolved(t.template_id, t.version, t.nama, parse_fields(t.fields_json), True,
                                bool(latest and latest.active)), ""
        tid = jadwal.template_id if jadwal is not None and jadwal.active else None
        if not tid:
            return None, "Admin belum memasang template untuk sesi ini (absensi saja)."
        t = self.templates.find(tid)
        if t is None:
            return None, "Template yang dipasang tidak ditemukan."
        if not t.active:
            return None, f"Template '{t.nama}' sudah dinonaktifkan oleh admin."
        return Resolved(t.template_id, t.version, t.nama, parse_fields(t.fields_json), False, True), ""

    def view(self, p: Pertemuan | None, jadwal: JadwalModul | None, murid_ids: list[str]) -> dict:
        """Bagian `umum` untuk tampilan pertemuan: template (bentuk form) + isian kelas; isian murid via `isian_of`."""
        res, reason = self.resolve(p, jadwal)
        if res is None:
            return {"template": None, "alasan": reason, "kelas_values": {}, "isian": {}}
        kv = parse_values(p.kelas_values_json) if p else {}
        isian = self.isian_of(p, murid_ids) if p else {}
        return {"template": {"template_id": res.template_id, "nama": res.nama, "version": res.version,
                             "fields": [field_out(f) for f in res.fields], "bound": res.bound, "active": res.active},
                "alasan": "", "kelas_values": kv, "isian": isian}

    def isian_of(self, p: Pertemuan, murid_ids: list[str] | None = None) -> dict[str, dict]:
        ids = set(murid_ids) if murid_ids is not None else None
        out = {}
        for x in self.repo.isian_umum.list_for([p.pertemuan_id]):
            v = parse_values(x.values_json)
            if v and (ids is None or x.murid_id in ids):
                out[x.murid_id] = v
        return out

    # -- tulis -------------------------------------------------------------------------------------------

    def plan(self, p: Pertemuan, res: Resolved | None, inputs: list[IsianInput], kelas_values: dict | None,
             leaving: list[str], existing: dict[str, dict]) -> UmumPlan:
        """Rencana tulis (belum menulis apa pun). Setiap isian divalidasi penuh terhadap kolom versi `res`; isian
        kosong = kosongkan. `leaving` = murid yang tak lagi Hadir → isiannya dikosongkan."""
        pl = UmumPlan(p.pertemuan_id)
        todo: dict[str, dict] = {}
        for si in inputs:
            if res is None:
                raise AppError("TEMPLATE_NOT_SET", "Sesi ini belum punya template.", 409)
            todo[si.murid_id] = {} if values_blank(si.values) else clean_values(res.fields, "murid", si.values)
        for mid in leaving:
            todo.setdefault(mid, {})
        for mid, vals in todo.items():
            old = existing.get(mid, {})
            if old != vals:
                pl.rows.append(IsianUmum(pertemuan_id=p.pertemuan_id, murid_id=mid, values_json=dump_values(vals)))
                pl.before[mid], pl.after[mid] = old, vals
        if kelas_values is not None:
            if res is None:
                raise AppError("TEMPLATE_NOT_SET", "Sesi ini belum punya template.", 409)
            kv = {} if values_blank(kelas_values) else clean_values(res.fields, "kelas", kelas_values)
            old_kv = parse_values(p.kelas_values_json)
            if kv != old_kv:
                pl.kelas_before, pl.kelas_after = old_kv, kv
        if res is not None and not res.bound and (any(pl.after.values()) or pl.kelas_after):
            pl.bind = (res.template_id, res.version)
        return pl

    def commit(self, pl: UmumPlan) -> None:
        if pl.rows:
            self.repo.isian_umum.upsert_many(pl.rows)

    # -- rekap bulanan (dashboard & raport) ---------------------------------------------------------------

    def rekap(self, kelas: str, period: str, murid_ids: list[str]) -> dict:
        """Rekap pertemuan modul umum kelas ini selama satu bulan untuk murid-murid itu."""
        first, last = period_bounds(period)
        defs = {d.code: d for d in self.repo.meta.list_session_defs()}
        perts = [p for p in self.repo.pertemuan.list(PertemuanFilter(kelas=kelas, date_from=first, date_to=last))
                 if p.modul == "template"]
        perts.sort(key=lambda p: (p.date, defs[p.code].start_hhmm if p.code in defs else "", p.code))
        pids = [p.pertemuan_id for p in perts]
        status = {(a.pertemuan_id, a.murid_id): a.status for a in self.repo.absensi_murid.list_for(pids)}
        isian = {(x.pertemuan_id, x.murid_id): parse_values(x.values_json)
                 for x in self.repo.isian_umum.list_for(pids)}
        versions = {(t.template_id, t.version): parse_fields(t.fields_json) for t in self.repo.templates.list()}

        def fields_of(p: Pertemuan) -> list[dict]:
            return versions.get((p.template_id or "", p.template_version or 0), [])

        def sname(p: Pertemuan) -> str:
            return defs[p.code].name if p.code in defs else p.code

        # kolom predikat per murid: urutan & label dari pertemuan terbaru yang memilikinya
        kolom: dict[str, str] = {}
        kolom_kelas: dict[str, str] = {}
        for p in reversed(perts):
            for f in fields_of(p):
                if f["tipe"] == "predikat":
                    (kolom if f["scope"] == "murid" else kolom_kelas).setdefault(f["key"], f["label"])

        murid_out: dict[str, dict] = {}
        for mid in murid_ids:
            c: Counter = Counter()
            vals: dict[str, list[str]] = {}
            ring = []
            for p in perts:
                st = status.get((p.pertemuan_id, mid))
                if st:
                    c[st] += 1
                v = isian.get((p.pertemuan_id, mid))
                if not v:
                    continue
                items = []
                for f in fields_of(p):
                    if f["scope"] == "murid" and f["key"] in v:
                        items.append({"label": f["label"], "tipe": f["tipe"], "nilai": v[f["key"]],
                                      "tampil": display_value(f, v[f["key"]])})
                        if f["tipe"] == "predikat":
                            vals.setdefault(f["key"], []).append(v[f["key"]])
                if items:
                    ring.append({"date": p.date.isoformat(), "session_name": sname(p), "items": items})
            pct = hadir_pct(c["H"], c["I"], c["A"])
            murid_out[mid] = {
                "hadir": {"H": c["H"], "S": c["S"], "I": c["I"], "A": c["A"], "pertemuan": sum(c.values()),
                          "penyebut": c["H"] + c["I"] + c["A"], "pct": as_float(pct)},
                "nilai": {k: _nilai(vals[k]) for k in kolom if k in vals},
                "ringkasan": ring,
            }

        kvals: dict[str, list[str]] = {}
        kring = []
        for p in perts:
            kv = parse_values(p.kelas_values_json)
            if not kv:
                continue
            items = []
            for f in fields_of(p):
                if f["scope"] == "kelas" and f["key"] in kv:
                    items.append({"label": f["label"], "tipe": f["tipe"], "nilai": kv[f["key"]],
                                  "tampil": display_value(f, kv[f["key"]])})
                    if f["tipe"] == "predikat":
                        kvals.setdefault(f["key"], []).append(kv[f["key"]])
            if items:
                kring.append({"date": p.date.isoformat(), "session_name": sname(p), "items": items})
        return {
            "pertemuan_n": len(perts),
            "pertemuan": [{"pertemuan_id": p.pertemuan_id, "date": p.date.isoformat(), "code": p.code,
                           "session_name": sname(p)} for p in perts],
            "kolom": [{"key": k, "label": lb} for k, lb in kolom.items()],
            "kelas": {"nilai": [{"key": k, "label": kolom_kelas[k], **_nilai(kvals[k])} for k in kolom_kelas
                                if k in kvals], "ringkasan": kring},
            "murid": murid_out,
        }


__all__ = ["IsianInput", "Resolved", "UmumPlan", "UmumStore", "hadir_pct"]
