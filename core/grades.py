"""Predikat nilai (blueprint §2), dipakai semua modul.

| Predikat | Bobot | Angka → predikat |
| Mumtaz   | 90    | ≥ 90 |
| Jayyid   | 80    | ≥ 80 |
| Maqbul   | 70    | ≥ 70 |
| Rasib    | 50    | < 70 |

Rata-rata dibulatkan 2 desimal (setengah ke atas, aritmetika desimal — bukan float) lalu dipetakan ke predikat.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

PREDIKAT: tuple[str, ...] = ("mumtaz", "jayyid", "maqbul", "rasib")
LABEL = {"mumtaz": "Mumtaz", "jayyid": "Jayyid", "maqbul": "Maqbul", "rasib": "Rasib"}
BOBOT = {"mumtaz": 90, "jayyid": 80, "maqbul": 70, "rasib": 50}
_BATAS = ((Decimal(90), "mumtaz"), (Decimal(80), "jayyid"), (Decimal(70), "maqbul"))
_CENT = Decimal("0.01")


def _dec(v: Decimal | float | int | str) -> Decimal:
    return v if isinstance(v, Decimal) else Decimal(str(v))


def bobot(predikat: str) -> int:
    return BOBOT[predikat]


def label(predikat: str | None) -> str:
    return LABEL.get(predikat or "", "")


def round2(v: Decimal | float | int | str) -> Decimal:
    return _dec(v).quantize(_CENT, rounding=ROUND_HALF_UP)


def predikat_of(score: Decimal | float | int | str) -> str:
    """Angka → predikat dengan batas ≥90 / ≥80 / ≥70 / <70."""
    s = _dec(score)
    for batas, p in _BATAS:
        if s >= batas:
            return p
    return "rasib"


def mean(values: Iterable[Decimal | float | int | str]) -> Decimal | None:
    """Rata-rata dibulatkan 2 desimal; None bila kosong."""
    vals = [_dec(v) for v in values]
    if not vals:
        return None
    return round2(sum(vals, Decimal(0)) / len(vals))


def mean_predikat(predikat: Iterable[str]) -> Decimal | None:
    """Rata-rata bobot (90/80/70/50) dari daftar predikat, 2 desimal; None bila kosong."""
    return mean(BOBOT[p] for p in predikat)


def as_float(v: Decimal | None) -> float | None:
    return float(v) if v is not None else None
