"""Data statis 114 surat + jumlah ayat (riwayat Hafs, total 6.236 ayat) dan validasi rentang setoran.

Rentang boleh lintas surat dan boleh "mundur" (mis. murid Juz 30 menghafal dari An-Nas ke An-Naba'), jadi
yang divalidasi hanya tiap ujungnya: surat 1–114 dan ayat 1..jumlah ayat surat itu.
Salinan untuk frontend ada di web/shared/quran.js (diuji sama dengan daftar ini).
"""

from __future__ import annotations

from core.models import AppError

# (nama, jumlah ayat); indeks + 1 = nomor surat. Ejaan mengikuti transliterasi umum di Indonesia.
SURAH: tuple[tuple[str, int], ...] = (
    ("Al-Fatihah", 7), ("Al-Baqarah", 286), ("Ali 'Imran", 200), ("An-Nisa'", 176), ("Al-Ma'idah", 120),
    ("Al-An'am", 165), ("Al-A'raf", 206), ("Al-Anfal", 75), ("At-Taubah", 129), ("Yunus", 109),
    ("Hud", 123), ("Yusuf", 111), ("Ar-Ra'd", 43), ("Ibrahim", 52), ("Al-Hijr", 99),
    ("An-Nahl", 128), ("Al-Isra'", 111), ("Al-Kahf", 110), ("Maryam", 98), ("Taha", 135),
    ("Al-Anbiya'", 112), ("Al-Hajj", 78), ("Al-Mu'minun", 118), ("An-Nur", 64), ("Al-Furqan", 77),
    ("Asy-Syu'ara'", 227), ("An-Naml", 93), ("Al-Qasas", 88), ("Al-'Ankabut", 69), ("Ar-Rum", 60),
    ("Luqman", 34), ("As-Sajdah", 30), ("Al-Ahzab", 73), ("Saba'", 54), ("Fatir", 45),
    ("Yasin", 83), ("As-Saffat", 182), ("Sad", 88), ("Az-Zumar", 75), ("Gafir", 85),
    ("Fussilat", 54), ("Asy-Syura", 53), ("Az-Zukhruf", 89), ("Ad-Dukhan", 59), ("Al-Jasiyah", 37),
    ("Al-Ahqaf", 35), ("Muhammad", 38), ("Al-Fath", 29), ("Al-Hujurat", 18), ("Qaf", 45),
    ("Az-Zariyat", 60), ("At-Tur", 49), ("An-Najm", 62), ("Al-Qamar", 55), ("Ar-Rahman", 78),
    ("Al-Waqi'ah", 96), ("Al-Hadid", 29), ("Al-Mujadilah", 22), ("Al-Hasyr", 24), ("Al-Mumtahanah", 13),
    ("As-Saff", 14), ("Al-Jumu'ah", 11), ("Al-Munafiqun", 11), ("At-Tagabun", 18), ("At-Talaq", 12),
    ("At-Tahrim", 12), ("Al-Mulk", 30), ("Al-Qalam", 52), ("Al-Haqqah", 52), ("Al-Ma'arij", 44),
    ("Nuh", 28), ("Al-Jinn", 28), ("Al-Muzzammil", 20), ("Al-Muddassir", 56), ("Al-Qiyamah", 40),
    ("Al-Insan", 31), ("Al-Mursalat", 50), ("An-Naba'", 40), ("An-Nazi'at", 46), ("'Abasa", 42),
    ("At-Takwir", 29), ("Al-Infitar", 19), ("Al-Mutaffifin", 36), ("Al-Insyiqaq", 25), ("Al-Buruj", 22),
    ("At-Tariq", 17), ("Al-A'la", 19), ("Al-Gasyiyah", 26), ("Al-Fajr", 30), ("Al-Balad", 20),
    ("Asy-Syams", 15), ("Al-Lail", 21), ("Ad-Duha", 11), ("Asy-Syarh", 8), ("At-Tin", 8),
    ("Al-'Alaq", 19), ("Al-Qadr", 5), ("Al-Bayyinah", 8), ("Az-Zalzalah", 8), ("Al-'Adiyat", 11),
    ("Al-Qari'ah", 11), ("At-Takasur", 8), ("Al-'Asr", 3), ("Al-Humazah", 9), ("Al-Fil", 5),
    ("Quraisy", 4), ("Al-Ma'un", 7), ("Al-Kausar", 3), ("Al-Kafirun", 6), ("An-Nasr", 3),
    ("Al-Lahab", 5), ("Al-Ikhlas", 4), ("Al-Falaq", 5), ("An-Nas", 6),
)
TOTAL_AYAT = 6236


def nama_surat(no: int) -> str:
    return SURAH[no - 1][0]


def jumlah_ayat(no: int) -> int:
    return SURAH[no - 1][1]


def _bad(msg: str) -> AppError:
    return AppError("VALIDATION_ERROR", msg, 422)


def validate_point(surat: int | None, ayat: int | None, label: str) -> None:
    """Satu ujung rentang. Boleh kosong seluruhnya; ayat tanpa surat ditolak."""
    if surat is None:
        if ayat is not None:
            raise _bad(f"Pilih surat {label} dulu sebelum mengisi ayat.")
        return
    if not 1 <= surat <= 114:
        raise _bad(f"Surat {label} harus nomor 1–114.")
    if ayat is not None and not 1 <= ayat <= jumlah_ayat(surat):
        raise _bad(f"{nama_surat(surat)} hanya {jumlah_ayat(surat)} ayat (ayat {label}: {ayat}).")


def validate_range(dari_surat: int | None, dari_ayat: int | None, sampai_surat: int | None,
                   sampai_ayat: int | None) -> None:
    """Rentang setoran: tiap ujung valid; arah bebas (lintas surat dan mundur diperbolehkan)."""
    validate_point(dari_surat, dari_ayat, "awal")
    validate_point(sampai_surat, sampai_ayat, "akhir")


def format_range(dari_surat: int | None, dari_ayat: int | None, sampai_surat: int | None,
                 sampai_ayat: int | None) -> str:
    """'An-Naba' 1–20', 'An-Nas 1 → Al-Falaq 5', atau '' bila kosong."""
    if dari_surat is None and sampai_surat is None:
        return ""

    def point(s: int | None, a: int | None) -> str:
        if s is None:
            return "?"
        return nama_surat(s) + (f" {a}" if a is not None else "")

    if dari_surat == sampai_surat and dari_surat is not None:
        a, b = dari_ayat, sampai_ayat
        if a is not None and b is not None:
            return f"{nama_surat(dari_surat)} {a}–{b}" if a != b else f"{nama_surat(dari_surat)} {a}"
    return f"{point(dari_surat, dari_ayat)} → {point(sampai_surat, sampai_ayat)}"
