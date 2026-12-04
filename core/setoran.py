"""Isian Tahfidz harian per pertemuan (tahap 2): setoran, PR murajaah, target & nilai efektif untuk tampilan.

Dipakai oleh KelasService (core/kelas.py), yang tetap memegang hak akses, kunci per pertemuan, dan audit.
Semua aturan nilai ada di core/tahfidz.py (fungsi murni); modul ini hanya memuat data, memanggilnya, dan menulis.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from core import quran, tahfidz
from core.grades import PREDIKAT, as_float, label
from core.models import AppError, MurajaahPR, Murid, Pertemuan, Setoran
from core.repo.base import PertemuanFilter, Repository
from core.tahfidz import MURAJAAH, OrderKey, SetoranRow, Takaran

# Jendela riwayat untuk menghitung target & nilai efektif: setoran ziyadah sebelumnya pasti ada di dalamnya kecuali
# murid tidak menyetor ziyadah lebih dari ~2 bulan (kekurangan lama itu tidak lagi terbawa).
HISTORY_DAYS = 62
MAX_NOTE = 1000
MAX_PR_TEXT = 200
NEW_ID = "__baru__"  # pertemuan yang belum dibuat (GET sebelum PUT pertama)
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)  # created_at pertemuan semu (hanya untuk urutan)


@dataclass
class SetoranInput:
    """Isian satu murid di satu pertemuan setoran — selalu keadaan lengkap baris itu (bukan tambalan)."""

    murid_id: str
    jenis: str = "ziyadah"
    dari_surat: int | None = None
    dari_ayat: int | None = None
    sampai_surat: int | None = None
    sampai_ayat: int | None = None
    takaran: Takaran = field(default_factory=Takaran)
    nilai_setoran: str | None = None
    nilai_murajaah: str | None = None
    catatan: str = ""
    pr_setor: dict[str, Takaran | None] = field(default_factory=dict)  # pr_id → jumlah disetor (None = belum)
    pr_next: list[str] = field(default_factory=list)  # PR untuk pertemuan setoran berikutnya; indeks = slot − 1

    def validate(self) -> int:
        """Validasi tanpa I/O; kembalikan total baris setoran."""
        if self.jenis not in ("ziyadah", "ulang"):
            raise AppError("VALIDATION_ERROR", "Jenis setoran harus ziyadah atau setoran ulang.", 422)
        for v in (self.nilai_setoran, self.nilai_murajaah):
            if v is not None and v not in PREDIKAT:
                raise AppError("VALIDATION_ERROR", "Nilai harus Mumtaz, Jayyid, Maqbul, atau Rasib.", 422)
        if len(self.catatan) > MAX_NOTE:
            raise AppError("VALIDATION_ERROR", "Catatan terlalu panjang.", 422)
        if len(self.pr_next) > 3:
            raise AppError("VALIDATION_ERROR", "PR murajaah paling banyak 3.", 422)
        if any(len(t.strip()) > MAX_PR_TEXT for t in self.pr_next):
            raise AppError("VALIDATION_ERROR", f"Isi PR maksimal {MAX_PR_TEXT} karakter.", 422)
        quran.validate_range(self.dari_surat, self.dari_ayat, self.sampai_surat, self.sampai_ayat)
        for t in self.pr_setor.values():
            if t is not None:
                tahfidz.to_baris(t, MURAJAAH)
        return tahfidz.to_baris(self.takaran, tahfidz.kind_for(self.jenis))


def _has_content(s: Setoran | None) -> bool:
    return s is not None and bool(
        s.jenis == "ulang" or s.baris or s.nilai_setoran or s.nilai_murajaah or s.catatan
        or s.dari_surat is not None or s.sampai_surat is not None)


def _summary(s: Setoran | None) -> dict | None:
    if not _has_content(s):
        return None
    assert s is not None
    return {"jenis": s.jenis, "baris": s.baris, "nilai_setoran": s.nilai_setoran, "nilai_murajaah": s.nilai_murajaah}


@dataclass
class Plan:
    """Perubahan yang akan ditulis untuk satu murid (dihitung dulu, ditulis setelah semua valid)."""

    murid_id: str
    setoran: Setoran | None = None  # None = baris setoran tidak berubah
    prs: list[MurajaahPR] = field(default_factory=list)  # urutan tulis: yang menjadi tidak aktif lebih dulu
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)

    @property
    def changed(self) -> bool:
        return self.setoran is not None or bool(self.prs)


@dataclass
class Timeline:
    perts: list[Pertemuan]  # pertemuan Tahfidz kelas, urut waktu
    rows: Callable[[str], list[SetoranRow]]  # murid_id → satu SetoranRow per pertemuan (urutan sama)


class SetoranStore:
    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    # -- urutan pertemuan ----------------------------------------------------------------------

    def _starts(self) -> dict[str, str]:
        return {d.code: d.start_hhmm for d in self.repo.meta.list_session_defs()}

    def order_keys(self, perts: Iterable[Pertemuan], starts: dict[str, str] | None = None) -> dict[str, OrderKey]:
        starts = starts if starts is not None else self._starts()
        return {p.pertemuan_id: (p.date, starts.get(p.code, "99:99"), p.code, p.pertemuan_id) for p in perts}

    def _complete_order(self, order: dict[str, OrderKey], prs: Iterable[MurajaahPR], starts: dict[str, str]) -> None:
        missing = {p.assigned_pertemuan_id for p in prs} - order.keys()
        if missing:
            order.update(self.order_keys(self.repo.pertemuan.get_many(sorted(missing)), starts))

    # -- data yang sudah ada di pertemuan -------------------------------------------------------

    def murid_with_data(self, p: Pertemuan) -> set[str]:
        """Murid yang punya isian setoran/PR di pertemuan ini."""
        out = {s.murid_id for s in self.repo.setoran.list_for([p.pertemuan_id]) if _has_content(s)}
        mids = [a.murid_id for a in self.repo.absensi_murid.list_for([p.pertemuan_id])]
        for pr in self.repo.murajaah_pr.list_for(mids, p.pertemuan_id) if mids else []:
            if pr.status == "batal":
                continue
            if p.pertemuan_id in (pr.assigned_pertemuan_id, pr.disetor_pertemuan_id):
                out.add(pr.murid_id)
        return out

    # -- rencana tulis ----------------------------------------------------------------------------

    def plan(self, p: Pertemuan, inp: SetoranInput, murid: Murid, starts: dict[str, str] | None = None) -> Plan:
        """Hitung perubahan untuk satu murid. Input kosong = kosongkan isian murid itu di pertemuan ini."""
        starts = starts if starts is not None else self._starts()
        baris = inp.validate()
        pid = p.pertemuan_id
        old = next((s for s in self.repo.setoran.list_for([pid]) if s.murid_id == inp.murid_id), None)
        plan = Plan(inp.murid_id)

        new = Setoran(
            pertemuan_id=pid, murid_id=inp.murid_id, date=p.date,
            level_snapshot=old.level_snapshot if old else murid.level,
            dari_surat=inp.dari_surat, dari_ayat=inp.dari_ayat, sampai_surat=inp.sampai_surat,
            sampai_ayat=inp.sampai_ayat, jenis=inp.jenis, baris=baris, nilai_setoran=inp.nilai_setoran,
            nilai_murajaah=inp.nilai_murajaah, catatan=inp.catatan.strip())
        if (old is None and _has_content(new)) or (old is not None and old != new):
            plan.setoran = new
        plan.before["setoran"], plan.after["setoran"] = _summary(old), _summary(new)

        # PR: muat SEMUA PR murid ini (status 'diganti' bergantung pada PR sesudahnya di slot yang sama).
        prs = {x.pr_id: x for x in self.repo.murajaah_pr.list_for([inp.murid_id])}
        order = self.order_keys([p], starts)
        self._complete_order(order, prs.values(), starts)
        due = {x.pr_id: x for x in tahfidz.due_prs(prs.values(), pid, order)}
        unknown = set(inp.pr_setor) - due.keys()
        if unknown:
            raise AppError("PR_TIDAK_BERLAKU", "PR murajaah itu tidak berlaku di pertemuan ini. Muat ulang halaman.",
                           409)
        updated = dict(prs)
        for d in due.values():
            t = inp.pr_setor.get(d.pr_id)
            if t is not None:
                updated[d.pr_id] = d.model_copy(update={"disetor_pertemuan_id": pid,
                                                        "disetor_baris": tahfidz.to_baris(t, MURAJAAH)})
            elif d.disetor_pertemuan_id == pid:
                updated[d.pr_id] = d.model_copy(update={"disetor_pertemuan_id": None, "disetor_baris": None})
        here = {x.slot: x for x in prs.values() if x.assigned_pertemuan_id == pid}
        texts = [t.strip() for t in inp.pr_next] + [""] * (3 - len(inp.pr_next))
        for slot, text in enumerate(texts, 1):
            ex = here.get(slot)
            if text:
                if ex is None:
                    nx = MurajaahPR(pr_id=str(uuid.uuid4()), murid_id=inp.murid_id, slot=slot, isi=text,
                                    assigned_pertemuan_id=pid)
                    updated[nx.pr_id] = nx
                elif ex.isi != text or ex.status == "batal":
                    updated[ex.pr_id] = ex.model_copy(update={"isi": text, "status": "aktif"
                                                              if ex.status == "batal" else ex.status})
            elif ex is not None and ex.status != "batal":
                if ex.disetor_pertemuan_id is not None:
                    raise AppError("PR_SUDAH_DISETOR",
                                   f"PR {slot} dari pertemuan ini sudah disetor di pertemuan sesudahnya; "
                                   "tidak bisa dihapus.", 409)
                updated[ex.pr_id] = ex.model_copy(update={"status": "batal"})
        derived = tahfidz.derive_pr_status(updated.values(), order)
        changed = [x for x in derived.values() if prs.get(x.pr_id) != x]
        # Indeks unik "satu PR aktif per slot" dicek per pernyataan: lepaskan status aktif dulu.
        plan.prs = sorted(changed, key=lambda x: x.status == "aktif")
        plan.before["pr"] = self._pr_summary(prs.values(), pid)
        plan.after["pr"] = self._pr_summary(derived.values(), pid)
        return plan

    @staticmethod
    def _pr_summary(prs: Iterable[MurajaahPR], pid: str) -> dict:
        return {
            "setor": {x.slot: x.disetor_baris for x in prs if x.disetor_pertemuan_id == pid},
            "next": {x.slot: x.isi for x in prs if x.assigned_pertemuan_id == pid and x.status != "batal"},
        }

    def commit(self, plans: list[Plan]) -> None:
        rows = [pl.setoran for pl in plans if pl.setoran is not None]
        if rows:
            self.repo.setoran.upsert_many(rows)
        prs = [x for pl in plans for x in pl.prs]
        if prs:
            self.repo.murajaah_pr.upsert_many(prs)

    # -- tampilan pertemuan -------------------------------------------------------------------------

    def _rows(self, perts: list[Pertemuan], mid: str, ab: dict, st: dict) -> list[SetoranRow]:
        out = []
        for x in perts:
            s = st.get((x.pertemuan_id, mid))
            out.append(SetoranRow(
                pertemuan_id=x.pertemuan_id, date=x.date, mode=x.mode, status=ab.get((x.pertemuan_id, mid)),
                jenis=s.jenis if s else None, baris=s.baris if s else 0, nilai=s.nilai_setoran if s else None,
                level=s.level_snapshot if s else 1, nilai_murajaah=s.nilai_murajaah if s else None))
        return out

    def _kelas_history(self, kelas: str, date_from: date) -> tuple[list[Pertemuan], dict, dict]:
        perts = [x for x in self.repo.pertemuan.list(PertemuanFilter(kelas=kelas, date_from=date_from))
                 if x.modul == "tahfidz"]
        ids = [x.pertemuan_id for x in perts]
        ab = {(a.pertemuan_id, a.murid_id): a.status for a in self.repo.absensi_murid.list_for(ids)}
        st = {(s.pertemuan_id, s.murid_id): s for s in self.repo.setoran.list_for(ids)}
        return perts, ab, st

    def timeline(self, kelas: str, date_from: date) -> Timeline:
        """Semua pertemuan Tahfidz kelas sejak `date_from` (urut waktu) + akses baris per murid — dasar dashboard
        (tahap 4) dan raport (tahap 5). Tanpa batas atas: pertemuan setelah akhir bulan tetap ikut menentukan
        konversi nilai di akhir bulan."""
        perts, ab, st = self._kelas_history(kelas, date_from)
        order = self.order_keys(perts, self._starts())
        perts.sort(key=lambda x: order[x.pertemuan_id])
        return Timeline(perts, lambda mid: self._rows(perts, mid, ab, st))

    def view_rows(self, kelas: str, d: date, code: str, p: Pertemuan | None, murid: list[Murid]) -> dict[str, dict]:
        """Isian Tahfidz per murid untuk halaman pertemuan: data tersimpan, target hari ini, nilai efektif, PR."""
        starts = self._starts()
        perts, ab, st = self._kelas_history(kelas, d - timedelta(days=HISTORY_DAYS))
        pid = p.pertemuan_id if p else NEW_ID
        here = p or Pertemuan(pertemuan_id=NEW_ID, kelas=kelas, date=d, code=code, guru_user_id="", modul="tahfidz",
                              created_at=_EPOCH, updated_at=_EPOCH)
        order = self.order_keys(perts + ([] if p else [here]), starts)
        perts.sort(key=lambda x: order[x.pertemuan_id])
        mids = [m.murid_id for m in murid]
        prs = self.repo.murajaah_pr.list_for(mids, pid) if mids else []
        self._complete_order(order, prs, starts)
        dates = {x.pertemuan_id: x.date for x in perts}
        missing = {x.assigned_pertemuan_id for x in prs} - dates.keys()
        dates.update({x.pertemuan_id: x.date for x in self.repo.pertemuan.get_many(sorted(missing))})
        by_murid: dict[str, list[MurajaahPR]] = {}
        for x in prs:
            by_murid.setdefault(x.murid_id, []).append(x)

        out = {}
        for m in murid:
            rows = self._rows(perts, m.murid_id, ab, st)
            ev = tahfidz.evaluate_setoran(rows)
            if pid not in ev.carry_at:  # pertemuan belum ada: hitung dari pertemuan sebelum tanggal ini
                ev_before = tahfidz.evaluate_setoran([r for r in rows if order[r.pertemuan_id] < order[pid]])
                ev.carry_at[pid] = ev_before.carry_end
            s = st.get((pid, m.murid_id))
            z = ev.by_id.get(pid)
            mine = by_murid.get(m.murid_id, [])
            out[m.murid_id] = {
                **_setoran_out(s),
                "target": tahfidz.target_info(ev, pid, s.level_snapshot if s else m.level),
                "eval": _eval_out(z),
                "pr_due": [{
                    "pr_id": x.pr_id, "slot": x.slot, "isi": x.isi,
                    "assigned_date": dates[x.assigned_pertemuan_id].isoformat()
                    if x.assigned_pertemuan_id in dates else None,
                    "baris": x.disetor_baris if x.disetor_pertemuan_id == pid else None,
                    "takaran": tahfidz.split_baris(x.disetor_baris, MURAJAAH).as_dict()
                    if x.disetor_pertemuan_id == pid and x.disetor_baris is not None else None,
                } for x in tahfidz.due_prs(mine, pid, order)],
                "pr_next": _pr_next(mine, pid),
            }
        return out

    # -- riwayat murid (halaman detail) -------------------------------------------------------------

    def history(self, kelas: str, murid: Murid, first: date, last: date) -> dict:
        starts = self._starts()
        names = {d.code: d.name for d in self.repo.meta.list_session_defs()}
        perts, ab, st = self._kelas_history(kelas, first - timedelta(days=HISTORY_DAYS))
        order = self.order_keys(perts, starts)
        perts.sort(key=lambda x: order[x.pertemuan_id])
        rows = self._rows(perts, murid.murid_id, ab, st)
        ev = tahfidz.evaluate_setoran(rows)
        prs = self.repo.murajaah_pr.list_for([murid.murid_id])
        evs = ev.by_id
        items = []
        for x, r in zip(perts, rows, strict=True):
            if not first <= x.date <= last:
                continue
            s = st.get((x.pertemuan_id, murid.murid_id))
            pid = x.pertemuan_id
            items.append({
                "pertemuan_id": pid, "date": x.date.isoformat(), "code": x.code,
                "session_name": names.get(x.code, x.code), "mode": x.mode, "status": r.status,
                **_setoran_out(s),
                "rentang": quran.format_range(s.dari_surat, s.dari_ayat, s.sampai_surat, s.sampai_ayat) if s else "",
                "jumlah": tahfidz.format_takaran(s.baris, tahfidz.kind_for(s.jenis)) if _has_content(s) else "",
                "target": tahfidz.target_info(ev, pid, s.level_snapshot if s else murid.level)
                if r.hadir_setoran else None,
                "eval": _eval_out(evs.get(pid)),
                "pr_setor": [{"slot": p.slot, "isi": p.isi, "baris": p.disetor_baris,
                              "jumlah": tahfidz.format_takaran(p.disetor_baris or 0, MURAJAAH)}
                             for p in sorted(prs, key=lambda p: p.slot) if p.disetor_pertemuan_id == pid],
                "pr_tidak_disetor": [{"slot": p.slot, "isi": p.isi} for p in sorted(prs, key=lambda p: p.slot)
                                     if p.diganti_pertemuan_id == pid],
                "pr_next": [{"slot": p.slot, "isi": p.isi, "status": p.status}
                            for p in sorted(prs, key=lambda p: p.slot)
                            if p.assigned_pertemuan_id == pid and p.status != "batal"],
            })
        rk = tahfidz.ringkasan(rows, ev, first, last)
        murajaah_baris = sum(p.disetor_baris or 0 for p in prs if p.disetor_pertemuan_id in
                             {x.pertemuan_id for x in perts if first <= x.date <= last})
        ulang_baris = sum(s.baris for (pid, mid), s in st.items() if mid == murid.murid_id and s.jenis == "ulang"
                          and first <= s.date <= last and ab.get((pid, mid)) == "H")
        return {
            "items": items,
            "ringkasan": {
                "ziyadah": {**rk["ziyadah"], "nilai": as_float(rk["ziyadah"]["nilai"]),
                            "jumlah": tahfidz.format_takaran(rk["ziyadah"]["baris"], tahfidz.ZIYADAH)},
                "murajaah": {**rk["murajaah"], "nilai": as_float(rk["murajaah"]["nilai"]),
                             "pr": as_float(rk["murajaah"]["pr"]), "ulang": as_float(rk["murajaah"]["ulang"]),
                             "baris": murajaah_baris + ulang_baris,
                             "jumlah": tahfidz.format_takaran(murajaah_baris + ulang_baris, MURAJAAH)},
            },
        }


def _setoran_out(s: Setoran | None) -> dict:
    jenis = s.jenis if s else "ziyadah"
    return {
        "jenis": jenis,
        "dari_surat": s.dari_surat if s else None, "dari_ayat": s.dari_ayat if s else None,
        "sampai_surat": s.sampai_surat if s else None, "sampai_ayat": s.sampai_ayat if s else None,
        "baris": s.baris if s else 0,
        "takaran": tahfidz.split_baris(s.baris if s else 0, tahfidz.kind_for(jenis)).as_dict(),
        "nilai_setoran": s.nilai_setoran if s else None,
        "nilai_murajaah": s.nilai_murajaah if s else None,
        "catatan_setoran": s.catatan if s else "",
        "level_snapshot": s.level_snapshot if s else None,
    }


def _eval_out(z: tahfidz.ZiyadahEval | None) -> dict | None:
    if z is None:
        return None
    return {"nilai_guru": z.nilai_guru, "nilai_efektif": z.nilai_efektif, "label": label(z.nilai_efektif),
            "status": z.status, "auto": z.auto, "kurang": z.kurang, "below_target": z.below_target,
            "alasan": z.alasan, "ref_date": z.ref_date.isoformat() if z.ref_date else None}


def _pr_next(prs: list[MurajaahPR], pid: str) -> list[str]:
    out = ["", "", ""]
    for x in prs:
        if x.assigned_pertemuan_id == pid and x.status != "batal":
            out[x.slot - 1] = x.isi
    return out
