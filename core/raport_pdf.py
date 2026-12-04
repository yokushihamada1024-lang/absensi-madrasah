"""Raport bulanan Tahfidz PDF (reportlab, A4) dan ZIP per kelas — blueprint §6.

Masukan = isi raport berbentuk snapshot (`core/raport.py::_compose`): raport final memakai snapshot yang dibekukan,
draft memakai hitungan langsung (diberi watermark DRAFT). Ukuran huruf mengikuti slip gaji (badan ±10 pt) agar
mudah dibaca saat dicetak; warna mengikuti design system web (teal tua + terakota, latar pasir).
"""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Frame,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from core.grades import label, predikat_of
from core.slip import Pill, _khatam, _spaced
from core.timeutil import format_date_id, format_datetime_id, parse_iso

# Token warna — sama dengan web/shared/base.css
BRAND = colors.HexColor("#0e5e6f")
BRAND_700 = colors.HexColor("#093f4a")
BRAND_100 = colors.HexColor("#d3e8ec")
BRAND_50 = colors.HexColor("#eaf4f6")
ACCENT = colors.HexColor("#c8553d")
ACCENT_300 = colors.HexColor("#eca592")
INK = colors.HexColor("#16282d")
SAND = colors.HexColor("#faf8f4")
TEXT = colors.HexColor("#1b2b30")
MUTED = colors.HexColor("#5f6b6c")
FAINT = colors.HexColor("#8b9493")
LINE = colors.HexColor("#e8e2d8")
LINE_STRONG = colors.HexColor("#d6cec0")
OK, OK_SOFT, OK_LINE = colors.HexColor("#1d7a4a"), colors.HexColor("#e4f3ea"), colors.HexColor("#bfe2cd")
WARN, WARN_SOFT, WARN_LINE = colors.HexColor("#9a5b00"), colors.HexColor("#fff1d6"), colors.HexColor("#f1d79f")
ERR, ERR_SOFT, ERR_LINE = colors.HexColor("#b42318"), colors.HexColor("#fdeceb"), colors.HexColor("#f5c6c1")

PAGE_W, PAGE_H = A4
MARGIN = 15 * mm
HEADER_H = 30 * mm
FOOTER_Y = 11 * mm
CONTENT_W = PAGE_W - 2 * MARGIN

PREDIKAT_COLOR = {"mumtaz": OK, "jayyid": BRAND, "maqbul": WARN, "rasib": ERR}

# Tulisan Arab predikat. reportlab tidak membentuk huruf Arab (tanpa shaping), jadi kata ditulis langsung dengan
# bentuk sambung "Arabic Presentation Forms-B" dalam urutan tampil kiri→kanan (huruf terakhir di kiri).
# Font: Amiri Bold (SIL OFL 1.1, core/fonts/Amiri-OFL.txt).
ARAB_FONT = "Amiri-Bold"
pdfmetrics.registerFont(TTFont(ARAB_FONT, str(Path(__file__).parent / "fonts" / "Amiri-Bold.ttf")))
ARAB = {
    "mumtaz": "\ufeaf\ufe8e\ufe98\ufee4\ufee3",  # ممتاز
    "jayyid": "\ufeaa\ufef4\ufe9f",  # جيد
    "maqbul": "\ufedd\ufeee\ufe92\ufed8\ufee3",  # مقبول
    "rasib": "\ufe90\ufeb3\ufe8d\ufead",  # راسب
}
BULAN_PENDEK = ("", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
STATUS_ABSEN = (("A", "Alpa"), ("I", "Izin"), ("S", "Sakit"))


def _esc(s: object) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _num(v: float | None) -> str:
    """85.0 → '85', 82.5 → '82,5', 83.33 → '83,33' (koma desimal Indonesia)."""
    if v is None:
        return "–"
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


def _styles() -> dict[str, ParagraphStyle]:
    ss = getSampleStyleSheet()
    base = ParagraphStyle("base", parent=ss["Normal"], fontName="Helvetica", fontSize=10, leading=13.5,
                          textColor=TEXT)

    def p(name: str, **kw) -> ParagraphStyle:
        return ParagraphStyle(name, parent=base, **kw)

    return {
        "base": base,
        "eyebrow": p("eyebrow", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=MUTED),
        "name": p("name", fontName="Helvetica-Bold", fontSize=19, leading=23, textColor=INK),
        "sub": p("sub", fontSize=10.5, leading=14, textColor=MUTED),
        "kv_l": p("kv_l", fontSize=10, leading=13, textColor=MUTED),
        "kv_r": p("kv_r", fontName="Helvetica-Bold", fontSize=10, leading=13, alignment=TA_RIGHT),
        "h2": p("h2", fontName="Helvetica-Bold", fontSize=12.5, leading=15, textColor=INK),
        "card_l": p("card_l", fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=MUTED),
        "card_v": p("card_v", fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=INK),
        "card_p": p("card_p", fontName="Helvetica-Bold", fontSize=11, leading=14),
        "card_s": p("card_s", fontSize=9.2, leading=12, textColor=MUTED),
        "th": p("th", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=MUTED),
        "thr": p("thr", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=MUTED, alignment=TA_RIGHT),
        "thc": p("thc", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=MUTED, alignment=TA_CENTER),
        "cell": p("cell", fontSize=10, leading=13),
        "cellb": p("cellb", fontName="Helvetica-Bold", fontSize=10, leading=13),
        "cellr": p("cellr", fontName="Helvetica-Bold", fontSize=10, leading=13, alignment=TA_RIGHT),
        "cellc": p("cellc", fontSize=10, leading=13, alignment=TA_CENTER),
        "muted": p("muted", fontSize=10, leading=13, textColor=MUTED),
        "note": p("note", fontSize=10, leading=14.5),
        "small": p("small", fontSize=8.8, leading=11.5, textColor=MUTED),
        "lvl": p("lvl", fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=INK),
        "sign_l": p("sign_l", fontSize=10, leading=13, textColor=MUTED, alignment=TA_CENTER),
        "sign_n": p("sign_n", fontName="Helvetica-Bold", fontSize=10.5, leading=13, alignment=TA_CENTER),
    }


def _flat(t: Table, extra: list | None = None) -> Table:
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")] + (extra or [])))
    return t


def _section(title: str, st: dict, right: str = "") -> Table:
    return _flat(Table([[Paragraph(_esc(title), st["h2"]),
                         Paragraph(_esc(right), ParagraphStyle("r", parent=st["kv_l"], alignment=TA_RIGHT))]],
                       colWidths=[CONTENT_W * 0.62, CONTENT_W * 0.38]), [("VALIGN", (0, 0), (-1, -1), "BOTTOM")])


def _grid(rows: list[list], widths: list, st: dict, head: bool = True, extra: list | None = None) -> Table:
    t = Table(rows, colWidths=widths, repeatRows=1 if head else 0)
    ts = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (0, -1), 0), ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
        ("LINEBELOW", (0, 0 if not head else 1), (-1, -1), 0.4, LINE),
    ]
    if head:
        ts += [("LINEABOVE", (0, 0), (-1, 0), 0.9, INK), ("LINEBELOW", (0, 0), (-1, 0), 0.5, LINE_STRONG)]
    t.setStyle(TableStyle(ts + (extra or [])))
    return t


