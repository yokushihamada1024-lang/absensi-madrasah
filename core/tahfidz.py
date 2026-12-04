"""Logika nilai Tahfidz — FUNGSI MURNI (tanpa I/O), blueprint §3.1.1, §3.3, §3.4, §3.7.

Yang disimpan hanya input mentah guru (baris, nilai guru, level_snapshot, PR); nilai efektif, target, status PR
"diganti", dan rata-rata selalu dihitung ulang di sini. Akibatnya koreksi di H+1 otomatis memperbarui H.

Istilah:
- **minimal** = level murid saat pertemuan (level_snapshot), dalam baris.
- **"besok" (H+1)** = pertemuan setoran berikutnya di kelas itu di mana murid menyetor **ziyadah**. Pertemuan
  tajwid, pertemuan saat murid setoran ulang, dan pertemuan yang isiannya belum lengkap (murid belum diabsen, atau
  hadir tetapi nilai ziyadah belum diisi) dilewati. Murid **tidak hadir** (S/I/A) di pertemuan setoran berikutnya →
  nilai H Maqbul final.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from core.grades import label, mean_predikat, predikat_of, round2
from core.models import AppError, MurajaahPR

# --- takaran: juz · lembar · halaman · baris (§3.1.1) ---------------------------------------------

BARIS_PER_HALAMAN = 15
BARIS_PER_LEMBAR = 30  # 2 halaman
BARIS_PER_JUZ = 300  # 10 lembar
MAX_JUZ = 30  # batas kewajaran: satu mushaf
ZIYADAH = "ziyadah"  # kolom lembar (tanpa batas) · halaman 0–1 · baris 0–14, tanpa juz
MURAJAAH = "murajaah"  # PR murajaah & setoran ulang: juz · lembar 0–9 · halaman 0–1 · baris 0–14


@dataclass(frozen=True)
class Takaran:
    juz: int = 0
    lembar: int = 0
    halaman: int = 0
    baris: int = 0

    def as_dict(self) -> dict[str, int]:
        return {"juz": self.juz, "lembar": self.lembar, "halaman": self.halaman, "baris": self.baris}


def kind_for(jenis: str) -> str:
    """Jenis setoran → aturan kolom takaran."""
    return ZIYADAH if jenis == "ziyadah" else MURAJAAH


def _bad(msg: str) -> AppError:
    return AppError("VALIDATION_ERROR", msg, 422)


def to_baris(t: Takaran, kind: str) -> int:
    """Takaran → total baris, dengan validasi batas kolom. Contoh: 1 lembar 1 halaman 4 baris = 49."""
    if min(t.juz, t.lembar, t.halaman, t.baris) < 0:
        raise _bad("Jumlah tidak boleh negatif.")
    if t.baris > BARIS_PER_HALAMAN - 1:
        raise _bad(f"Baris maksimal 14 — {t.baris} baris = isi {t.baris // 15} halaman {t.baris % 15} baris.")
    if t.halaman > 1:
        raise _bad(f"Halaman maksimal 1 — {t.halaman} halaman = isi {t.halaman // 2} lembar "
                   f"{t.halaman % 2} halaman.")
    if kind == ZIYADAH:
        if t.juz:
            raise _bad("Ziyadah tidak memakai juz — isi dalam lembar.")
        if t.lembar > MAX_JUZ * 10:
            raise _bad("Jumlah ziyadah tidak wajar (lebih dari satu mushaf).")
    else:
        if t.lembar > 9:
            raise _bad(f"Lembar maksimal 9 — {t.lembar} lembar = isi {t.lembar // 10} juz {t.lembar % 10} lembar.")
        if t.juz > MAX_JUZ:
            raise _bad(f"Juz maksimal {MAX_JUZ}.")
    return t.juz * BARIS_PER_JUZ + t.lembar * BARIS_PER_LEMBAR + t.halaman * BARIS_PER_HALAMAN + t.baris


def split_baris(total: int, kind: str) -> Takaran:
    """Total baris → takaran untuk tampilan (ziyadah tanpa juz)."""
    if total < 0:
        raise ValueError("total baris negatif")
    rest = total
    juz = 0
    if kind != ZIYADAH:
        juz, rest = divmod(rest, BARIS_PER_JUZ)
    lembar, rest = divmod(rest, BARIS_PER_LEMBAR)
    halaman, baris = divmod(rest, BARIS_PER_HALAMAN)
    return Takaran(juz, lembar, halaman, baris)


def format_takaran(total: int, kind: str) -> str:
    """'1 lembar 1 halaman 4 baris'; nol dihilangkan; '0 baris' bila kosong."""
    t = split_baris(total, kind)
    parts = [f"{v} {k}" for k, v in (("juz", t.juz), ("lembar", t.lembar), ("halaman", t.halaman),
                                       ("baris", t.baris)) if v]
    return " ".join(parts) or "0 baris"


# --- nilai efektif ziyadah: minimal baris, auto-Maqbul, konversi (§3.3) ----------------------------


@dataclass(frozen=True)
class SetoranRow:
    """Satu pertemuan Tahfidz di kelas itu, dilihat dari satu murid. Urutkan menurut waktu pertemuan."""

    pertemuan_id: str
    date: date
    mode: str  # 'setoran' | 'tajwid'
    status: str | None  # H/S/I/A; None = murid belum diabsen di pertemuan ini
    jenis: str | None = None  # 'ziyadah' | 'ulang'; None = belum ada isian setoran
    baris: int = 0
    nilai: str | None = None  # nilai guru untuk setoran (ziyadah atau setoran ulang)
    level: int = 1  # level_snapshot = minimal baris
    nilai_murajaah: str | None = None  # nilai gabungan PR1–3

    @property
    def hadir_setoran(self) -> bool:
        return self.mode == "setoran" and self.status == "H"

    @property
    def is_ziyadah(self) -> bool:
        """Dihitung sebagai setoran ziyadah (ikut aturan minimal & 'besok')."""
        return self.hadir_setoran and self.jenis == "ziyadah" and self.nilai is not None


# status nilai efektif
CUKUP = "cukup"  # baris ≥ minimal → nilai guru
RASIB = "rasib"  # kurang & Rasib → Rasib, tidak bisa dikonversi
MENUNGGU = "menunggu"  # kurang & bukan Rasib → Maqbul otomatis, menunggu setoran ziyadah berikutnya
DIKONVERSI = "dikonversi"  # H+1 ≥ target & Jayyid/Mumtaz → nilai efektif H+1
MAQBUL_FINAL = "maqbul_final"


def _dm(d: date) -> str:
    return f"{d.day:02d}/{d.month:02d}"


@dataclass
class ZiyadahEval:
    pertemuan_id: str
    date: date
    baris: int
    minimal: int
    kurang_kemarin: int  # kekurangan setoran ziyadah sebelumnya yang harus ditebus di sini
    target: int  # minimal + kurang_kemarin
    nilai_guru: str
    nilai_efektif: str
    status: str
    kurang: int  # kekurangan pertemuan ini terhadap minimalnya sendiri (0 bila cukup)
    alasan: str = ""
    ref_date: date | None = None  # tanggal yang memutuskan konversi / Maqbul final

    @property
    def auto(self) -> bool:
        """Nilai efektif Maqbul karena kurang dari minimal (bukan pilihan guru)."""
        return self.status in (MENUNGGU, DIKONVERSI, MAQBUL_FINAL)

    @property
    def below_target(self) -> bool:
        return self.baris < self.target


@dataclass(frozen=True)
class Carry:
    """Kekurangan yang terbawa ke setoran ziyadah berikutnya (0 = tidak ada)."""

    kurang: int = 0
    dari: date | None = None  # tanggal setoran yang kurang


@dataclass
class Evaluasi:
    ziyadah: list[ZiyadahEval] = field(default_factory=list)
    carry_at: dict[str, Carry] = field(default_factory=dict)  # per pertemuan_id: carry SEBELUM pertemuan itu
    carry_end: Carry = field(default_factory=Carry)  # carry setelah pertemuan terakhir

    @property
    def by_id(self) -> dict[str, ZiyadahEval]:
        return {z.pertemuan_id: z for z in self.ziyadah}

    def carry_before(self, pertemuan_id: str | None) -> Carry:
        """Carry yang berlaku di pertemuan ini; pertemuan yang belum ada → carry terakhir."""
        if pertemuan_id is not None and pertemuan_id in self.carry_at:
            return self.carry_at[pertemuan_id]
        return self.carry_end


def evaluate_setoran(rows: Sequence[SetoranRow]) -> Evaluasi:
    """Nilai efektif ziyadah seorang murid di satu kelas, dari urutan pertemuan (lama → baru).

    Aturan pertemuan ziyadah H (nilai guru G, total baris b, minimal m):
    1. b ≥ m → efektif G.
    2. b < m dan G Rasib → Rasib, tidak bisa dikonversi (tidak membawa kekurangan).
    3. b < m dan G bukan Rasib → Maqbul otomatis, kurang d = m − b, menunggu H+1 dengan target m' + d.
       H+1 b' ≥ m' + d dan efektif H+1 Jayyid/Mumtaz → H dikonversi jadi efektif H+1; selain itu Maqbul final.
       Murid tidak hadir di pertemuan setoran berikutnya → Maqbul final. Kekurangan tidak menumpuk: target H+2
       hanya memakai kekurangan H+1 sendiri (terhadap minimalnya, bukan targetnya).
    """
    ev = Evaluasi()
    pending: ZiyadahEval | None = None
    for r in rows:
        ev.carry_at[r.pertemuan_id] = Carry(pending.kurang, pending.date) if pending else Carry()
        if r.mode != "setoran" or r.status is None:
            continue  # pertemuan tajwid / murid belum diabsen: dilewati
        if r.status != "H":
            if pending is not None:
                pending.status = MAQBUL_FINAL
                pending.ref_date = r.date
                pending.alasan = (f"Maqbul otomatis (kurang {pending.kurang} baris); tidak hadir di setoran "
                                  f"berikutnya {_dm(r.date)} → Maqbul final")
                pending = None
            continue
        if not r.is_ziyadah:
            continue  # setoran ulang / nilai belum diisi: dilewati dalam aturan "besok"
        g = r.nilai
        assert g is not None
        m = r.level
        d_in = pending.kurang if pending else 0
        target = m + d_in
        if r.baris >= m:
            z = ZiyadahEval(r.pertemuan_id, r.date, r.baris, m, d_in, target, g, g, CUKUP, 0,
                            f"{r.baris} baris ≥ minimal {m}")
        elif g == "rasib":
            k = m - r.baris
            z = ZiyadahEval(r.pertemuan_id, r.date, r.baris, m, d_in, target, g, "rasib", RASIB, k,
                            f"Rasib: kurang {k} baris dari minimal {m}, tidak bisa dikonversi")
        else:
            k = m - r.baris
            z = ZiyadahEval(r.pertemuan_id, r.date, r.baris, m, d_in, target, g, "maqbul", MENUNGGU, k,
                            f"Maqbul otomatis (kurang {k} baris dari minimal {m}); menunggu setoran ziyadah "
                            "berikutnya")
        if pending is not None:
            p, when = pending, _dm(r.date)
            p.ref_date = r.date
            if r.baris >= target and z.nilai_efektif in ("jayyid", "mumtaz"):
                p.status, p.nilai_efektif = DIKONVERSI, z.nilai_efektif
                p.alasan = f"Maqbul otomatis (kurang {p.kurang} baris), dikonversi jadi {label(z.nilai_efektif)} {when}"
            else:
                p.status = MAQBUL_FINAL
                why = (f"setoran {when} {r.baris} dari target {target} baris" if r.baris < target
                       else f"setoran {when} bernilai {label(z.nilai_efektif)}")
                p.alasan = f"Maqbul otomatis (kurang {p.kurang} baris); {why} → Maqbul final"
        ev.ziyadah.append(z)
        pending = z if z.status == MENUNGGU else None
    ev.carry_end = Carry(pending.kurang, pending.date) if pending else Carry()
    return ev


def target_info(ev: Evaluasi, pertemuan_id: str | None, minimal: int) -> dict:
    """'minimal X · target Y (kurang kemarin Z)' untuk pertemuan ini. `minimal` dipakai bila murid belum
    menyetor ziyadah di pertemuan ini (level murid sekarang)."""
    z = ev.by_id.get(pertemuan_id or "")
    if z is not None:
        minimal = z.minimal
    c = ev.carry_before(pertemuan_id)
    return {"minimal": minimal, "kurang_kemarin": c.kurang, "target": minimal + c.kurang,
            "kurang_dari": c.dari.isoformat() if c.dari else None}


# --- rata-rata (§3.6, §3.7) -------------------------------------------------------------------------


def rata_ziyadah(evals: Iterable[ZiyadahEval]) -> Decimal | None:
    """Rata-rata bobot nilai efektif ziyadah (yang masih menunggu konversi dihitung Maqbul)."""
    return mean_predikat(z.nilai_efektif for z in evals)


@dataclass(frozen=True)
class RataMurajaah:
    pr: Decimal | None  # rata-rata bobot nilai PR murajaah
    ulang: Decimal | None  # rata-rata bobot nilai setoran ulang
    nilai: Decimal | None  # opsi B: (pr + ulang) / 2, atau salah satunya bila yang lain tidak ada
    n_pr: int = 0
    n_ulang: int = 0

    @property
    def predikat(self) -> str | None:
        return predikat_of(self.nilai) if self.nilai is not None else None


def rata_murajaah(nilai_pr: Iterable[str], nilai_ulang: Iterable[str]) -> RataMurajaah:
    """Opsi B (§3.7): rata-rata dari dua rata-rata. Tiap rata-rata dibulatkan 2 desimal dulu (angka yang tampil
    di rincian raport), lalu dirata-rata dan dibulatkan lagi. Contoh: PR 80 + ulang 90 → 85."""
    pr_list, ulang_list = list(nilai_pr), list(nilai_ulang)
    pr, ulang = mean_predikat(pr_list), mean_predikat(ulang_list)
    if pr is not None and ulang is not None:
        nilai: Decimal | None = round2((pr + ulang) / 2)
    else:
        nilai = pr if pr is not None else ulang
    return RataMurajaah(pr, ulang, nilai, len(pr_list), len(ulang_list))


def murajaah_inputs(rows: Iterable[SetoranRow]) -> tuple[list[str], list[str]]:
    """(nilai PR murajaah, nilai setoran ulang) dari pertemuan setoran yang dihadiri."""
    pr, ulang = [], []
    for r in rows:
        if not r.hadir_setoran:
            continue
        if r.nilai_murajaah:
            pr.append(r.nilai_murajaah)
        if r.jenis == "ulang" and r.nilai:
            ulang.append(r.nilai)
    return pr, ulang


def ringkasan(rows: Sequence[SetoranRow], ev: Evaluasi, first: date, last: date) -> dict:
    """Rata-rata ziyadah & murajaah murid untuk rentang tanggal (mis. satu bulan)."""
    zs = [z for z in ev.ziyadah if first <= z.date <= last]
    rz = rata_ziyadah(zs)
    rm = rata_murajaah(*murajaah_inputs(r for r in rows if first <= r.date <= last))
    return {
        "ziyadah": {"nilai": rz, "predikat": predikat_of(rz) if rz is not None else None, "n": len(zs),
                    "baris": sum(z.baris for z in zs)},
        "murajaah": {"nilai": rm.nilai, "predikat": rm.predikat, "pr": rm.pr, "ulang": rm.ulang,
                     "n_pr": rm.n_pr, "n_ulang": rm.n_ulang},
    }


# --- PR murajaah (§3.4) ------------------------------------------------------------------------------

OrderKey = tuple  # urutan waktu pertemuan: (date, jam mulai sesi, kode, id)


def derive_pr_status(prs: Iterable[MurajaahPR], order: Mapping[str, OrderKey]) -> dict[str, MurajaahPR]:
    """Status PR diturunkan dari isian. Per (murid, slot), urut pertemuan pemberian:
    - batal → batal (dibatalkan guru sebelum dikerjakan; tidak ikut aturan apa pun);
    - sudah disetor → disetor;
    - ada PR berikutnya (tidak batal) di slot yang sama → diganti di pertemuan pemberian PR itu
      ("tidak disetor");
    - selain itu → aktif (terisi otomatis di pertemuan setoran berikutnya yang dihadiri).
    `prs` harus berisi SEMUA PR murid yang bersangkutan. Hasil: salinan PR per pr_id.
    """
    out: dict[str, MurajaahPR] = {}
    groups: dict[tuple[str, int], list[MurajaahPR]] = {}
    for p in prs:
        if p.status == "batal":
            out[p.pr_id] = p.model_copy(update={"diganti_pertemuan_id": None})
        else:
            groups.setdefault((p.murid_id, p.slot), []).append(p)
    for items in groups.values():
        items.sort(key=lambda p: order[p.assigned_pertemuan_id])
        for i, p in enumerate(items):
            nxt = items[i + 1] if i + 1 < len(items) else None
            if p.disetor_pertemuan_id is not None:
                upd = {"status": "disetor", "diganti_pertemuan_id": None}
            elif nxt is not None:
                upd = {"status": "diganti", "diganti_pertemuan_id": nxt.assigned_pertemuan_id}
            else:
                upd = {"status": "aktif", "diganti_pertemuan_id": None}
            out[p.pr_id] = p.model_copy(update=upd)
    return out


def due_prs(prs: Iterable[MurajaahPR], pertemuan_id: str, order: Mapping[str, OrderKey]) -> list[MurajaahPR]:
    """PR yang 'terisi otomatis' di pertemuan ini: diberikan di pertemuan sebelumnya, belum disetor di pertemuan
    lain, dan belum digantikan sebelum pertemuan ini (diganti di pertemuan ini atau sesudahnya masih berlaku —
    guru boleh melengkapi setoran PR di pertemuan yang lalu). Urut slot."""
    here = order[pertemuan_id]
    out = []
    for p in prs:
        if p.status == "batal" or p.assigned_pertemuan_id == pertemuan_id:
            continue
        if not order.get(p.assigned_pertemuan_id, here) < here:
            continue
        if p.disetor_pertemuan_id is not None:
            if p.disetor_pertemuan_id == pertemuan_id:
                out.append(p)
            continue
        if p.diganti_pertemuan_id is None or order.get(p.diganti_pertemuan_id, here) >= here:
            out.append(p)
    return sorted(out, key=lambda p: (p.slot, order[p.assigned_pertemuan_id]))


__all__ = [
    "CUKUP", "DIKONVERSI", "MAQBUL_FINAL", "MENUNGGU", "MURAJAAH", "RASIB", "ZIYADAH", "Carry", "Evaluasi",
    "RataMurajaah", "SetoranRow", "Takaran", "ZiyadahEval", "derive_pr_status", "due_prs", "evaluate_setoran",
    "format_takaran", "kind_for", "murajaah_inputs", "rata_murajaah", "rata_ziyadah", "ringkasan",
    "split_baris", "target_info", "to_baris",
]
