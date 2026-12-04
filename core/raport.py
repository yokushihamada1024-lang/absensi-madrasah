"""Raport bulanan (tahap 5, blueprint §3.6, §6): draft → finalisasi guru kelas → buka kembali.

- **Draft** dihitung langsung dari data dengan `DashboardService.rekap` (tahap 4) — aturan nilai TIDAK dihitung ulang
  di sini. Guru kelas mengisi catatan per murid.
- **Finalisasi** (guru kelas, per murid atau sekelas): isi raport dibekukan di `snapshot_json`, level naik 1 bila
  keempat syarat §3.6 terpenuhi (`level_eligibility`; maks 15, tidak pernah turun otomatis), dan data bulan itu
  terkunci untuk semua (absensi murid, setoran, PR, ujian, catatan pertemuan) sampai dibuka kembali.
  Setoran ziyadah yang masih *menunggu konversi* saat finalisasi sudah dihitung Maqbul oleh rekap (K20), jadi
  snapshot memakai Maqbul — setoran bulan berikutnya tidak lagi mengubah raport final.
- **Buka kembali** (guru kelas atau admin, wajib alasan, audit): status kembali draft dan kenaikan level bulan itu
  dibatalkan. Ditolak bila raport bulan sesudahnya sudah final (rantai level harus dibuka dari yang terbaru).

Tahap 6: kelas non-Tahfidz dengan template modul umum juga punya raport (`jenis: "umum"`, snapshot v2): rekap
kehadiran, rata-rata tiap kolom predikat, dan ringkasan isian per pertemuan. Tanpa peringkat, tanpa ujian, level
murid tidak berubah (level adalah level Tahfidz). Kelas Tahfidz yang bulan itu punya pertemuan modul umum mendapat
bagian tambahan `umum` di snapshot-nya; selain itu bentuk raport Tahfidz tidak berubah.

PDF ada di `core/raport_pdf.py`. Lihat DECISIONS K50–K62 (tahap 5) dan K63+ (tahap 6).
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from decimal import Decimal

from core import audit, quran
from core.dashboard import NAIK_YA, DashboardService, KelasRekap, MuridRekap, papan, rekap_out
from core.grades import as_float, label, predikat_of
from core.models import AppError, Murid, Raport, User
from core.repo.base import PertemuanFilter, Repository, UjianFilter
from core.setoran import SetoranStore
from core.tahfidz import MURAJAAH, ZIYADAH, format_takaran
from core.timeutil import Clock, period_bounds, period_label, period_of, to_iso, wib_date
from core.ujian_service import UjianService

LEVEL_MAX = 15
MAX_CATATAN = 2000
SNAPSHOT_VERSION = 1
SNAPSHOT_VERSION_UMUM = 2

LockFor = Callable[[str], threading.Lock]


def _nilai(v: Decimal | None) -> dict:
    return {"nilai": as_float(v), "predikat": predikat_of(v) if v is not None else None,
            "label": label(predikat_of(v)) if v is not None else ""}


def level_baru(level: int, naik_status: str) -> int:
    """Level sesudah raport final: naik 1 bila semua syarat terpenuhi, maksimal 15; tidak pernah turun."""
    return min(LEVEL_MAX, level + 1) if naik_status == NAIK_YA else level


class RaportService:
    def __init__(self, repo: Repository, clock: Clock, setoran: SetoranStore, ujian_svc: UjianService,
                 dashboard: DashboardService, authorize: Callable[[User, str], None], lock_for: LockFor) -> None:
        self.repo = repo
        self.clock = clock
        self.setoran = setoran
        self.ujian = ujian_svc
        self.dashboard = dashboard
        self._authorize = authorize
        self._lock_for = lock_for

    # -- kunci data ------------------------------------------------------------------------------------------

    @contextmanager
    def period_lock(self, period: str) -> Iterator[None]:
        """Satu kunci per bulan: simpan pertemuan/ujian bulan itu dan finalisasi/buka kembali raport tidak berjalan
        bersamaan (cek 'sudah final?' dan tulis data jadi atomik). API berjalan 1 instance (ARCHITECTURE)."""
        with self._lock_for(f"raport|{period}"):
            yield

    def finals(self, period: str, murid_ids: Iterable[str] | None = None, kelas: str | None = None) -> list[Raport]:
        ids = list(murid_ids) if murid_ids is not None else None
        if ids is not None and not ids:
            return []
        return [r for r in self.repo.raport.list(period=period, kelas=kelas, murid_ids=ids) if r.status == "final"]

    def assert_open(self, period: str, murid_ids: Iterable[str] = (), kelas: str | None = None) -> None:
        """Tolak perubahan data bila raport bulan itu sudah final: untuk murid-murid ini, atau (bila `kelas` diisi)
        untuk siapa pun di kelas itu — dipakai untuk isian yang berlaku sekelas (mode, catatan tajwid/tahsin)."""
        locked = {r.murid_id: r for r in self.finals(period, murid_ids)}
        if kelas is not None:
            locked.update({r.murid_id: r for r in self.finals(period, kelas=kelas)})
        if not locked:
            return
        names = sorted((m.nama if (m := self.repo.murid.get(mid)) else mid) for mid in locked)
        shown = ", ".join(names[:5]) + (f", dan {len(names) - 5} lainnya" if len(names) > 5 else "")
        raise AppError("RAPORT_FINAL",
                       f"Raport {period_label(period)} sudah final ({shown}). Data bulan itu terkunci sampai raport "
                       "dibuka kembali (guru kelas atau admin, dengan alasan).", 409, period=period,
                       murid_ids=sorted(locked))

    def _need_raport(self, kelas: str) -> None:
        """Raport hanya untuk kelas Tahfidz atau kelas dengan template modul umum."""
        if not (self.dashboard.is_tahfidz(kelas) or self.dashboard.is_umum(kelas)):
            self.dashboard._need_tahfidz(kelas)  # melempar NOT_TAHFIDZ

    # -- isi raport (draft = dihitung langsung) ----------------------------------------------------------------

    def _guru_name(self, kelas: str) -> str:
        gid = self.repo.kelas.guru_map().get(kelas)
        u = self.repo.users.get(gid) if gid else None
        return u.name if u else ""

    def _materi(self, kelas: str, period: str) -> list[dict]:
        first, last = period_bounds(period)
        out = []
        for p in self.repo.pertemuan.list(PertemuanFilter(kelas=kelas, date_from=first, date_to=last)):
            if p.modul == "tahfidz" and (p.catatan_tajwid.strip() or p.catatan_tahsin.strip()):
                out.append({"date": p.date.isoformat(), "tajwid": p.catatan_tajwid.strip(),
                            "tahsin": p.catatan_tahsin.strip()})
        return sorted(out, key=lambda x: x["date"])

    def _ujian_detail(self, murid_ids: list[str], period: str) -> dict[str, dict]:
        out = {}
        for u in self.repo.ujian.list(UjianFilter(period=period, murid_ids=murid_ids, status="final")):
            d = self.ujian._out(u)  # soal + hasil dihitung ulang dari klik (sama dengan layar ujian)
            h = d["hasil"] or {}
            soal = {s["nomor"]: s for s in d["soal"]}
            out[u.murid_id] = {
                "nilai": d["nilai"], "predikat": d["predikat"], "label": label(d["predikat"]),
                "date": d["date"], "jumlah_soal": d["jumlah_soal"], "bobot": h.get("bobot"),
                "total_potongan": h.get("total_potongan"), "guru": d["guru_name"],
                "soal": [{"nomor": s["nomor"], "label": soal.get(s["nomor"], {}).get("label", ""),
                          "salah": s["salah"], "tahu": s["tahu"], "hancur": s["hancur"], "potongan": s["potongan"]}
                         for s in h.get("soal", [])],
            }
        return out

    @staticmethod
    def _ranks(rk: KelasRekap) -> dict[str, dict[str, int]]:
        """Peringkat per nilai di kelas (seri = peringkat sama), memakai `papan` tahap 4 tanpa batas."""
        n = len(rk.murid)
        out: dict[str, dict[str, int]] = {}
        for kunci in ("ujian", "ziyadah", "murajaah"):
            for b in papan(rk.murid, kunci, n):
                out.setdefault(b["murid_id"], {})[kunci] = b["rank"]
        return out

    def _compose(self, kelas: str, period: str, rk: KelasRekap, r: MuridRekap, m: Murid, ujian: dict | None,
                 ranks: dict[str, int], materi: list[dict], guru: str, catatan: str) -> dict:
        """Isi lengkap satu raport (bentuk snapshot). Semua nilai dari rekap tahap 4 + riwayat setoran tahap 2."""
        first, last = period_bounds(period)
        hist = self.setoran.history(kelas, m, first, last)
        items = hist["items"]
        ring = hist["ringkasan"]
        zi = [it for it in items if it["eval"] is not None]  # setoran ziyadah yang dinilai (sama dengan rekap)
        dari = next((it for it in zi if it["dari_surat"] is not None), None)
        sampai = next((it for it in reversed(zi) if it["sampai_surat"] is not None), None)
        rentang = quran.format_range(dari["dari_surat"] if dari else None, dari["dari_ayat"] if dari else None,
                                     sampai["sampai_surat"] if sampai else None,
                                     sampai["sampai_ayat"] if sampai else None)
        menunggu = [it["date"] for it in zi if it["eval"]["status"] == "menunggu"]
        terakhir = next((it for it in reversed(zi) if it["sampai_surat"] is not None), None)
        hari_setoran = len(zi)  # satu sesi Tahfidz per hari: tiap setoran ziyadah yang dinilai = satu hari
        absen = [{"date": it["date"], "status": it["status"]} for it in items if it["status"] in ("S", "I", "A")]
        baris_pr = sum(p["baris"] or 0 for it in items for p in it["pr_setor"])
        baris_ulang = sum(it["baris"] for it in items if it["status"] == "H" and it["mode"] == "setoran"
                          and it["jenis"] == "ulang")
        out = rekap_out(r)
        naik = out["naik"]
        akhir = level_baru(m.level, naik["status"])
        return {
            "v": SNAPSHOT_VERSION,
            "madrasah": self.repo.settings.get().madrasah_name,
            "tahun_ajaran": self.repo.settings.get().tahun_ajaran,
            "period": period, "period_label": period_label(period), "kelas": kelas, "guru": guru,
            "murid": {"murid_id": m.murid_id, "nama": m.nama, "nis": m.nis},
            "level": {"awal": m.level, "akhir": akhir, "naik": akhir > m.level,
                      "maks": naik["status"] == NAIK_YA and m.level >= LEVEL_MAX},
            "kenaikan": naik,
            "kehadiran": {**out["hadir"], "absen": absen},
            "ujian": ujian,
            "ziyadah": {**_nilai(r.ziyadah), "n": r.n_ziyadah, "baris": r.baris_ziyadah,
                        "jumlah": format_takaran(r.baris_ziyadah, ZIYADAH), "rentang": rentang,
                        "menunggu": menunggu, "hari": hari_setoran,
                        "rata_baris": round(r.baris_ziyadah / hari_setoran, 1) if hari_setoran else None,
                        "surat_terakhir": quran.nama_surat(terakhir["sampai_surat"]) if terakhir else "",
                        "setoran_terakhir": terakhir["rentang"] if terakhir else ""},
            "murajaah": {**_nilai(r.murajaah),
                         "pr": _nilai(r.murajaah_pr), "n_pr": ring["murajaah"]["n_pr"],
                         "ulang": _nilai(r.murajaah_ulang), "n_ulang": ring["murajaah"]["n_ulang"],
                         "baris_pr": baris_pr, "baris_ulang": baris_ulang, "baris": baris_pr + baris_ulang,
                         "jumlah": format_takaran(baris_pr + baris_ulang, MURAJAAH),
                         "jumlah_pr": format_takaran(baris_pr, MURAJAAH),
                         "jumlah_ulang": format_takaran(baris_ulang, MURAJAAH)},
            "peringkat": {"overall": r.peringkat, "overall_mode": r.overall_mode, "sementara": rk.sementara,
                          "jumlah": len(rk.murid), **{k: ranks.get(k) for k in ("ujian", "ziyadah", "murajaah")}},
            "materi": materi,
            "catatan_guru": catatan,
        }

    @staticmethod
    def _umum_bagian(rk_u: dict, mid: str) -> dict:
        """Bagian modul umum satu murid (dipakai raport umum & tambahan raport Tahfidz)."""
        r = rk_u["murid"][mid]
        return {
            "pertemuan": rk_u["pertemuan_n"], "kehadiran": r["hadir"],
            "nilai": [{**k, **r["nilai"].get(k["key"], {"nilai": None, "predikat": None, "predikat_label": "", "n": 0})}
                      for k in rk_u["kolom"]],
            "ringkasan": r["ringkasan"], "kelas_nilai": rk_u["kelas"]["nilai"],
            "kelas_ringkasan": rk_u["kelas"]["ringkasan"],
        }

    def _live_umum(self, kelas: str, period: str, only: set[str] | None) -> dict[str, dict]:
        murid = [m for m in sorted(self.repo.murid.list(kelas, include_inactive=False),
                                   key=lambda m: (m.nama.lower(), m.murid_id)) if only is None or m.murid_id in only]
        ids = [m.murid_id for m in murid]
        rk_u = self.dashboard.umum.rekap(kelas, period, ids)
        rows = {x.murid_id: x for x in self.repo.raport.list(period=period, murid_ids=ids)} if ids else {}
        guru = self._guru_name(kelas)
        out = {}
        for m in murid:
            u = self._umum_bagian(rk_u, m.murid_id)
            row = rows.get(m.murid_id)
            out[m.murid_id] = {
                "v": SNAPSHOT_VERSION_UMUM, "jenis": "umum",
                "madrasah": self.repo.settings.get().madrasah_name,
                "tahun_ajaran": self.repo.settings.get().tahun_ajaran,
                "period": period, "period_label": period_label(period), "kelas": kelas, "guru": guru,
                "murid": {"murid_id": m.murid_id, "nama": m.nama, "nis": m.nis},
                # level adalah level Tahfidz: raport umum tidak mengubahnya
                "level": {"awal": m.level, "akhir": m.level, "naik": False, "maks": False},
                **u, "catatan_guru": row.catatan_guru if row else "",
            }
        return out

    def _live(self, kelas: str, period: str,
              only: set[str] | None = None) -> tuple[KelasRekap | None, dict[str, dict]]:
        """Isi raport draft untuk murid aktif kelas (atau sebagian), dihitung langsung dari data."""
        if not self.dashboard.is_tahfidz(kelas):
            return None, self._live_umum(kelas, period, only)
        rk = self.dashboard.rekap(kelas, period)
        murid = {m.murid_id: m for m in self.repo.murid.list(kelas, include_inactive=False)}
        targets = [r for r in rk.murid if only is None or r.murid_id in only]
        ids = [r.murid_id for r in targets]
        uj = self._ujian_detail(ids, period) if ids else {}
        rows = {x.murid_id: x for x in self.repo.raport.list(period=period, murid_ids=ids)} if ids else {}
        ranks = self._ranks(rk)
        materi = self._materi(kelas, period)
        guru = self._guru_name(kelas)
        rk_u = self.dashboard.umum.rekap(kelas, period, ids) if ids and self.dashboard.umum is not None else None
        out = {}
        for r in targets:
            row = rows.get(r.murid_id)
            out[r.murid_id] = self._compose(kelas, period, rk, r, murid[r.murid_id], uj.get(r.murid_id),
                                            ranks.get(r.murid_id, {}), materi, guru,
                                            row.catatan_guru if row else "")
            if rk_u is not None and rk_u["pertemuan_n"]:  # kelas Tahfidz + pertemuan modul umum bulan itu
                out[r.murid_id]["umum"] = self._umum_bagian(rk_u, r.murid_id)
        return rk, out

    # -- daftar raport ---------------------------------------------------------------------------------------

    def _check_period(self, period: str) -> None:
        if period > period_of(wib_date(self.clock())):
            raise AppError("PERIOD_IN_FUTURE", "Raport bulan depan belum bisa dibuat.", 422)

    def _later_finals(self, period: str, murid_ids: Iterable[str]) -> list[Raport]:
        ids = list(murid_ids)
        if not ids:
            return []
        return [r for r in self.repo.raport.list(murid_ids=ids) if r.status == "final" and r.period > period]

    def _entries(self, kelas: str, period: str) -> list[dict]:
        """Baris raport sekelas: murid aktif (draft dihitung langsung, final dari snapshot), lalu murid yang sudah
        pindah/nonaktif tetapi punya raport final di kelas ini bulan itu."""
        _, live = self._live(kelas, period)
        rows = {x.murid_id: x for x in self.repo.raport.list(period=period, kelas=kelas)}
        rows.update({x.murid_id: x for x in self.repo.raport.list(period=period, murid_ids=list(live))})
        later = {}
        for x in self._later_finals(period, list(live)):
            later.setdefault(x.murid_id, x.period)
        users = {u.user_id: u.name for u in self.repo.users.list()}
        out = []
        order = list(live) + sorted(
            (mid for mid, x in rows.items() if mid not in live and x.status == "final" and x.kelas == kelas),
            key=lambda mid: json.loads(rows[mid].snapshot_json or "{}").get("murid", {}).get("nama", "").lower())
        for mid in order:
            row = rows.get(mid)
            final = row is not None and row.status == "final"
            data = json.loads(row.snapshot_json) if final and row.snapshot_json else live.get(mid)
            if data is None:
                continue
            out.append({
                "murid_id": mid, "nama": data["murid"]["nama"], "nis": data["murid"]["nis"],
                "status": "final" if final else "draft", "aktif": mid in live,
                "catatan_guru": data["catatan_guru"] if final else (row.catatan_guru if row else ""),
                "level_awal": row.level_awal if final else data["level"]["awal"],
                "level_akhir": row.level_akhir if final else data["level"]["akhir"],
                "naik": row.naik if final else data["level"]["naik"],
                "finalized_at": to_iso(row.finalized_at) if final and row.finalized_at else None,
                "finalized_by": users.get(row.finalized_by, row.finalized_by) if final else "",
                "later_final": later.get(mid),
                "data": data,
            })
        return out

    def kelas_raport(self, actor: User, kelas: str, period: str) -> dict:
        self._authorize(actor, kelas)
        self._need_raport(kelas)
        self._check_period(period)
        items = self._entries(kelas, period)
        return {
            "kelas": kelas, "period": period, "period_label": period_label(period), "guru": self._guru_name(kelas),
            "bulan_berjalan": period == period_of(wib_date(self.clock())),
            "counts": {"total": len(items), "final": sum(1 for x in items if x["status"] == "final"),
                       "draft": sum(1 for x in items if x["status"] == "draft"),
                       "akan_naik": sum(1 for x in items if x["status"] == "draft" and x["naik"])},
            "murid": items,
        }

    def entry(self, actor: User, kelas: str, period: str, murid_id: str) -> dict:
        """Satu raport (dipakai PDF per murid)."""
        self._authorize(actor, kelas)
        self._need_raport(kelas)
        self._check_period(period)
        e = next((x for x in self._entries(kelas, period) if x["murid_id"] == murid_id), None)
        if e is None:
            raise AppError("RAPORT_NOT_FOUND", "Raport murid ini tidak ada di kelas tersebut untuk bulan itu.", 404)
        return e

    # -- catatan guru ----------------------------------------------------------------------------------------

    @staticmethod
    def _guru_only(actor: User, what: str) -> None:
        if actor.role != "guru":
            raise AppError("RAPORT_GURU_ONLY", f"{what} dilakukan oleh guru kelas. Admin dapat membuka kembali "
                           "raport yang sudah final.", 403)

    def _active_in(self, kelas: str, murid_id: str) -> Murid:
        m = self.repo.murid.get(murid_id)
        if m is None:
            raise AppError("MURID_NOT_FOUND", "Murid tidak ditemukan.", 404)
        if m.kelas != kelas or not m.active:
            raise AppError("MURID_NOT_IN_KELAS", f"{m.nama} bukan murid aktif kelas {kelas}.", 422)
        return m

    def set_catatan(self, actor: User, kelas: str, period: str, murid_id: str, catatan: str) -> dict:
        self._guru_only(actor, "Catatan raport")
        self._authorize(actor, kelas)
        self._need_raport(kelas)
        self._check_period(period)
        catatan = catatan.strip()
        if len(catatan) > MAX_CATATAN:
            raise AppError("VALIDATION_ERROR", f"Catatan maksimal {MAX_CATATAN} karakter.", 422)
        m = self._active_in(kelas, murid_id)
        with self.period_lock(period):
            row = self.repo.raport.get(period, murid_id)
            if row is not None and row.status == "final":
                self.assert_open(period, [murid_id])
            new = (row.model_copy(update={"catatan_guru": catatan, "kelas": kelas}) if row is not None
                   else Raport(period=period, murid_id=murid_id, kelas=kelas, level_awal=m.level,
                               level_akhir=m.level, catatan_guru=catatan))
            if new != row:
                self.repo.raport.upsert_many([new])
        return {"murid_id": murid_id, "period": period, "catatan_guru": catatan, "status": "draft"}

    # -- finalisasi --------------------------------------------------------------------------------------------

    def finalize(self, actor: User, kelas: str, period: str, murid_ids: list[str] | None = None) -> dict:
        """Finalisasi raport murid-murid ini (None = semua murid aktif yang belum final). Semua atau tidak sama
        sekali: bila satu murid tidak bisa difinalisasi, tidak ada yang ditulis."""
        self._guru_only(actor, "Finalisasi raport")
        self._authorize(actor, kelas)
        self._need_raport(kelas)
        self._check_period(period)
        if murid_ids is not None:
            if not murid_ids:
                raise AppError("VALIDATION_ERROR", "Pilih murid yang akan difinalisasi.", 422)
            if len(set(murid_ids)) != len(murid_ids):
                raise AppError("VALIDATION_ERROR", "Murid yang sama muncul lebih dari sekali.", 422)
            for mid in murid_ids:
                self._active_in(kelas, mid)
        now = self.clock()
        with self.period_lock(period):
            active = [m.murid_id for m in self.repo.murid.list(kelas, include_inactive=False)]
            done = {r.murid_id for r in self.finals(period, active)}
            if murid_ids is None:
                targets = [mid for mid in active if mid not in done]
                if not targets:
                    raise AppError("NOTHING_TO_FINALIZE", "Semua raport bulan ini sudah final.", 409)
            else:
                already = [mid for mid in murid_ids if mid in done]
                if already:
                    self.assert_open(period, already)  # pesan berisi nama murid
                targets = list(murid_ids)
            names = {m.murid_id: m.nama for m in self.repo.murid.list(kelas, include_inactive=True)}
            later = self._later_finals(period, targets)
            if later:
                who = ", ".join(sorted({names.get(r.murid_id, r.murid_id) for r in later}))
                raise AppError("LATER_FINAL", f"Raport bulan sesudahnya sudah final ({who}). Buka kembali raport "
                               "terbaru dulu.", 409, periods=sorted({r.period for r in later}))
            running = self.repo.ujian.list(UjianFilter(period=period, murid_ids=targets, status="berjalan"))
            if running:
                who = ", ".join(sorted({names.get(u.murid_id, u.murid_id) for u in running}))
                raise AppError("EXAM_IN_PROGRESS", f"Ujian {who} masih berjalan. Selesaikan atau batalkan dulu "
                               "sebelum finalisasi.", 409)
            _, live = self._live(kelas, period, set(targets))
            old = {x.murid_id: x for x in self.repo.raport.list(period=period, murid_ids=targets)}
            murid = {m.murid_id: m for m in self.repo.murid.list(kelas, include_inactive=False)}
            rows, naik = [], []
            for mid in targets:
                data = live[mid]
                awal, akhir = data["level"]["awal"], data["level"]["akhir"]
                rows.append(Raport(period=period, murid_id=mid, kelas=kelas, level_awal=awal, level_akhir=akhir,
                                   naik=akhir > awal, catatan_guru=data["catatan_guru"], status="final",
                                   finalized_at=now, finalized_by=actor.user_id,
                                   snapshot_json=json.dumps(data, ensure_ascii=False, sort_keys=True)))
                if akhir > awal:
                    naik.append((murid[mid], akhir))
            self.repo.raport.upsert_many(rows)
            for m, akhir in naik:
                self.repo.murid.update(m.model_copy(update={"level": akhir}))
        for r in rows:
            audit.record(self.repo, now, actor.user_id, "raport.finalize", "raport", f"{period}/{r.murid_id}",
                         _shown(old.get(r.murid_id)), _shown(r))
        for m, akhir in naik:
            audit.record(self.repo, now, actor.user_id, "murid.level", "murid", m.murid_id, {"level": m.level},
                         {"level": akhir}, f"Naik level otomatis: raport {period_label(period)} final")
        return {"period": period, "final": [r.murid_id for r in rows], "naik": [m.murid_id for m, _ in naik],
                "counts": {"final": len(rows), "naik": len(naik)}}

    # -- buka kembali ------------------------------------------------------------------------------------------

    def reopen(self, actor: User, kelas: str, period: str, reason: str, murid_ids: list[str] | None = None) -> dict:
        """Kembalikan raport final ke draft (None = semua yang final di kelas itu bulan itu). Kenaikan level bulan itu
        dibatalkan: level kembali ke `level_awal` bila belum diubah sejak finalisasi; bila admin sudah mengubahnya
        manual, level dibiarkan (dilaporkan di `level_tidak_dikembalikan` dan audit)."""
        self._authorize(actor, kelas)
        reason = reason.strip()
        if not reason:
            raise AppError("REASON_REQUIRED", "Alasan wajib diisi untuk membuka kembali raport.", 422)
        if len(reason) > 500:
            raise AppError("VALIDATION_ERROR", "Alasan terlalu panjang.", 422)
        now = self.clock()
        with self.period_lock(period):
            finals = {r.murid_id: r for r in self.finals(period, kelas=kelas)}
            if murid_ids is None:
                targets = list(finals.values())
            else:
                missing = [mid for mid in murid_ids if mid not in finals]
                if missing:
                    raise AppError("NOT_FINAL", "Raport murid itu belum final, jadi tidak perlu dibuka kembali.", 409,
                                   murid_ids=missing)
                targets = [finals[mid] for mid in dict.fromkeys(murid_ids)]
            if not targets:
                raise AppError("NOT_FINAL", "Belum ada raport final di kelas ini bulan itu.", 409)
            from core.raport_semester import semester_finals_covering

            sem = semester_finals_covering(self.repo, period, [r.murid_id for r in targets])
            if sem:
                nama = sorted({s.nama for s, _ in sem})
                raise AppError("SEMESTER_FINAL", f"Raport {period_label(period)} sudah dirangkum di raport semester "
                               f"{', '.join(nama)} yang final. Buka kembali raport semester itu dulu.", 409)
            later = self._later_finals(period, [r.murid_id for r in targets])
            if later:
                ps = sorted({r.period for r in later})
                raise AppError("LATER_FINAL", f"Raport {', '.join(period_label(p) for p in ps)} sudah final. Buka "
                               "kembali raport bulan terbaru dulu, karena level murid berlanjut dari bulan ke bulan.",
                               409, periods=ps)
            rows, reverted, kept = [], [], []
            for r in targets:
                rows.append(r.model_copy(update={"status": "draft"}))
                if r.level_akhir == r.level_awal:
                    continue
                m = self.repo.murid.get(r.murid_id)
                if m is None:
                    continue
                if m.level == r.level_akhir:
                    reverted.append((m, r.level_awal))
                else:
                    kept.append((m, r))
            self.repo.raport.upsert_many(rows)
            for m, lv in reverted:
                self.repo.murid.update(m.model_copy(update={"level": lv}))
        for old, new in zip(targets, rows, strict=True):
            note = next((f" Level tidak dikembalikan: sudah diubah menjadi {m.level} sejak finalisasi."
                         for m, r in kept if r.murid_id == old.murid_id), "")
            audit.record(self.repo, now, actor.user_id, "raport.reopen", "raport", f"{period}/{old.murid_id}",
                         _shown(old), _shown(new), reason + note)
        for m, lv in reverted:
            audit.record(self.repo, now, actor.user_id, "murid.level", "murid", m.murid_id, {"level": m.level},
                         {"level": lv}, f"Kenaikan level dibatalkan: raport {period_label(period)} dibuka kembali — "
                         f"{reason}")
        return {"period": period, "draft": [r.murid_id for r in rows],
                "level_dikembalikan": [m.murid_id for m, _ in reverted],
                "level_tidak_dikembalikan": [{"murid_id": m.murid_id, "nama": m.nama, "level": m.level,
                                              "level_akhir_raport": r.level_akhir} for m, r in kept]}

    # -- PDF & ZIP ----------------------------------------------------------------------------------------------

    def pdf(self, actor: User, kelas: str, period: str, murid_id: str) -> tuple[str, bytes]:
        from core.raport_pdf import build_raport_pdf

        e = self.entry(actor, kelas, period, murid_id)
        return raport_filename(e, period), build_raport_pdf(e, self.clock())

    def _all_entries(self, actor: User, kelas: str, period: str) -> tuple[list[dict], str]:
        self._authorize(actor, kelas)
        self._need_raport(kelas)
        self._check_period(period)
        items = self._entries(kelas, period)
        if not items:
            raise AppError("RAPORT_NOT_FOUND", "Belum ada murid di kelas ini.", 404)
        return items, "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in kelas)

    def zip(self, actor: User, kelas: str, period: str) -> tuple[str, bytes]:
        from core.raport_pdf import build_raport_zip

        items, safe = self._all_entries(actor, kelas, period)
        return f"raport-{period}-{safe}.zip", build_raport_zip([(raport_filename(e, period), e) for e in items],
                                                              self.clock())

    def pdf_semua(self, actor: User, kelas: str, period: str) -> tuple[str, bytes]:
        """Raport semua murid kelas dalam satu PDF (tiap murid mulai di halaman baru)."""
        from core.raport_pdf import build_raport_bundle

        items, safe = self._all_entries(actor, kelas, period)
        return f"raport-{period}-{safe}-semua.pdf", build_raport_bundle(
            items, self.clock(), title=f"Raport {kelas} {period_label(period)}")

    # -- admin: status semua kelas ----------------------------------------------------------------------------

    def admin_status(self, period: str) -> dict:
        self._check_period(period)
        kelas = self.dashboard.raport_kelas()
        guru = self.repo.kelas.guru_map()
        users = {u.user_id: u.name for u in self.repo.users.list()}
        murid = self.repo.murid.list(include_inactive=False)
        rows = self.repo.raport.list(period=period)
        out = []
        for k in kelas:
            ids = {m.murid_id for m in murid if m.kelas == k}
            fin = [r for r in rows if r.status == "final" and (r.murid_id in ids or r.kelas == k)]
            fin_active = [r for r in fin if r.murid_id in ids]
            last = max((r.finalized_at for r in fin if r.finalized_at), default=None)
            out.append({"kelas": k, "guru": users.get(guru.get(k, ""), ""), "murid": len(ids),
                        "final": len(fin_active), "draft": len(ids) - len(fin_active),
                        "naik": sum(1 for r in fin if r.naik),
                        "status": "final" if ids and len(fin_active) == len(ids) else
                        ("sebagian" if fin_active else "draft"),
                        "finalized_at": to_iso(last) if last else None})
        return {"period": period, "period_label": period_label(period), "kelas": out}


def _shown(r: Raport | None) -> dict | None:
    if r is None:
        return None
    return {"status": r.status, "level_awal": r.level_awal, "level_akhir": r.level_akhir, "naik": r.naik,
            "finalized_at": to_iso(r.finalized_at) if r.finalized_at else None}


def raport_filename(entry: dict, period: str) -> str:
    nama = entry["data"]["murid"]["nama"]
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in nama.replace(" ", "-")).strip("_-") or "murid"
    return f"raport-{period}-{safe}-{entry['murid_id'][:6]}.pdf"


__all__ = ["LEVEL_MAX", "RaportService", "level_baru", "raport_filename"]