def _nilai_card(title: str, n: dict | None, st: dict, sub: list[str], width: float) -> Table:
    if n and n.get("nilai") is not None:
        pred = n.get("predikat")
        color = PREDIKAT_COLOR.get(pred or "", INK)
        val = Paragraph(_num(n["nilai"]), st["card_v"])
        arab = ARAB.get(pred or "")
        pl = Paragraph(_esc(n.get("label") or "") + (f"&nbsp;&nbsp;<font name='{ARAB_FONT}' size='14'>{arab}</font>"
                                                     if arab else ""),
                       ParagraphStyle("cp", parent=st["card_p"], textColor=color, leading=17))
    else:
        val = Paragraph("–", ParagraphStyle("cv0", parent=st["card_v"], textColor=FAINT))
        pl = Paragraph("Belum ada nilai", ParagraphStyle("cp0", parent=st["card_p"], textColor=FAINT))
    body = [Paragraph(_esc(title.upper()), st["card_l"]), Spacer(1, 3), val, pl, Spacer(1, 4)]
    body += [Paragraph(s, st["card_s"]) for s in sub if s]
    t = Table([[body]], colWidths=[width])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SAND), ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("ROUNDEDCORNERS", [6, 6, 6, 6]), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    return t


def _rank(v: int | None, total: int) -> str:
    return f"Peringkat {v} dari {total}" if v else "Belum berperingkat"


def _predikat_cell(n: dict, st: dict) -> Paragraph:
    if n.get("nilai") is None:
        return Paragraph("–", st["cellr"])
    col = PREDIKAT_COLOR.get(n.get("predikat") or "", INK)
    return Paragraph(f"{_num(n['nilai'])} <font color='{col.hexval().replace('0x', '#')}'>"
                     f"{_esc(n.get('predikat_label') or '')}</font>", st["cellr"])


def _nilai_tabel(rows: list[dict], st: dict, kosong: str) -> list:
    if not rows:
        return [Paragraph(kosong, st["muted"])]
    data = [[Paragraph("KOLOM", st["th"]), Paragraph("RATA-RATA", st["thr"]), Paragraph("PENILAIAN", st["thr"])]]
    for r in rows:
        data.append([Paragraph(_esc(r["label"]), st["cell"]), _predikat_cell(r, st),
                     Paragraph(f"{r.get('n', 0)}×", st["cellr"])])
    return [_grid(data, [CONTENT_W * 0.5, CONTENT_W * 0.3, CONTENT_W * 0.2], st)]


def _isian_tabel(rows: list[dict], st: dict, kosong: str) -> list:
    if not rows:
        return [Paragraph(kosong, st["muted"])]
    data = [[Paragraph("TANGGAL", st["th"]), Paragraph("ISIAN", st["th"])]]
    for r in rows:
        tgl = format_date_id(date.fromisoformat(r["date"]))
        isi = "<br/>".join(f"<font color='#5f6b6c'>{_esc(i['label'])}:</font> {_esc(i['tampil'])}" for i in r["items"])
        data.append([[Paragraph(tgl, st["cellb"]), Paragraph(_esc(r["session_name"]), st["small"])],
                     Paragraph(isi, st["cell"])])
    return [_grid(data, [38 * mm, CONTENT_W - 38 * mm], st, extra=[("VALIGN", (0, 1), (-1, -1), "TOP")])]


