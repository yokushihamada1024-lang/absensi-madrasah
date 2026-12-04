"""Template modul umum (tahap 6, blueprint §4): kolom isian yang disusun admin untuk kelas non-tahfidz.

Bagian atas = FUNGSI MURNI (validasi definisi kolom & nilai isian, tanpa I/O); `TemplateService` di bawah mengelola
versi template. Mengubah template membuat **versi baru**; isian lama tetap memakai versi saat diisi
(`Pertemuan.template_version`). Template tidak dihapus, hanya dinonaktifkan.

Definisi kolom (satu elemen `fields_json`):
    {"key": "k1", "label": "Materi", "tipe": "teks|angka|pilihan|predikat", "scope": "murid|kelas",
     "wajib": bool, "opsi": [...] (pilihan), "min": angka|None, "max": angka|None (angka)}
`key` stabil lintas versi (dipakai menyimpan isian & merata-ratakan kolom predikat antar versi); tipe & scope sebuah
`key` tidak boleh berubah — buat kolom baru.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any

from core import audit
from core.grades import PREDIKAT, label as predikat_label
from core.models import AppError, ModulTemplate, User
from core.repo.base import DuplicateTemplateError, Repository
from core.timeutil import Clock

TIPE = ("teks", "angka", "pilihan", "predikat")
SCOPE = ("murid", "kelas")
TIPE_LABEL = {"teks": "Teks", "angka": "Angka", "pilihan": "Pilihan", "predikat": "Predikat"}
MAX_FIELDS = 30
MAX_LABEL = 60
MAX_NAMA = 80
MAX_OPSI = 20
MAX_OPSI_LEN = 40
MAX_TEKS = 1000
MAX_ANGKA = Decimal(10) ** 9
_KEY_RE = re.compile(r"^k([0-9]{1,4})$")

KeyInfo = dict[str, tuple[str, str]]  # key → (tipe, scope) dari semua versi sebelumnya


def _bad(msg: str, **extra: Any) -> AppError:
    return AppError("VALIDATION_ERROR", msg, 422, **extra)


# --- definisi kolom -----------------------------------------------------------------------------------


def _num(v: Any, what: str) -> Decimal | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        raise _bad(f"{what} harus berupa angka.")
    try:
        d = Decimal(str(v).replace(",", "."))
    except InvalidOperation:
        raise _bad(f"{what} harus berupa angka.") from None
    if not d.is_finite() or abs(d) > MAX_ANGKA:
        raise _bad(f"{what} di luar batas.")
    return d


def _plain(d: Decimal) -> int | float:
    return int(d) if d == d.to_integral_value() else float(round(d, 4))


def normalize_fields(raw: list[dict], known: KeyInfo | None = None) -> list[dict]:
    """Rapikan & validasi daftar kolom dari admin. `known` = kolom dari versi-versi sebelumnya (untuk pembaruan):
    kolom yang membawa `key` harus ada di `known` dan tidak boleh berganti tipe/scope; kolom tanpa `key` mendapat
    `key` baru. Mengembalikan daftar baku (urutan = urutan tampil)."""
    known = known or {}
    if not isinstance(raw, list) or not raw:
        raise _bad("Template harus punya minimal satu kolom.")
    if len(raw) > MAX_FIELDS:
        raise _bad(f"Template maksimal {MAX_FIELDS} kolom.")
    used = {str(f.get("key")) for f in raw if isinstance(f, dict) and f.get("key")}
    counter = max([int(m.group(1)) for k in (*known, *used) if (m := _KEY_RE.match(k))] or [0])
    out: list[dict] = []
    seen_keys: set[str] = set()
    seen_labels: set[str] = set()
    for i, f in enumerate(raw, 1):
        if not isinstance(f, dict):
            raise _bad(f"Kolom {i} tidak valid.")
        label = str(f.get("label") or "").strip()
        if not label:
            raise _bad(f"Kolom {i}: nama kolom wajib diisi.")
        if len(label) > MAX_LABEL:
            raise _bad(f"Kolom '{label}': nama maksimal {MAX_LABEL} karakter.")
        if label.lower() in seen_labels:
            raise _bad(f"Nama kolom '{label}' dipakai dua kali.")
        seen_labels.add(label.lower())
        tipe = f.get("tipe")
        scope = f.get("scope") or "murid"
        if tipe not in TIPE:
            raise _bad(f"Kolom '{label}': tipe harus teks, angka, pilihan, atau predikat.")
        if scope not in SCOPE:
            raise _bad(f"Kolom '{label}': berlaku untuk murid atau kelas.")
        wajib = f.get("wajib", False)
        if not isinstance(wajib, bool):
            raise _bad(f"Kolom '{label}': wajib harus ya/tidak.")
        opsi: list[str] = []
        if tipe == "pilihan":
            raw_opsi = f.get("opsi") or []
            if not isinstance(raw_opsi, list):
                raise _bad(f"Kolom '{label}': daftar pilihan tidak valid.")
            for o in raw_opsi:
                s = str(o).strip()
                if not s:
                    raise _bad(f"Kolom '{label}': pilihan tidak boleh kosong.")
                if len(s) > MAX_OPSI_LEN:
                    raise _bad(f"Kolom '{label}': pilihan maksimal {MAX_OPSI_LEN} karakter.")
                opsi.append(s)
            if len({o.lower() for o in opsi}) != len(opsi):
                raise _bad(f"Kolom '{label}': ada pilihan yang sama.")
            if not 2 <= len(opsi) <= MAX_OPSI:
                raise _bad(f"Kolom '{label}': isi 2–{MAX_OPSI} pilihan.")
        lo = hi = None
        if tipe == "angka":
            lo, hi = _num(f.get("min"), f"Kolom '{label}': batas minimum"), _num(f.get("max"),
                                                                                  f"Kolom '{label}': batas maksimum")
            if lo is not None and hi is not None and lo > hi:
                raise _bad(f"Kolom '{label}': minimum lebih besar dari maksimum.")
        key = f.get("key")
        if key:
            key = str(key)
            if key not in known:
                raise _bad(f"Kolom '{label}': kunci kolom tidak dikenal. Hapus lalu tambah ulang kolom ini.")
            if known[key] != (tipe, scope):
                raise _bad(f"Kolom '{label}': tipe dan cakupan kolom yang sudah ada tidak bisa diubah. "
                           "Tambahkan kolom baru.")
        else:
            counter += 1
            key = f"k{counter}"
        if key in seen_keys:
            raise _bad(f"Kolom '{label}' muncul dua kali.")
        seen_keys.add(key)
        out.append({"key": key, "label": label, "tipe": tipe, "scope": scope, "wajib": wajib, "opsi": opsi,
                    "min": None if lo is None else _plain(lo), "max": None if hi is None else _plain(hi)})
    return out


def parse_fields(fields_json: str) -> list[dict]:
    try:
        data = json.loads(fields_json or "[]")
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def dump_fields(fields: list[dict]) -> str:
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":"))


# --- nilai isian --------------------------------------------------------------------------------------


def is_blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def values_blank(raw: dict | None) -> bool:
    """Tidak ada satu pun isian (dipakai sebagai perintah 'kosongkan')."""
    return not raw or all(is_blank(v) for v in raw.values())


def _convert(f: dict, v: Any) -> Any:
    label = f["label"]
    t = f["tipe"]
    if t == "teks":
        if not isinstance(v, str):
            raise _bad(f"{label}: isian harus berupa teks.", kolom=f["key"])
        s = v.strip()
        if len(s) > MAX_TEKS:
            raise _bad(f"{label}: maksimal {MAX_TEKS} karakter.", kolom=f["key"])
        return s
    if t == "angka":
        d = _num(v, f"{label}: isian")
        if d is None:
            raise _bad(f"{label}: isian harus berupa angka.", kolom=f["key"])
        if f.get("min") is not None and d < Decimal(str(f["min"])):
            raise _bad(f"{label}: minimal {f['min']}.", kolom=f["key"])
        if f.get("max") is not None and d > Decimal(str(f["max"])):
            raise _bad(f"{label}: maksimal {f['max']}.", kolom=f["key"])
        return _plain(d)
    if t == "pilihan":
        s = str(v).strip() if isinstance(v, str) else ""
        if s not in f["opsi"]:
            raise _bad(f"{label}: pilih salah satu dari daftar ({', '.join(f['opsi'])}).", kolom=f["key"])
        return s
    s = v.strip().lower() if isinstance(v, str) else ""
    if s not in PREDIKAT:
        raise _bad(f"{label}: nilai harus Mumtaz, Jayyid, Maqbul, atau Rasib.", kolom=f["key"])
    return s


def clean_values(fields: list[dict], scope: str, raw: dict | None, complete: bool = True) -> dict:
    """Validasi isian satu unit (satu murid atau satu kelas) terhadap kolom ber-`scope` itu. Kolom kosong dibuang;
    kolom wajib yang kosong ditolak bila `complete`. Kunci yang tidak ada di template ditolak."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise _bad("Isian tidak valid.")
    mine = [f for f in fields if f["scope"] == scope]
    unknown = [k for k in raw if k not in {f["key"] for f in mine}]
    if unknown:
        raise _bad(f"Kolom '{unknown[0]}' tidak ada di template ini untuk "
                   f"{'murid' if scope == 'murid' else 'kelas'}.", kolom=unknown[0])
    out: dict[str, Any] = {}
    missing: list[str] = []
    for f in mine:
        v = raw.get(f["key"])
        if is_blank(v):
            if complete and f["wajib"]:
                missing.append(f["label"])
            continue
        out[f["key"]] = _convert(f, v)
    if missing:
        raise _bad("Kolom wajib belum diisi: " + ", ".join(missing) + ".", kolom_kosong=missing)
    return out


