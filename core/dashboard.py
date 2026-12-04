"""Dashboard pemantauan Tahfidz (tahap 4, blueprint §5): rekap bulanan per murid, status naik level, skor overall,
peringkat. Bagian atas = FUNGSI MURNI (tanpa I/O); `DashboardService` di bawah hanya mengumpulkan data.

Aturan nilai TIDAK dihitung ulang di sini: nilai efektif ziyadah, rata ziyadah, rata murajaah (opsi B) dan predikat
datang dari `core/tahfidz.py` + `core/grades.py`; nilai ujian dari `UjianService.final_scores`. Nilai akhir bulan
tetap tiga nilai terpisah (ujian, ziyadah, murajaah). **Skor overall hanya untuk urutan peringkat** — tidak ditampilkan
sebagai nilai raport. Tahap 5 (raport) memakai `DashboardService.rekap`.

Tahap 6: kelas non-Tahfidz yang dipasangi template modul umum punya dashboard sendiri (`umum_dashboard`): kehadiran
dan rata-rata kolom bertipe predikat (bobot 90/80/70/50), TANPA peringkat dan tidak ikut peringkat lintas kelas.
Kelas yang memiliki sesi Tahfidz tetap dashboard Tahfidz (+ blok `umum` bila bulan itu ada pertemuan modul umum).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from core import tahfidz
from core.grades import as_float, label, mean, predikat_of, round2
from core.models import AppError, Murid, User
from core.repo.base import Repository, UjianFilter
from core.setoran import HISTORY_DAYS, SetoranStore
from core.tahfidz import Evaluasi, SetoranRow
from core.timeutil import Clock, parse_period, period_bounds, period_label, wib_date
from core.ujian_service import UjianService
from core.umum import UmumStore

# --- konstanta aturan (blueprint §3.6, §5.1) ---------------------------------------------------------

BOBOT_UJIAN = Decimal("0.30")
BOBOT_ZIYADAH = Decimal("0.30")
BOBOT_MURAJAAH = Decimal("0.30")
BOBOT_HADIR = Decimal("0.10")
BOBOT_ZIYADAH_SEMENTARA = Decimal("0.45")  # sebelum ada ujian sama sekali di kelas
BOBOT_MURAJAAH_SEMENTARA = Decimal("0.45")
NAIK_MIN_NILAI = Decimal(80)  # ujian, rata ziyadah, rata murajaah
NAIK_MAX_TIDAK_HADIR = 2  # alpa + izin; sakit tidak dihitung
TREND_BULAN = 6  # panjang grafik per bulan di halaman detail murid

# mode skor overall
PENUH, SEMENTARA, BELUM_UJIAN = "penuh", "sementara", "belum_ujian"
# status naik level
NAIK_YA, NAIK_BELUM_UJIAN, NAIK_TIDAK = "ya", "belum_ujian", "tidak"


# --- kehadiran ---------------------------------------------------------------------------------------


def hadir_pct(hadir: int, izin: int, alpa: int) -> Decimal | None:
    """Persen hadir = H ÷ (H + I + A); sakit dikeluarkan dari penyebut (K9, blueprint §5.1). 2 desimal."""
    denom = hadir + izin + alpa
    return round2(Decimal(hadir) * 100 / denom) if denom else None


# --- kenaikan level (§3.6) ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Syarat:
    kode: str  # ujian | ziyadah | murajaah | kehadiran
    label: str
    nilai: Decimal | int | None
    lulus: bool | None  # None = belum bisa dinilai (ujian belum ada)


@dataclass(frozen=True)
class Naik:
    status: str  # ya | belum_ujian | tidak
    syarat: tuple[Syarat, ...]

    @property
    def gagal(self) -> tuple[str, ...]:
        return tuple(s.kode for s in self.syarat if s.lulus is False)


def level_eligibility(ujian: Decimal | None, ziyadah: Decimal | None, murajaah: Decimal | None,
                      alpa: int, izin: int) -> Naik:
    """Syarat naik 1 level: ujian ≥ 80, rata ziyadah ≥ 80, rata murajaah ≥ 80, alpa + izin ≤ 2.

    Status: ❌ `tidak` bila ada syarat yang gagal (ujian dihitung hanya bila sudah ada; nilai kosong = gagal, mis.
    sebulan hanya setoran ulang → tidak ada rata ziyadah); selain itu ⚠️ `belum_ujian` bila belum ada ujian final;
    selain itu ✅ `ya`.
    """
    def nilai_ok(v: Decimal | None) -> bool:
        return v is not None and v >= NAIK_MIN_NILAI

    tidak_hadir = alpa + izin
    syarat = (
        Syarat("ujian", "Ujian ≥ 80", ujian, None if ujian is None else nilai_ok(ujian)),
        Syarat("ziyadah", "Rata-rata ziyadah ≥ 80", ziyadah, nilai_ok(ziyadah)),
        Syarat("murajaah", "Rata-rata murajaah ≥ 80", murajaah, nilai_ok(murajaah)),
        Syarat("kehadiran", "Alpa + izin ≤ 2", tidak_hadir, tidak_hadir <= NAIK_MAX_TIDAK_HADIR),
    )
    n = Naik(NAIK_YA, syarat)
    if n.gagal:
        return Naik(NAIK_TIDAK, syarat)
    return Naik(NAIK_BELUM_UJIAN if ujian is None else NAIK_YA, syarat)


# --- skor overall (hanya untuk peringkat) ------------------------------------------------------------


def skor_penuh(ujian: Decimal | None, ziyadah: Decimal | None, murajaah: Decimal | None,
               pct_hadir: Decimal | None) -> Decimal:
    """30% ujian + 30% ziyadah + 30% murajaah + 10% kehadiran. Komponen kosong dihitung 0."""
    z = Decimal(0)
    return round2(BOBOT_UJIAN * (ujian or z) + BOBOT_ZIYADAH * (ziyadah or z)
                  + BOBOT_MURAJAAH * (murajaah or z) + BOBOT_HADIR * (pct_hadir or z))


def skor_sementara(ziyadah: Decimal | None, murajaah: Decimal | None, pct_hadir: Decimal | None) -> Decimal:
    """Sebelum ada ujian: 45% ziyadah + 45% murajaah + 10% kehadiran."""
    z = Decimal(0)
    return round2(BOBOT_ZIYADAH_SEMENTARA * (ziyadah or z) + BOBOT_MURAJAAH_SEMENTARA * (murajaah or z)
                  + BOBOT_HADIR * (pct_hadir or z))


# --- rekap per murid ---------------------------------------------------------------------------------


@dataclass
class MuridRekap:
    murid_id: str
    nama: str
    nis: str
    level: int
    hadir: int = 0
    sakit: int = 0
    izin: int = 0
    alpa: int = 0
    hadir_pct: Decimal | None = None
    ujian: Decimal | None = None
    ziyadah: Decimal | None = None
    n_ziyadah: int = 0
    baris_ziyadah: int = 0
    murajaah: Decimal | None = None
    murajaah_pr: Decimal | None = None
    murajaah_ulang: Decimal | None = None
    naik: Naik = field(default_factory=lambda: Naik(NAIK_BELUM_UJIAN, ()))
    skor_sementara: Decimal = Decimal(0)  # selalu dihitung: dasar urutan murid yang belum ujian
    overall: Decimal | None = None
    overall_mode: str = BELUM_UJIAN
    peringkat: int | None = None
    kelas: str = ""

    @property
    def pertemuan(self) -> int:
        """Pertemuan Tahfidz (setoran + tajwid) yang sudah diabsen untuk murid ini."""
        return self.hadir + self.sakit + self.izin + self.alpa

    @property
    def penyebut(self) -> int:
        """Penyebut persen hadir: sakit dikeluarkan."""
        return self.hadir + self.izin + self.alpa


def rekap_murid(murid: Murid, rows: Sequence[SetoranRow], ev: Evaluasi, ujian: Decimal | None,
                first, last, kelas: str = "") -> MuridRekap:
    """Rekap satu murid untuk satu rentang tanggal (satu bulan). `rows` & `ev` dari urutan pertemuan kelas."""
    c = Counter(r.status for r in rows if first <= r.date <= last and r.status)
    rk = tahfidz.ringkasan(rows, ev, first, last)
    pct = hadir_pct(c["H"], c["I"], c["A"])
    z, m = rk["ziyadah"]["nilai"], rk["murajaah"]["nilai"]
    return MuridRekap(
        murid_id=murid.murid_id, nama=murid.nama, nis=murid.nis, level=murid.level, kelas=kelas or murid.kelas,
        hadir=c["H"], sakit=c["S"], izin=c["I"], alpa=c["A"], hadir_pct=pct, ujian=ujian,
        ziyadah=z, n_ziyadah=rk["ziyadah"]["n"], baris_ziyadah=rk["ziyadah"]["baris"],
        murajaah=m, murajaah_pr=rk["murajaah"]["pr"], murajaah_ulang=rk["murajaah"]["ulang"],
        naik=level_eligibility(ujian, z, m, c["A"], c["I"]),
        skor_sementara=skor_sementara(z, m, pct),
        overall=skor_penuh(ujian, z, m, pct) if ujian is not None else None,
        overall_mode=PENUH if ujian is not None else BELUM_UJIAN,
    )


def _competition_ranks(keys: list) -> list[int]:
    """Peringkat gaya olahraga (1,1,3): kunci sama → peringkat sama. `keys` sudah urut terbaik → terburuk."""
    out: list[int] = []
    for i, k in enumerate(keys):
        out.append(out[-1] if i and k == keys[i - 1] else i + 1)
    return out


def rank_overall(rekaps: Iterable[MuridRekap]) -> tuple[list[MuridRekap], bool]:
    """Tetapkan `overall`, `overall_mode`, `peringkat` lalu kembalikan murid terurut + apakah semuanya 'sementara'.

    - Sekelas ada yang sudah ujian: murid berujian diurutkan menurut skor overall; skor sama persis (2 desimal, seperti
      yang tampil) → level tertinggi menang; skor & level sama → peringkat sama (seri). Murid belum ujian tidak
      diberi peringkat, ditaruh di bawah ("belum ujian"), urut skor sementara lalu level.
    - Belum ada satu pun ujian di kelas: semua memakai skor sementara (45/45/10), ditandai 'sementara', tetap
      diberi peringkat dengan aturan seri yang sama.
    """
    items = list(rekaps)
    sementara = bool(items) and all(r.ujian is None for r in items)
    if sementara:
        for r in items:
            r.overall, r.overall_mode = r.skor_sementara, SEMENTARA
    ranked = sorted((r for r in items if r.overall is not None), key=lambda r: (-r.overall, -r.level, r.nama.lower()))
    for r, p in zip(ranked, _competition_ranks([(r.overall, r.level) for r in ranked]), strict=True):
        r.peringkat = p
    rest = sorted((r for r in items if r.overall is None),
                  key=lambda r: (-r.skor_sementara, -r.level, r.nama.lower()))
    for r in rest:
        r.peringkat = None
    return ranked + rest, sementara


def papan(rekaps: Iterable[MuridRekap], kunci: str, limit: int = 3) -> list[dict]:
    """Papan peringkat per nilai: kunci ∈ ujian | ziyadah | murajaah | level. Nilai sama → peringkat sama; urutan
    tampil nilai → level → nama. Hanya yang peringkatnya ≤ limit (seri ikut tampil)."""
    def val(r: MuridRekap):
        return r.level if kunci == "level" else getattr(r, kunci)

    items = sorted((r for r in rekaps if val(r) is not None), key=lambda r: (-val(r), -r.level, r.nama.lower()))
    out = []
    for r, p in zip(items, _competition_ranks([val(r) for r in items]), strict=True):
        if p > limit:
            break
        v = val(r)
        out.append({"rank": p, "murid_id": r.murid_id, "nama": r.nama, "kelas": r.kelas, "level": r.level,
                    "nilai": v if kunci == "level" else as_float(v),
                    "predikat": None if kunci == "level" else predikat_of(v)})
    return out


def rata_kelas(values: Iterable[Decimal | None]) -> dict:
    """Rata-rata kelas = rata-rata dari rata-rata murid yang punya nilai (2 desimal) + predikat."""
    v = mean(x for x in values if x is not None)
    return {"nilai": as_float(v), "predikat": predikat_of(v) if v is not None else None,
            "label": label(predikat_of(v)) if v is not None else ""}


# --- serialisasi --------------------------------------------------------------------------------------


def _nilai(v: Decimal | None) -> dict:
    return {"nilai": as_float(v), "predikat": predikat_of(v) if v is not None else None}


def rekap_out(r: MuridRekap) -> dict:
    return {
        "murid_id": r.murid_id, "nama": r.nama, "nis": r.nis, "level": r.level, "kelas": r.kelas,
        "peringkat": r.peringkat, "overall": as_float(r.overall), "overall_mode": r.overall_mode,
        "skor_sementara": as_float(r.skor_sementara),
        "hadir": {"H": r.hadir, "S": r.sakit, "I": r.izin, "A": r.alpa, "pertemuan": r.pertemuan,
                  "penyebut": r.penyebut, "pct": as_float(r.hadir_pct)},
        "ujian": _nilai(r.ujian),
        "ziyadah": {**_nilai(r.ziyadah), "n": r.n_ziyadah, "baris": r.baris_ziyadah},
        "murajaah": {**_nilai(r.murajaah), "pr": as_float(r.murajaah_pr), "ulang": as_float(r.murajaah_ulang)},
        "naik": {"status": r.naik.status, "gagal": list(r.naik.gagal),
                 "syarat": [{"kode": s.kode, "label": s.label,
                             "nilai": as_float(s.nilai) if isinstance(s.nilai, Decimal) else s.nilai,
                             "lulus": s.lulus} for s in r.naik.syarat]},
    }


def shift_period(period: str, delta: int) -> str:
    y, m = parse_period(period)
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


# --- layanan ------------------------------------------------------------------------------------------


@dataclass
class KelasRekap:
    kelas: str
    period: str
    murid: list[MuridRekap]  # urut peringkat overall
    sementara: bool
    pertemuan: int  # jumlah pertemuan Tahfidz kelas di bulan itu
    ujian_selesai: int
    ujian_total: int


class DashboardService:
    def __init__(self, repo: Repository, clock: Clock, setoran: SetoranStore, ujian_svc: UjianService,
                 authorize: Callable[[User, str], None], umum: UmumStore | None = None) -> None:
        self.repo = repo
        self.clock = clock
        self.setoran = setoran
        self.ujian = ujian_svc
        self._authorize = authorize
        self.umum = umum

    # -- util ----------------------------------------------------------------------

    def is_tahfidz(self, kelas: str) -> bool:
        return any(j.active and j.modul == "tahfidz" for j in self.repo.jadwal.list(kelas))

    def _need_tahfidz(self, kelas: str) -> None:
        if not self.is_tahfidz(kelas):
            raise AppError("NOT_TAHFIDZ", f"Kelas {kelas} belum memakai modul Tahfidz.", 409)

    def is_umum(self, kelas: str) -> bool:
        """Kelas non-Tahfidz yang sesinya dipasangi template modul umum (bukan 'absensi saja')."""
        return not self.is_tahfidz(kelas) and any(
            j.active and j.modul == "template" and j.template_id for j in self.repo.jadwal.list(kelas))

    def raport_kelas(self) -> list[str]:
        """Kelas aktif yang punya dashboard & raport: Tahfidz + modul umum (tanpa peringkat lintas kelas)."""
        return [k.name for k in self.repo.meta.list_items("kelas")
                if k.active and (self.is_tahfidz(k.name) or self.is_umum(k.name))]

    def tahfidz_kelas(self) -> list[str]:
        """Kelas aktif yang punya sesi Tahfidz — satu-satunya yang boleh dibandingkan lintas kelas."""
        return [k.name for k in self.repo.meta.list_items("kelas") if k.active and self.is_tahfidz(k.name)]

    # -- rekap (dipakai dashboard guru/admin, ringkasan admin, dan raport tahap 5) ------

    def rekap(self, kelas: str, period: str) -> KelasRekap:
        """Rekap + peringkat seluruh murid aktif kelas untuk satu bulan. Tanpa pemeriksaan hak akses."""
        first, last = period_bounds(period)
        murid = self.repo.murid.list(kelas, include_inactive=False)
        tl = self.setoran.timeline(kelas, first - timedelta(days=HISTORY_DAYS))
        ids = [m.murid_id for m in murid]
        nilai = self.ujian.final_scores(ids, period) if ids else {}
        rekaps = []
        for m in murid:
            rows = tl.rows(m.murid_id)
            rekaps.append(rekap_murid(m, rows, tahfidz.evaluate_setoran(rows), nilai.get(m.murid_id), first, last,
                                      kelas))
        ordered, sementara = rank_overall(rekaps)
        n_pert = sum(1 for p in tl.perts if first <= p.date <= last)
        return KelasRekap(kelas, period, ordered, sementara, n_pert, sum(1 for r in rekaps if r.ujian is not None),
                          len(rekaps))

    @staticmethod
    def ringkas(rk: KelasRekap) -> dict:
        """Kartu ringkas satu kelas (dipakai dashboard & kartu admin)."""
        denom = sum(r.penyebut for r in rk.murid)
        pct = round2(Decimal(sum(r.hadir for r in rk.murid)) * 100 / denom) if denom else None
        return {
            "murid": len(rk.murid), "pertemuan": rk.pertemuan, "hadir_pct": as_float(pct),
            "ziyadah": rata_kelas(r.ziyadah for r in rk.murid), "murajaah": rata_kelas(r.murajaah for r in rk.murid),
            "ujian": rata_kelas(r.ujian for r in rk.murid),
            "ujian_selesai": rk.ujian_selesai, "ujian_total": rk.ujian_total,
            "siap_naik": sum(1 for r in rk.murid if r.naik.status == NAIK_YA),
            "belum_ujian": rk.ujian_total - rk.ujian_selesai, "sementara": rk.sementara,
        }

    # -- dashboard kelas ----------------------------------------------------------------

    def umum_block(self, kelas: str, period: str) -> dict:
        """Ringkasan modul umum satu kelas untuk satu bulan: kehadiran + rata-rata kolom predikat per murid & kelas."""
        murid = sorted(self.repo.murid.list(kelas, include_inactive=False), key=lambda m: (m.nama.lower(), m.murid_id))
        rk = self.umum.rekap(kelas, period, [m.murid_id for m in murid])
        rows = []
        for m in murid:
            r = rk["murid"][m.murid_id]
            rows.append({"murid_id": m.murid_id, "nama": m.nama, "nis": m.nis, "level": m.level,
                         "hadir": r["hadir"], "nilai": r["nilai"], "terisi": len(r["ringkasan"])})
        h = sum(r["hadir"]["H"] for r in rows)
        denom = sum(r["hadir"]["penyebut"] for r in rows)
        kolom = []
        for k in rk["kolom"]:
            per = [Decimal(str(r["nilai"][k["key"]]["nilai"])) for r in rows if k["key"] in r["nilai"]]
            kolom.append({**k, "rata": rata_kelas(per), "murid_ternilai": len(per)})
        return {
            "pertemuan": rk["pertemuan_n"], "murid": len(rows),
            "hadir_pct": as_float(round2(Decimal(h) * 100 / denom)) if denom else None,
            "kolom": kolom, "kolom_kelas": rk["kelas"]["nilai"], "ringkasan_kelas": rk["kelas"]["ringkasan"],
            "daftar_pertemuan": rk["pertemuan"], "baris": rows,
        }

    def kelas_dashboard(self, actor: User, kelas: str, period: str) -> dict:
        self._authorize(actor, kelas)
        if self.is_umum(kelas):
            return {"kelas": kelas, "period": period, "period_label": period_label(period), "tahfidz": False,
                    "umum": self.umum_block(kelas, period)}
        self._need_tahfidz(kelas)
        rk = self.rekap(kelas, period)
        top = [r for r in rk.murid if r.peringkat is not None][:3]
        blok = self.umum_block(kelas, period) if self.umum is not None else None
        return {**({"umum": blok} if blok and blok["pertemuan"] else {}),
            "kelas": kelas, "period": period, "period_label": period_label(period),
            "tahfidz": True, "ringkasan": self.ringkas(rk), "sementara": rk.sementara,
            "overall_top": [{"peringkat": r.peringkat, "murid_id": r.murid_id, "nama": r.nama,
                             "overall": as_float(r.overall), "overall_mode": r.overall_mode} for r in top],
            "papan": {k: papan(rk.murid, k, 3) for k in ("ujian", "ziyadah", "murajaah", "level")},
            "murid": [rekap_out(r) for r in rk.murid],
        }

    # -- detail murid -------------------------------------------------------------------

    def _level_riwayat(self, murid_id: str) -> list[dict]:
        out = []
        for e in self.repo.audit.recent(5000):
            if e.entity != "murid" or e.entity_id != murid_id or e.action not in ("murid.create", "murid.level"):
                continue
            try:
                before, after = json.loads(e.before_json or "{}"), json.loads(e.after_json or "{}")
            except ValueError:
                continue
            ke = after.get("level")
            if ke is None:
                continue
            out.append({"date": wib_date(e.ts).isoformat(), "dari": before.get("level"), "ke": ke,
                        "alasan": e.reason or ("Level awal" if e.action == "murid.create" else ""),
                        "awal": e.action == "murid.create"})
        out.reverse()  # terlama → terbaru
        return out

    def murid_profil(self, actor: User, kelas: str, murid_id: str, period: str) -> dict:
        """Detail murid: rekap bulan itu + peringkat, riwayat level, tren per bulan, riwayat ujian, kalender kehadiran,
        dan daftar setoran dengan nilai guru → nilai efektif beserta alasannya."""
        self._authorize(actor, kelas)
        self._need_tahfidz(kelas)
        m = self.repo.murid.get(murid_id)
        if m is None:
            raise AppError("MURID_NOT_FOUND", "Murid tidak ditemukan.", 404)
        if m.kelas != kelas:
            raise AppError("MURID_NOT_IN_KELAS", f"{m.nama} bukan murid kelas {kelas}.", 404)
        first, last = period_bounds(period)
        rk = self.rekap(kelas, period)
        mine = next((r for r in rk.murid if r.murid_id == murid_id), None)

        # tren: TREND_BULAN bulan berakhir di periode ini (satu kali baca riwayat)
        periods = [shift_period(period, -i) for i in range(TREND_BULAN - 1, -1, -1)]
        tl = self.setoran.timeline(kelas, period_bounds(periods[0])[0] - timedelta(days=HISTORY_DAYS))
        rows = tl.rows(murid_id)
        ev = tahfidz.evaluate_setoran(rows)
        finals = sorted((u for u in self.repo.ujian.list(UjianFilter(murid_ids=[murid_id], status="final"))
                         if u.nilai is not None), key=lambda u: (u.period, u.created_at))
        by_period = {u.period: u.nilai for u in finals}
        bulanan = []
        for p in periods:
            f, l = period_bounds(p)
            r = rekap_murid(m, rows, ev, by_period.get(p), f, l, kelas)
            bulanan.append({"period": p, "label": period_label(p), "ziyadah": as_float(r.ziyadah),
                            "murajaah": as_float(r.murajaah), "ujian": as_float(r.ujian),
                            "hadir_pct": as_float(r.hadir_pct), "pertemuan": r.pertemuan})
        rata_ujian = mean(u.nilai for u in finals)

        names = {d.code: d.name for d in self.repo.meta.list_session_defs()}
        kalender = [{"date": p.date.isoformat(), "code": p.code, "session_name": names.get(p.code, p.code),
                     "mode": p.mode, "status": r.status}
                    for p, r in zip(tl.perts, rows, strict=True) if first <= p.date <= last]
        detail = self.setoran.history(kelas, m, first, last)
        return {
            "murid": {"murid_id": m.murid_id, "nama": m.nama, "nis": m.nis, "kelas": m.kelas, "level": m.level},
            "kelas": kelas, "period": period, "period_label": period_label(period),
            "rekap": rekap_out(mine) if mine else None, "sementara": rk.sementara,
            "jumlah_murid": len(rk.murid), "level_riwayat": self._level_riwayat(murid_id),
            "bulanan": bulanan,
            "ujian": {"rata": as_float(rata_ujian), "predikat": predikat_of(rata_ujian) if rata_ujian is not None
                      else None,
                      "riwayat": [{"ujian_id": u.ujian_id, "period": u.period, "label": period_label(u.period),
                                   "date": u.date.isoformat(), "nilai": as_float(u.nilai),
                                   "predikat": predikat_of(u.nilai), "jumlah_soal": u.jumlah_soal} for u in finals]},
            "kalender": kalender, **detail,
        }

    # -- admin: kartu per kelas + peringkat lintas kelas Tahfidz -------------------------

    def admin_overview(self, period: str, cards: list[dict]) -> dict:
        """Tambahkan `tahfidz` (ringkasan bulan) ke tiap kartu kelas Tahfidz; kembalikan peringkat lintas kelas
        (hanya antar kelas Tahfidz — blueprint §5.3) berisi top 10 overall, ujian, ziyadah, murajaah, level."""
        names = set(self.tahfidz_kelas())
        pool: list[MuridRekap] = []
        for card in cards:
            blok = (self.umum_block(card["name"], period)
                    if self.umum is not None and (self.is_umum(card["name"]) or card["name"] in names) else None)
            if blok is not None and card["name"] in names and not blok["pertemuan"]:
                blok = None  # kelas Tahfidz: blok modul umum hanya bila bulan itu ada pertemuan modul umum
            card["umum"] = blok
            if card["name"] not in names:
                card["tahfidz"] = None
                continue
            rk = self.rekap(card["name"], period)
            card["tahfidz"] = self.ringkas(rk)
            pool.extend(rk.murid)
        # Overall lintas kelas hanya membandingkan skor penuh (berujian); skor sementara hanya dipakai bila tidak ada
        # satu pun murid berujian di seluruh kelas Tahfidz.
        penuh = [r for r in pool if r.overall_mode == PENUH]
        sementara = not penuh
        base = [r for r in pool] if sementara else penuh
        if sementara:
            for r in base:
                r.overall, r.overall_mode = r.skor_sementara, SEMENTARA
        ordered = sorted((r for r in base if r.overall is not None), key=lambda r: (-r.overall, -r.level,
                                                                                    r.nama.lower()))
        overall = []
        for r, p in zip(ordered, _competition_ranks([(r.overall, r.level) for r in ordered]), strict=True):
            if p > 10:
                break
            overall.append({"rank": p, "murid_id": r.murid_id, "nama": r.nama, "kelas": r.kelas, "level": r.level,
                            "nilai": as_float(r.overall), "predikat": None})
        return {
            "kelas_tahfidz": sorted(names), "sementara": sementara,
            "peringkat": {"overall": overall, **{k: papan(pool, k, 10) for k in
                                                 ("ujian", "ziyadah", "murajaah", "level")}},
        }


__all__ = [
    "BELUM_UJIAN", "NAIK_BELUM_UJIAN", "NAIK_TIDAK", "NAIK_YA", "PENUH", "SEMENTARA", "DashboardService",
    "KelasRekap", "MuridRekap", "Naik", "Syarat", "hadir_pct", "level_eligibility", "papan", "rank_overall", "rata_kelas", "rekap_murid", "rekap_out", "shift_period", "skor_penuh", "skor_sementara",
]