def _umum_story(u: dict, st: dict, gap: float, ringkas_judul: str) -> list:
    """Bagian modul umum (tahap 6): kehadiran, rata-rata kolom predikat, penilaian kelas, ringkasan isian."""
    h = u["kehadiran"]
    hadir_tbl = _grid(
        [[Paragraph(x, st["thc"]) for x in ("HADIR", "SAKIT", "IZIN", "ALPA", "PERSEN")],
         [Paragraph(str(h["H"]), st["cellc"]), Paragraph(str(h["S"]), st["cellc"]),
          Paragraph(str(h["I"]), st["cellc"]), Paragraph(str(h["A"]), st["cellc"]),
          Paragraph(f"{_num(h['pct'])}%" if h["pct"] is not None else "–", st["cellc"])]],
        [CONTENT_W / 5] * 5, st)
    story: list = [KeepTogether([_section("Kehadiran", st, f"{h['pertemuan']} pertemuan modul umum"),
                                 Spacer(1, 2 * mm), hadir_tbl,
                                 Paragraph("Persen hadir = hadir ÷ (hadir + izin + alpa); sakit tidak dihitung.",
                                           st["small"])]), Spacer(1, 7 * mm)]
    story += [KeepTogether([_section("Nilai per kolom", st, "rata-rata bobot predikat"), Spacer(1, 2 * mm),
                            *_nilai_tabel(u.get("nilai") or [], st, "Template ini tidak punya kolom predikat, atau "
                                          "belum ada penilaian bulan ini."),
                            Paragraph("Bobot: Mumtaz 90 · Jayyid 80 · Maqbul 70 · Rasib 50; rata-rata dibulatkan "
                                      "2 desimal.", st["small"])]), Spacer(1, 7 * mm)]
    if u.get("kelas_nilai"):
        story += [KeepTogether([_section("Penilaian kelas", st, "sama untuk sekelas"), Spacer(1, 2 * mm),
                                *_nilai_tabel(u["kelas_nilai"], st, "")]), Spacer(1, 7 * mm)]
    story += [CondPageBreak(45 * mm), _section(ringkas_judul, st, "isian guru untuk murid ini"), Spacer(1, 2 * mm),
              *_isian_tabel(u.get("ringkasan") or [], st, "Belum ada isian untuk murid ini bulan ini."),
              Spacer(1, 7 * mm)]
    if u.get("kelas_ringkasan"):
        story += [CondPageBreak(45 * mm), _section("Materi & catatan kelas", st, "sama untuk sekelas"), Spacer(1, 2 * mm),
                  *_isian_tabel(u["kelas_ringkasan"], st, ""), Spacer(1, 7 * mm)]
    return story


def _tanggal_absen(absen: list[dict]) -> str:
    """[{date, status}] → 'Alpa 5 & 23 Okt · Sakit 12 Okt' (urut tanggal, dikelompokkan per status)."""
    parts = []
    for kode, nama in STATUS_ABSEN:
        ds = sorted(date.fromisoformat(a["date"]) for a in absen if a["status"] == kode)
        if not ds:
            continue
        hari = [str(x.day) for x in ds]
        teks = hari[0] if len(hari) == 1 else ", ".join(hari[:-1]) + " & " + hari[-1]
        parts.append(f"{nama} {teks} {BULAN_PENDEK[ds[-1].month]}")
    return " · ".join(parts)


def keterangan_level(d: dict, final: bool) -> tuple[str, str]:
    """Kalimat keterangan level (judul, alasan) dari syarat kenaikan di snapshot — juga untuk snapshot lama."""
    lv, kn = d["level"], d["kenaikan"]
    awal, akhir = lv["awal"], lv["akhir"]
    syarat = {s["kode"]: s for s in kn["syarat"]}
    nama_nilai = {"ujian": "ujian akhir bulan", "ziyadah": "rata-rata ziyadah", "murajaah": "rata-rata murajaah"}

    def nilai_txt(kode: str) -> str:
        v = syarat.get(kode, {}).get("nilai")
        if v is None:
            return f"{nama_nilai[kode]} belum ada"
        return f"{nama_nilai[kode]} {label_predikat(v)} ({_num(v)})"

    lulus_semua = kn["status"] == "ya"
    if lulus_semua:
        if lv.get("maks"):
            judul = f"Alhamdulillah, ananda memenuhi semua syarat dan sudah berada di level tertinggi (Level {awal})."
        elif final:
            judul = f"Alhamdulillah, ananda memenuhi syarat naik dari Level {awal} ke Level {akhir}."
        else:
            judul = (f"Alhamdulillah, ananda memenuhi syarat naik dari Level {awal} ke Level {akhir} "
                     "(berlaku saat raport difinalisasi).")
        kh = syarat.get("kehadiran", {}).get("nilai")
        alasan = (", ".join(nilai_txt(k) for k in ("ujian", "ziyadah", "murajaah")) +
                  f"; alpa + izin {kh if kh is not None else 0} kali (syarat minimal: Jayyid dan alpa + izin ≤ 2).")
        return judul, alasan[0].upper() + alasan[1:]
    judul = f"Kenaikan level ditangguhkan, ananda tetap di Level {awal}."
    sebab = []
    for kode in ("ujian", "ziyadah", "murajaah"):
        sy = syarat.get(kode)
        if not sy:
            continue
        if kode == "ujian" and sy["lulus"] is None:
            sebab.append("belum mengikuti ujian akhir bulan")
        elif sy["lulus"] is False:
            sebab.append(f"{nilai_txt(kode)} masih di bawah standar minimal Jayyid" if sy["nilai"] is not None
                         else nilai_txt(kode))
    kh = syarat.get("kehadiran")
    if kh and kh["lulus"] is False:
        sebab.append(f"alpa + izin {kh['nilai']} kali (maksimal 2)")
    return judul, ("Alasan: " + "; ".join(sebab) + ".") if sebab else ""