def display_value(f: dict, v: Any) -> str:
    """Teks tampilan satu nilai (raport, ringkasan)."""
    if v is None:
        return ""
    if f["tipe"] == "predikat":
        return predikat_label(str(v))
    if f["tipe"] == "angka":
        return str(v).replace(".", ",")
    return str(v)


def parse_values(values_json: str) -> dict:
    if not values_json:
        return {}
    try:
        data = json.loads(values_json)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def dump_values(values: dict) -> str:
    return json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":")) if values else ""


# --- layanan ------------------------------------------------------------------------------------------


def field_out(f: dict) -> dict:
    return {"key": f["key"], "label": f["label"], "tipe": f["tipe"], "scope": f["scope"], "wajib": f["wajib"],
            "opsi": list(f.get("opsi") or []), "min": f.get("min"), "max": f.get("max")}


class TemplateService:
    def __init__(self, repo: Repository, clock: Clock, lock_for: Callable[[str], threading.Lock]) -> None:
        self.repo = repo
        self.clock = clock
        self._lock_for = lock_for

    # -- baca ----------------------------------------------------------------------

    def _grouped(self) -> dict[str, list[ModulTemplate]]:
        out: dict[str, list[ModulTemplate]] = {}
        for t in self.repo.templates.list():
            out.setdefault(t.template_id, []).append(t)
        for versions in out.values():
            versions.sort(key=lambda t: t.version)
        return out

    def versions(self, template_id: str) -> list[ModulTemplate]:
        v = self._grouped().get(template_id)
        if not v:
            raise AppError("TEMPLATE_NOT_FOUND", "Template tidak ditemukan.", 404)
        return v

    def latest(self, template_id: str) -> ModulTemplate:
        return self.versions(template_id)[-1]

    def get(self, template_id: str, version: int | None = None) -> ModulTemplate:
        vs = self.versions(template_id)
        if version is None:
            return vs[-1]
        t = next((x for x in vs if x.version == version), None)
        if t is None:
            raise AppError("TEMPLATE_NOT_FOUND", f"Versi {version} template ini tidak ada.", 404)
        return t

    def find(self, template_id: str | None, version: int | None = None) -> ModulTemplate | None:
        if not template_id:
            return None
        try:
            return self.get(template_id, version)
        except AppError:
            return None

    def usage(self) -> dict[str, list[dict]]:
        """template_id → jadwal modul yang memakainya."""
        out: dict[str, list[dict]] = {}
        for j in self.repo.jadwal.list():
            if j.template_id:
                out.setdefault(j.template_id, []).append({"kelas": j.kelas, "code": j.code, "active": j.active})
        return out

    def out(self, t: ModulTemplate, versions: list[int] | None = None, dipakai: list[dict] | None = None) -> dict:
        return {"template_id": t.template_id, "nama": t.nama, "version": t.version, "active": t.active,
                "fields": [field_out(f) for f in parse_fields(t.fields_json)],
                "versions": versions or [t.version], "dipakai": dipakai or []}

    def list(self, include_inactive: bool = True) -> list[dict]:
        usage = self.usage()
        out = []
        for tid, vs in self._grouped().items():
            last = vs[-1]
            if last.active or include_inactive:
                out.append(self.out(last, [v.version for v in vs], usage.get(tid, [])))
        return sorted(out, key=lambda x: x["nama"].lower())

    def detail(self, template_id: str, version: int | None = None) -> dict:
        vs = self.versions(template_id)
        t = self.get(template_id, version)
        return self.out(t, [v.version for v in vs], self.usage().get(template_id, []))

    # -- tulis (admin) ---------------------------------------------------------------

    @staticmethod
    def _nama(nama: str) -> str:
        nama = (nama or "").strip()
        if not nama:
            raise _bad("Nama template wajib diisi.")
        if len(nama) > MAX_NAMA:
            raise _bad(f"Nama template maksimal {MAX_NAMA} karakter.")
        return nama

    def _check_unique(self, nama: str, template_id: str | None) -> None:
        for tid, vs in self._grouped().items():
            if tid != template_id and vs[-1].nama.strip().lower() == nama.lower():
                raise AppError("TEMPLATE_NAME_TAKEN", f"Sudah ada template bernama '{nama}'.", 409)

    def _snap(self, t: ModulTemplate | None) -> dict | None:
        if t is None:
            return None
        return {"nama": t.nama, "version": t.version, "active": t.active, "fields": parse_fields(t.fields_json)}

    def create(self, actor: User, nama: str, fields: list[dict]) -> dict:
        nama = self._nama(nama)
        norm = normalize_fields(fields)
        with self._lock_for("template"):
            self._check_unique(nama, None)
            t = ModulTemplate(template_id=str(uuid.uuid4()), version=1, nama=nama, fields_json=dump_fields(norm),
                              active=True)
            self.repo.templates.add(t)
        audit.record(self.repo, self.clock(), actor.user_id, "template.create", "modul_template", t.template_id,
                     None, self._snap(t))
        return self.detail(t.template_id)

    def update(self, actor: User, template_id: str, nama: str, fields: list[dict]) -> dict:
        """Simpan perubahan nama/kolom. Tidak ada perubahan → tidak ada versi baru; ada → versi + 1."""
        nama = self._nama(nama)
        with self._lock_for("template"):
            vs = self.versions(template_id)
            last = vs[-1]
            known: KeyInfo = {}
            for v in vs:
                for f in parse_fields(v.fields_json):
                    known[f["key"]] = (f["tipe"], f["scope"])
            norm = normalize_fields(fields, known)
            self._check_unique(nama, template_id)
            if nama == last.nama and norm == parse_fields(last.fields_json):
                return self.detail(template_id)
            new = ModulTemplate(template_id=template_id, version=last.version + 1, nama=nama,
                                fields_json=dump_fields(norm), active=last.active)
            try:
                self.repo.templates.add(new)
            except DuplicateTemplateError:
                raise AppError("CONFLICT", "Template baru saja diubah orang lain. Muat ulang lalu coba lagi.",
                               409) from None
        audit.record(self.repo, self.clock(), actor.user_id, "template.update", "modul_template", template_id,
                     self._snap(last), self._snap(new))
        return self.detail(template_id)

    def set_active(self, actor: User, template_id: str, active: bool) -> dict:
        with self._lock_for("template"):
            last = self.latest(template_id)
            if last.active == active:
                return self.detail(template_id)
            self.repo.templates.set_active(template_id, active)
        audit.record(self.repo, self.clock(), actor.user_id, "template.active", "modul_template", template_id,
                     {"active": last.active}, {"active": active})
        return self.detail(template_id)


__all__ = ["MAX_FIELDS", "SCOPE", "TIPE", "TemplateService", "clean_values", "display_value", "dump_fields",
           "dump_values", "field_out", "normalize_fields", "parse_fields", "parse_values", "values_blank"]
