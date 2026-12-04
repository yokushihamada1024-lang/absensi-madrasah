"""Ujian akhir bulan Tahfidz — FUNGSI MURNI (tanpa I/O), blueprint §3.5.

Penilaian:
- nilai awal 100; bobot tiap soal = 100 / n (n = jumlah soal);
- **Salah** −0,5 dan **Dikasih tahu** −1 (maksimal 3 kali per soal);
- **Dikasih tahu ke-3 → soal hancur**: potongan soal itu = seluruh bobotnya, potongan salah/dikasih tahu sebelumnya
  di soal itu tidak ikut dihitung;
- soal yang tidak hancur dipotong maksimal sebesar bobotnya;
- nilai = 100 − Σ potongan, minimum 0, dibulatkan 2 desimal (setengah ke atas) → predikat (`core/grades.py`).

Hitungan memakai `Fraction` (tepat) dan dibulatkan sekali di akhir, jadi 100/3 tidak menumpuk selisih float.
Yang disimpan hanya soal (surat & ayat awal) dan urutan klik; nilai dihitung ulang dari klik-klik itu.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from core import quran
from core.grades import predikat_of
from core.models import AppError

SALAH = "salah"
TAHU = "tahu"  # dikasih tahu
JENIS = (SALAH, TAHU)
POTONGAN_SALAH = Fraction(1, 2)
POTONGAN_TAHU = Fraction(1)
MAX_TAHU = 3  # dikasih tahu ke-3 → soal hancur
MAX_SOAL = 40
MAX_EVENTS = 2000
FORMAT_VERSION = 1


def _bad(msg: str) -> AppError:
    return AppError("VALIDATION_ERROR", msg, 422)


@dataclass(frozen=True)
class Soal:
    nomor: int  # 1..n
    surat: int
    ayat: int  # ayat awal soal

    def as_dict(self) -> dict:
        return {"nomor": self.nomor, "surat": self.surat, "ayat": self.ayat}


@dataclass(frozen=True)
class Klik:
    soal: int  # nomor soal 1..n
    jenis: str  # SALAH | TAHU

    def as_dict(self) -> dict:
        return {"soal": self.soal, "jenis": self.jenis}


@dataclass
class SoalHasil:
    nomor: int
    salah: int = 0
    tahu: int = 0
    hancur: bool = False
    potongan: Decimal = Decimal("0.00")  # potongan soal ini (sudah dibatasi bobot), 2 desimal
    nilai_sementara: Decimal = Decimal("0.00")  # bobot − potongan: sisa nilai soal ini

    def as_dict(self) -> dict:
        return {"nomor": self.nomor, "salah": self.salah, "tahu": self.tahu, "hancur": self.hancur,
                "potongan": float(self.potongan), "sisa": float(self.nilai_sementara)}


@dataclass
class HasilUjian:
    n: int
    bobot: Decimal  # bobot per soal, 2 desimal (tampilan)
    soal: list[SoalHasil] = field(default_factory=list)
    total_potongan: Decimal = Decimal("0.00")
    nilai: Decimal = Decimal("100.00")
    predikat: str = "mumtaz"

    def as_dict(self) -> dict:
        return {"n": self.n, "bobot": float(self.bobot), "soal": [s.as_dict() for s in self.soal],
                "total_potongan": float(self.total_potongan), "nilai": float(self.nilai), "predikat": self.predikat}


def _dec2(f: Fraction) -> Decimal:
    """Fraction → Decimal 2 desimal, setengah ke atas."""
    return (Decimal(f.numerator) / Decimal(f.denominator)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def exam_score(n: int, klik: list[Klik] | list[tuple[int, str]]) -> HasilUjian:
    """Nilai ujian dari jumlah soal `n` dan urutan klik (nomor soal, jenis).

    Klik berlebih (dikasih tahu ke-4 dst. pada soal yang sudah hancur) diabaikan; validasinya di `validate_klik`.
    """
    if n < 1:
        raise ValueError("jumlah soal minimal 1")
    bobot = Fraction(100, n)
    salah = [0] * (n + 1)
    tahu = [0] * (n + 1)
    for k in klik:
        no, jenis = (k.soal, k.jenis) if isinstance(k, Klik) else k
        if not 1 <= no <= n:
            raise ValueError(f"soal {no} di luar 1..{n}")
        if jenis == SALAH:
            salah[no] += 1
        elif jenis == TAHU:
            tahu[no] += 1
        else:
            raise ValueError(f"jenis klik tidak dikenal: {jenis}")
    rows: list[SoalHasil] = []
    total = Fraction(0)
    for no in range(1, n + 1):
        t = min(tahu[no], MAX_TAHU)
        hancur = t >= MAX_TAHU
        if hancur:
            pot = bobot  # seluruh bobot; salah/dikasih tahu sebelumnya tidak ikut
        else:
            pot = min(salah[no] * POTONGAN_SALAH + t * POTONGAN_TAHU, bobot)
        total += pot
        rows.append(SoalHasil(nomor=no, salah=salah[no], tahu=t, hancur=hancur, potongan=_dec2(pot),
                              nilai_sementara=_dec2(bobot - pot)))
    nilai = _dec2(max(Fraction(0), Fraction(100) - total))
    return HasilUjian(n=n, bobot=_dec2(bobot), soal=rows, total_potongan=_dec2(total), nilai=nilai,
                      predikat=predikat_of(nilai))


# --- validasi & (de)serialisasi soal_json ----------------------------------------------------------


def parse_soal(raw: list[dict]) -> list[Soal]:
    """Daftar soal dari klien: tiap soal punya surat & ayat awal (boleh pindah surat antar soal)."""
    if not 1 <= len(raw) <= MAX_SOAL:
        raise _bad(f"Jumlah soal harus 1–{MAX_SOAL}.")
    out: list[Soal] = []
    for i, s in enumerate(raw, start=1):
        surat, ayat = s.get("surat"), s.get("ayat")
        if surat is None or ayat is None:
            raise _bad(f"Soal {i}: isi surat dan ayat awal.")
        if not isinstance(surat, int) or not isinstance(ayat, int) or isinstance(surat, bool) or isinstance(ayat, bool):
            raise _bad(f"Soal {i}: surat dan ayat harus angka.")
        try:
            quran.validate_point(surat, ayat, "awal")
        except AppError as e:
            raise _bad(f"Soal {i}: {e.message}") from None
        out.append(Soal(nomor=i, surat=surat, ayat=ayat))
    return out


def validate_klik(n: int, klik: list[Klik]) -> None:
    """Klik harus merujuk soal 1..n; dikasih tahu maksimal 3 per soal dan setelah soal hancur tidak ada klik lagi."""
    if len(klik) > MAX_EVENTS:
        raise _bad("Terlalu banyak klik dalam satu ujian.")
    tahu = [0] * (n + 1)
    for i, k in enumerate(klik, start=1):
        if k.jenis not in JENIS:
            raise _bad(f"Klik {i}: jenis harus 'salah' atau 'tahu'.")
        if not 1 <= k.soal <= n:
            raise _bad(f"Klik {i}: soal {k.soal} tidak ada (soal 1–{n}).")
        if tahu[k.soal] >= MAX_TAHU:
            raise _bad(f"Klik {i}: soal {k.soal} sudah hancur (dikasih tahu {MAX_TAHU}×), tidak bisa diklik lagi.")
        if k.jenis == TAHU:
            tahu[k.soal] += 1


def dump(soal: list[Soal], klik: list[Klik]) -> str:
    return json.dumps({"v": FORMAT_VERSION, "soal": [s.as_dict() for s in soal],
                       "klik": [k.as_dict() for k in klik]}, ensure_ascii=False, separators=(",", ":"))


def load(raw: str) -> tuple[list[Soal], list[Klik]]:
    """soal_json → (soal, klik). Kosong → ([], [])."""
    if not raw:
        return [], []
    d = json.loads(raw)
    return ([Soal(int(s["nomor"]), int(s["surat"]), int(s["ayat"])) for s in d.get("soal", [])],
            [Klik(int(k["soal"]), str(k["jenis"])) for k in d.get("klik", [])])