def label_predikat(v: float) -> str:
    return label(predikat_of(Decimal(str(v))))


def _stat_card(title: str, value: str, sub: str, st: dict, width: float) -> Table:
    t = Table([[[Paragraph(_esc(title.upper()), st["card_l"]), Spacer(1, 3),
                 Paragraph(_esc(value), ParagraphStyle("sv", parent=st["card_p"], fontSize=13.5, leading=17,
                                                       textColor=INK)),
                 Spacer(1, 2), Paragraph(_esc(sub), st["card_s"])]]], colWidths=[width])
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, LINE), ("ROUNDEDCORNERS", [6, 6, 6, 6]), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))
    return t


def build_raport_pdf(entry: dict, printed_at: datetime) -> bytes:
    """entry = satu baris `RaportService._entries` (status + data snapshot)."""
    return build_raport_bundle([entry], printed_at)


def build_raport_bundle(entries: list[dict], printed_at: datetime, title: str | None = None) -> bytes:
    """Beberapa raport dalam satu PDF (raport tiap murid mulai di halaman baru, nomor halaman per murid)."""
    buf = io.BytesIO()
    first = entries[0]["data"]
    madrasah = first.get("madrasah") or "Madrasah"
    templates, story = [], []
    for i, e in enumerate(entries):
        tpl, part = _raport_parts(e, printed_at, i)
        templates += tpl
        if i:
            story += [NextPageTemplate(tpl[0].id), PageBreak()]
        story += part
    bottom = FOOTER_Y + 9 * mm
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                          bottomMargin=bottom, author=madrasah,
                          title=title or f"Raport {first['murid']['nama']} {first['period_label']}",
                          subject="Raport Bulanan" if first.get("jenis") == "umum" else "Raport Bulanan Tahfidz")
    doc.addPageTemplates(templates)
    doc.build(story)
    return buf.getvalue()


def _raport_parts(entry: dict, printed_at: datetime, idx: int) -> tuple[list[PageTemplate], list]:
    d = entry["data"]
    umum_only = d.get("jenis") == "umum"  # raport kelas non-Tahfidz (tahap 6)
    st = _styles()
    final = entry["status"] == "final"
    label = "FINAL" if final else "DRAFT"
    madrasah = d.get("madrasah") or "Madrasah"
    nama = d["murid"]["nama"]
    plabel = d["period_label"]
    tahun = (d.get("tahun_ajaran") or "").strip()
    start = {"page": 1}  # halaman pertama raport murid ini di PDF (PDF gabungan berisi banyak murid)

    def draw_common(canvas) -> None:
        if not final:
            canvas.saveState()
            canvas.setFont("Helvetica-Bold", 110)
            canvas.setFillColor(colors.Color(0.78, 0.33, 0.24, alpha=0.06))
            canvas.translate(PAGE_W / 2, PAGE_H / 2 - 30 * mm)
            canvas.rotate(32)
            canvas.drawCentredString(0, 0, "DRAFT")
            canvas.restoreState()
        canvas.saveState()
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN, FOOTER_Y + 4 * mm, PAGE_W - MARGIN, FOOTER_Y + 4 * mm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, FOOTER_Y, f"{madrasah}  ·  Raport {nama}  ·  {plabel}  ·  {label}")
        canvas.drawRightString(PAGE_W - MARGIN, FOOTER_Y, f"Halaman {canvas.getPageNumber() - start['page'] + 1}")
        canvas.restoreState()

    def on_first(canvas, _doc) -> None:
        start["page"] = canvas.getPageNumber()
        canvas.saveState()
        top = PAGE_H - HEADER_H
        canvas.setFillColor(BRAND)
        canvas.rect(0, top, PAGE_W, HEADER_H, stroke=0, fill=1)
        canvas.setFillColor(ACCENT)
        canvas.rect(0, top - 0.8 * mm, PAGE_W, 0.8 * mm, stroke=0, fill=1)
        b1 = top + HEADER_H / 2 + 1.6 * mm
        b2 = b1 - 6.6 * mm
        right = PAGE_W - MARGIN
        canvas.setStrokeColor(ACCENT_300)
        canvas.setLineWidth(1.2)
        _khatam(canvas, MARGIN + 5 * mm, (b1 + b2) / 2 + 1.6 * mm, 8 * mm)
        tx = MARGIN + 14 * mm
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 18)
        canvas.drawString(tx, b1, madrasah)
        canvas.setFillColor(colors.HexColor("#cfe4e8"))
        canvas.setFont("Helvetica", 10)
        sub = "Laporan belajar bulanan" if umum_only else "Laporan perkembangan hafalan bulanan"
        canvas.drawString(tx, b2, sub + (f"  ·  Tahun Ajaran {tahun}" if tahun else ""))
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 18)
        canvas.drawRightString(right, b1, plabel)
        canvas.setFillColor(ACCENT_300)
        _spaced(canvas, right, b2, "RAPORT KELAS" if umum_only else "RAPORT TAHFIDZ", "Helvetica-Bold", 8.5, 1.8, align="right")
        canvas.restoreState()
        draw_common(canvas)

    def on_later(canvas, _doc) -> None:
        canvas.saveState()
        y = PAGE_H - 13 * mm
        canvas.setFont("Helvetica-Bold", 10)
        canvas.setFillColor(INK)
        canvas.drawString(MARGIN, y, madrasah)
        canvas.setFont("Helvetica", 9.5)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(PAGE_W - MARGIN, y, f"Raport {nama}  ·  {plabel}  ·  {label}")
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN, y - 3.5 * mm, PAGE_W - MARGIN, y - 3.5 * mm)
        canvas.restoreState()
        draw_common(canvas)

    bottom = FOOTER_Y + 9 * mm
    first_top = PAGE_H - HEADER_H - 8 * mm
    later_top = PAGE_H - 21 * mm
    templates = [
        PageTemplate(id=f"First{idx}", frames=[Frame(MARGIN, bottom, CONTENT_W, first_top - bottom, id=f"f{idx}",
                                                     leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)],
                     onPage=on_first, autoNextPageTemplate=f"Later{idx}"),
        PageTemplate(id=f"Later{idx}", frames=[Frame(MARGIN, bottom, CONTENT_W, later_top - bottom, id=f"l{idx}",
                                                     leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)],
                     onPage=on_later),
    ]
    gap = 5 * mm

    # ---------- Identitas ----------
    pill = (Pill(label, OK, OK_SOFT, OK_LINE) if final else Pill(label, WARN, WARN_SOFT, WARN_LINE))
    kv_rows = [[Paragraph("Bulan", st["kv_l"]), Paragraph(_esc(plabel), st["kv_r"])],
               [Paragraph("Guru kelas", st["kv_l"]), Paragraph(_esc(d.get("guru") or "–"), st["kv_r"])]]
    if final and entry.get("finalized_at"):
        kv_rows.append([Paragraph("Difinalisasi", st["kv_l"]),
                        Paragraph(format_datetime_id(parse_iso(entry["finalized_at"])), st["kv_r"])])
    else:
        kv_rows.append([Paragraph("Dicetak", st["kv_l"]), Paragraph(format_datetime_id(printed_at), st["kv_r"])])
    kv_rows.append([Paragraph("Status", st["kv_l"]), pill])
    right_w = CONTENT_W * 0.44
    kv = Table(kv_rows, colWidths=[right_w * 0.36, right_w * 0.64])
    kv.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
    ]))
    ident_sub = " · ".join(x for x in (f"NIS {d['murid']['nis']}" if d["murid"].get("nis") else "",
                                       f"Kelas {d['kelas']}") if x)
    who = [Paragraph("RAPORT MURID", st["eyebrow"]), Spacer(1, 3), Paragraph(_esc(nama), st["name"]),
           Spacer(1, 2), Paragraph(_esc(ident_sub), st["sub"])]
    story: list = [_flat(Table([[who, "", kv]], colWidths=[CONTENT_W - right_w - gap, gap, right_w])),
                   Spacer(1, 7 * mm)]

    if not umum_only:
        # ---------- Level & kenaikan ----------
        lv = d["level"]
        kn = d["kenaikan"]
        if lv["naik"]:
            status_txt, sc = f"Naik ke level {lv['akhir']}", OK
        elif lv.get("maks"):
            status_txt, sc = "Memenuhi syarat · sudah level maksimal (15)", OK
        elif kn["status"] == "ya":
            status_txt, sc = f"Memenuhi syarat · akan naik ke level {lv['akhir']} saat final", OK
        elif kn["status"] == "belum_ujian":
            status_txt, sc = "Tetap · belum ujian akhir bulan", WARN
        else:
            status_txt, sc = "Tetap · belum memenuhi syarat", ERR
        if not final and lv["naik"]:
            status_txt = f"Memenuhi syarat · naik ke level {lv['akhir']} saat raport final"
        lvl_box = [Paragraph("LEVEL HAFALAN", st["card_l"]), Spacer(1, 3),
                   Paragraph(f"{lv['awal']} <font color='#8b9493'>&#8594;</font> {lv['akhir']}", st["lvl"]),
                   Paragraph(_esc(status_txt), ParagraphStyle("lvs", parent=st["card_p"], fontSize=10, textColor=sc))]
        syarat_rows = []
        for s in kn["syarat"]:
            v = s["nilai"]
            shown = "–" if v is None else (str(v) if s["kode"] == "kehadiran" else _num(v))
            if s["kode"] == "kehadiran":
                shown = f"{shown} kali"
            if s["lulus"] is None:
                res, col = "Belum ujian", WARN
            elif s["lulus"]:
                res, col = "Terpenuhi", OK
            else:
                res, col = "Belum", ERR
            syarat_rows.append([Paragraph(_esc(s["label"]), st["cell"]), Paragraph(shown, st["cellr"]),
                                Paragraph(res, ParagraphStyle("sy", parent=st["cellr"], textColor=col))])
        sy_w = CONTENT_W * 0.6
        syarat = _grid([[Paragraph("SYARAT NAIK LEVEL", st["th"]), Paragraph("NILAI", st["thr"]),
                         Paragraph("HASIL", st["thr"])]] + syarat_rows, [sy_w * 0.56, sy_w * 0.2, sy_w * 0.24], st)
        lvl_w = CONTENT_W - sy_w - gap
        lvl_t = Table([[lvl_box]], colWidths=[lvl_w])
        lvl_t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), BRAND_50), ("BOX", (0, 0), (-1, -1), 0.6, BRAND_100),
                                   ("ROUNDEDCORNERS", [6, 6, 6, 6]), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 9),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
        judul, alasan = keterangan_level(d, final)
        lulus = kn["status"] == "ya"
        ket = Table([[[Paragraph(f"<b>{_esc(judul)}</b>", st["note"])] +
                      ([Spacer(1, 2), Paragraph(_esc(alasan), st["card_s"])] if alasan else [])]],
                    colWidths=[CONTENT_W])
        ket.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), OK_SOFT if lulus else WARN_SOFT),
            ("BOX", (0, 0), (-1, -1), 0.6, OK_LINE if lulus else WARN_LINE), ("ROUNDEDCORNERS", [6, 6, 6, 6]),
            ("LEFTPADDING", (0, 0), (-1, -1), 11), ("RIGHTPADDING", (0, 0), (-1, -1), 11),
            ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
        story += [KeepTogether([_flat(Table([[lvl_t, "", syarat]], colWidths=[lvl_w, gap, sy_w])), Spacer(1, 3 * mm),
                                ket]), Spacer(1, 7 * mm)]

        # ---------- Ringkasan capaian hafalan (snapshot lama tidak punya kolom ini) ----------
        z = d["ziyadah"]
        h = d["kehadiran"]
        if "hari" in z:
            sc_w = (CONTENT_W - 3 * gap) / 4
            stat = [
                _stat_card("Surah saat ini", z.get("surat_terakhir") or "–",
                           f"Setoran terakhir: {z['setoran_terakhir']}" if z.get("setoran_terakhir")
                           else "Belum ada setoran ziyadah", st, sc_w),
                _stat_card("Hafalan bulan ini", z["jumlah"] if z["baris"] else "–", "Ziyadah yang disetor", st, sc_w),
                _stat_card("Rata-rata setoran", f"{_num(z['rata_baris'])} baris" if z.get("rata_baris") is not None
                           else "–", "Per hari setoran ziyadah", st, sc_w),
                _stat_card("Hari setoran ziyadah", f"{z['hari']} hari",
                           f"Dari {h['pertemuan']} pertemuan · {h['H']} hari hadir", st, sc_w),
            ]
            story += [KeepTogether([_section("Ringkasan capaian hafalan", st), Spacer(1, 3 * mm),
                                    _flat(Table([[stat[0], "", stat[1], "", stat[2], "", stat[3]]],
                                                colWidths=[sc_w, gap, sc_w, gap, sc_w, gap, sc_w]))]),
                      Spacer(1, 7 * mm)]

        # ---------- Nilai akhir bulan: tiga nilai terpisah ----------
        pk = d["peringkat"]
        n = pk["jumlah"]
        uj = d["ujian"]
        z = d["ziyadah"]
        m = d["murajaah"]
        card_w = (CONTENT_W - 2 * gap) / 3
        cards = [
            _nilai_card("Ujian akhir bulan", uj, st,
                        [f"{uj['jumlah_soal']} soal · {format_date_id(date.fromisoformat(uj['date']))}" if uj else
                         "Belum ujian bulan ini", _rank(pk.get("ujian"), n)], card_w),
            _nilai_card("Rata-rata ziyadah", z, st, [f"{z['n']} setoran dinilai", _rank(pk.get("ziyadah"), n)], card_w),
            _nilai_card("Rata-rata murajaah", m, st, [f"PR {_num(m['pr']['nilai'])} · Setoran ulang "
                                                      f"{_num(m['ulang']['nilai'])}", _rank(pk.get("murajaah"), n)],
                        card_w),
        ]
        if pk.get("overall"):
            ov = f"Peringkat keseluruhan di kelas: <b>{pk['overall']} dari {n}</b>" + (
                " (sementara — belum ada ujian di kelas)" if pk.get("sementara") else "")
        elif pk.get("overall_mode") == "belum_ujian":
            ov = "Peringkat keseluruhan di kelas: <b>belum ada</b> (belum ujian akhir bulan)"
        else:
            ov = "Peringkat keseluruhan di kelas: –"
        story += [KeepTogether([
            _section("Nilai akhir bulan", st, "tiga nilai terpisah, tanpa nilai gabungan"), Spacer(1, 3 * mm),
            _flat(Table([[cards[0], "", cards[1], "", cards[2]]], colWidths=[card_w, gap, card_w, gap, card_w])),
            Spacer(1, 2.5 * mm), Paragraph(ov, st["muted"])]), Spacer(1, 7 * mm)]

        # ---------- Kehadiran + hafalan ----------
        h = d["kehadiran"]
        hadir_tbl = _grid(
            [[Paragraph(x, st["thc"]) for x in ("HADIR", "SAKIT", "IZIN", "ALPA", "PERSEN")],
             [Paragraph(str(h["H"]), st["cellc"]), Paragraph(str(h["S"]), st["cellc"]),
              Paragraph(str(h["I"]), st["cellc"]), Paragraph(str(h["A"]), st["cellc"]),
              Paragraph(f"{_num(h['pct'])}%" if h["pct"] is not None else "–", st["cellc"])]],
            [CONTENT_W / 5] * 5, st)
        absen = h.get("absen")
        absen_rows = []
        if absen is not None:
            absen_rows = [Spacer(1, 1.5 * mm), Paragraph(
                f"<b>Tidak hadir:</b> {len(absen)} hari ({_esc(_tanggal_absen(absen))})" if absen
                else "<b>Tidak hadir:</b> 0 hari", st["cell"])]
            if "hari" in z:
                absen_rows.append(Paragraph(f"<b>Setoran ziyadah:</b> {z['hari']} hari dari {h['H']} hari hadir",
                                            st["cell"]))
        story += [KeepTogether([_section("Kehadiran", st, f"{h['pertemuan']} pertemuan Tahfidz (setoran + tajwid)"),
                                Spacer(1, 2 * mm), hadir_tbl, *absen_rows, Spacer(1, 1 * mm),
                                Paragraph("Persen hadir = hadir ÷ (hadir + izin + alpa); sakit tidak dihitung.",
                                          st["small"])]), Spacer(1, 7 * mm)]

        hf_rows = [
            [Paragraph("ZIYADAH (HAFALAN BARU)", st["th"]), Paragraph("", st["th"])],
            [Paragraph("Total bulan ini", st["muted"]), Paragraph(_esc(z["jumlah"]), st["cellr"])],
            [Paragraph("Rentang hafalan", st["muted"]), Paragraph(_esc(z["rentang"] or "–"), st["cellr"])],
            [Paragraph("Rata-rata nilai efektif", st["muted"]),
             Paragraph(f"{_num(z['nilai'])} {_esc(z['label'])}" if z["nilai"] is not None else "–", st["cellr"])],
        ]
        if z.get("menunggu"):
            tgl = ", ".join(format_date_id(date.fromisoformat(x)) for x in z["menunggu"])
            hf_rows.append([Paragraph(f"Setoran {tgl} kurang dari minimal baris dan belum ditebus saat raport "
                                      "difinalisasi — dihitung Maqbul.", st["small"]), ""])
        mr_rows = [
            [Paragraph("MURAJAAH", st["th"]), Paragraph("", st["th"])],
            [Paragraph("Total bulan ini", st["muted"]), Paragraph(_esc(m["jumlah"]), st["cellr"])],
            [Paragraph(f"PR murajaah ({m['n_pr']} nilai)", st["muted"]),
             Paragraph(f"{_esc(m['jumlah_pr'])} · rata {_num(m['pr']['nilai'])}", st["cellr"])],
            [Paragraph(f"Setoran ulang ({m['n_ulang']} nilai)", st["muted"]),
             Paragraph(f"{_esc(m['jumlah_ulang'])} · rata {_num(m['ulang']['nilai'])}", st["cellr"])],
            [Paragraph("Rata-rata murajaah", st["muted"]),
             Paragraph(f"{_num(m['nilai'])} {_esc(m['label'])}" if m["nilai"] is not None else "–", st["cellr"])],
        ]
        half = (CONTENT_W - gap) / 2
        head_span = [("SPAN", (0, 0), (-1, 0))]
        span = [("SPAN", (0, len(hf_rows) - 1), (-1, len(hf_rows) - 1))] if z.get("menunggu") else []
        hf = _grid(hf_rows, [half * 0.42, half * 0.58], st, extra=head_span + span)
        mr = _grid(mr_rows, [half * 0.42, half * 0.58], st, extra=head_span)
        story += [KeepTogether([_section("Hafalan bulan ini", st, "juz · lembar · halaman · baris"), Spacer(1, 2 * mm),
                                _flat(Table([[hf, "", mr]], colWidths=[half, gap, half])),
                                Paragraph("Rata-rata murajaah = (rata-rata PR + rata-rata setoran ulang) ÷ 2; bila salah "
                                          "satu tidak ada, dipakai yang ada. Total murajaah = semua PR yang disetor + "
                                          "setoran ulang.", st["small"])]), Spacer(1, 7 * mm)]

        # ---------- Rincian ujian ----------
        if uj:
            rows = [[Paragraph(x, s) for x, s in (("NO", st["th"]), ("SOAL (AYAT AWAL)", st["th"]), ("SALAH", st["thc"]),
                                                  ("DIKASIH TAHU", st["thc"]), ("POTONGAN", st["thr"]))]]
            for s in uj["soal"]:
                rows.append([Paragraph(f"{s['nomor']:02d}", st["muted"]),
                             Paragraph(_esc(s["label"]) + (" <font color='#b42318'><b>· HANCUR</b></font>"
                                                           if s["hancur"] else ""), st["cell"]),
                             Paragraph(str(s["salah"]), st["cellc"]), Paragraph(f"{s['tahu']}/3", st["cellc"]),
                             Paragraph(f"−{_num(s['potongan'])}" if s["potongan"] else "0", st["cellr"])])
            rows.append([Paragraph("", st["cell"]), Paragraph("Nilai = 100 − total potongan", st["cellb"]), "", "",
                         Paragraph(f"{_num(uj['nilai'])} {_esc(uj['label'])}", st["cellr"])])
            ut = _grid(rows, [10 * mm, CONTENT_W - 10 * mm - 22 * mm - 28 * mm - 26 * mm, 22 * mm, 28 * mm, 26 * mm], st,
                       extra=[("LINEABOVE", (0, -1), (-1, -1), 0.8, INK), ("SPAN", (1, -1), (3, -1))])
            story += [_section("Rincian ujian akhir bulan", st,
                               f"{uj['jumlah_soal']} soal · bobot {_num(uj['bobot'])} per soal"),
                      Spacer(1, 2 * mm), ut,
                      Paragraph("Salah −0,5 · dikasih tahu −1 · dikasih tahu ke-3 = soal hancur (potongan seluruh bobot).",
                                st["small"]), Spacer(1, 7 * mm)]
        else:
            story += [KeepTogether([_section("Rincian ujian akhir bulan", st), Spacer(1, 2 * mm),
                                    Paragraph("Murid belum mengikuti ujian akhir bulan ini, sehingga belum bisa naik level.",
                                              st["muted"])]), Spacer(1, 7 * mm)]

        # ---------- Materi tajwid & tahsin ----------
        materi = d.get("materi") or []
        if materi:
            rows = [[Paragraph(x, st["th"]) for x in ("TANGGAL", "TAJWID", "TAHSIN")]]
            for x in materi:
                rows.append([Paragraph(format_date_id(date.fromisoformat(x["date"])), st["muted"]),
                             Paragraph(_esc(x["tajwid"] or "–"), st["cell"]), Paragraph(_esc(x["tahsin"] or "–"),
                                                                                        st["cell"])])
            mt = _grid(rows, [30 * mm, (CONTENT_W - 30 * mm) / 2, (CONTENT_W - 30 * mm) / 2], st)
            story += [_section("Materi tajwid & tahsin bulan ini", st, "sama untuk sekelas"), Spacer(1, 2 * mm), mt,
                      Spacer(1, 7 * mm)]
        else:
            story += [KeepTogether([_section("Materi tajwid & tahsin bulan ini", st), Spacer(1, 2 * mm),
                                    Paragraph("Tidak ada catatan materi bulan ini.", st["muted"])]), Spacer(1, 7 * mm)]

    if umum_only:
        story += _umum_story(d, st, gap, ringkas_judul="Ringkasan isian per pertemuan")
    elif d.get("umum"):
        story += _umum_story(d["umum"], st, gap, ringkas_judul="Modul umum bulan ini")

    # ---------- Catatan guru + tanda tangan ----------
    cat = d.get("catatan_guru") or ""
    note = Table([[[Paragraph("CATATAN GURU KELAS", st["eyebrow"]), Spacer(1, 4),
                    Paragraph(_esc(cat).replace("\n", "<br/>") if cat else "–", st["note"] if cat else st["muted"])]]],
                 colWidths=[CONTENT_W])
    note.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINE), ("BACKGROUND", (0, 0), (-1, -1), SAND),
                              ("ROUNDEDCORNERS", [6, 6, 6, 6]), ("LEFTPADDING", (0, 0), (-1, -1), 11),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 11), ("TOPPADDING", (0, 0), (-1, -1), 9),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 12)]))
    sign_w = (CONTENT_W - 2 * gap) / 2

    def sign(role: str, who: str) -> list:
        return [Paragraph(role, st["sign_l"]), Spacer(1, 20 * mm),
                _flat(Table([[""]], colWidths=[sign_w * 0.7]), [("LINEBELOW", (0, 0), (-1, -1), 0.7, INK)]),
                Spacer(1, 3), Paragraph(_esc(who) if who else "(&nbsp;" + "&nbsp;" * 40 + ")", st["sign_n"])]

    signs = _flat(Table([[sign("Guru kelas", d.get("guru") or ""), "", sign("Kepala madrasah", "")]],
                        colWidths=[sign_w, 2 * gap, sign_w]), [("ALIGN", (0, 0), (-1, -1), "CENTER")])
    story.append(KeepTogether([note, Spacer(1, 9 * mm),
                               Paragraph(f"........................., {_esc(plabel)}", ParagraphStyle(
                                   "place", parent=st["muted"], alignment=TA_RIGHT)), Spacer(1, 5 * mm), signs]))
    return templates, story


def build_raport_zip(entries: list[tuple[str, dict]], printed_at: datetime) -> bytes:
    """entries = [(nama file, entry)]."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, e in entries:
            zf.writestr(name, build_raport_pdf(e, printed_at))
    return buf.getvalue()


__all__ = ["build_raport_bundle", "build_raport_pdf", "build_raport_zip", "keterangan_level"]
