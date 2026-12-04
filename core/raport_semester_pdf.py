"""Raport semester PDF (reportlab, A4) — gaya sama dengan raport bulanan (`core/raport_pdf.py`).

Masukan = entry `SemesterService._entries` (status + data snapshot). Satu PDF bisa berisi banyak murid: tiap murid
mulai di halaman baru dengan nomor halaman sendiri.
"""

from __future__ import annotations

import io
from datetime import date, datetime

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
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

from core.raport_pdf import (
    ACCENT,
    ACCENT_300,
    BRAND,
    BRAND_50,
    BRAND_100,
    BULAN_PENDEK,
    CONTENT_W,
    FOOTER_Y,
    HEADER_H,
    INK,
    LINE,
    MARGIN,
    MUTED,
    OK,
    OK_LINE,
    OK_SOFT,
    PAGE_H,
    PAGE_W,
    PREDIKAT_COLOR,
    SAND,
    STATUS_ABSEN,
    WARN,
    WARN_LINE,
    WARN_SOFT,
    _esc,
    _flat,
    _grid,
    _nilai_card,
    _num,
    _section,
    _stat_card,
    _styles,
)
from core.slip import Pill, _khatam, _spaced
from core.timeutil import format_date_id, format_datetime_id, parse_iso


def _tanggal_absen(absen: list[dict]) -> str:
    """Lintas bulan: 'Alpa 5 & 23 Okt, 3 Nov · Sakit 12 Okt'."""
    parts = []
    for kode, nama in STATUS_ABSEN:
        ds = sorted(date.fromisoformat(a["date"]) for a in absen if a["status"] == kode)
        if not ds:
            continue
        per_bulan: dict[tuple[int, int], list[str]] = {}
        for x in ds:
            per_bulan.setdefault((x.year, x.month), []).append(str(x.day))
        txt = []
        for (_, m), hari in per_bulan.items():
            t = hari[0] if len(hari) == 1 else ", ".join(hari[:-1]) + " & " + hari[-1]
            txt.append(f"{t} {BULAN_PENDEK[m]}")
        parts.append(f"{nama} {', '.join(txt)}")
    return " · ".join(parts)


def _pred(v: float | None, st: dict) -> Paragraph:
    if v is None:
        return Paragraph("–", st["cellc"])
    from core.raport_pdf import label_predikat

    lab = label_predikat(v)
    col = PREDIKAT_COLOR.get(lab.lower(), INK).hexval().replace("0x", "#")
    return Paragraph(f"<b>{_num(v)}</b> <font color='{col}' size='8.5'>{lab}</font>", st["cellc"])


def build_semester_bundle(entries: list[dict], printed_at: datetime, title: str | None = None) -> bytes:
    buf = io.BytesIO()
    first = entries[0]["data"]
    templates, story = [], []
    for i, e in enumerate(entries):
        tpl, part = _parts(e, printed_at, i)
        templates += tpl
        if i:
            story += [NextPageTemplate(tpl[0].id), PageBreak()]
        story += part
    bottom = FOOTER_Y + 9 * mm
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                          bottomMargin=bottom, author=first.get("madrasah") or "Madrasah",
                          title=title or f"Raport semester {first['murid']['nama']} {first['semester']['nama']}",
                          subject="Raport Semester")
    doc.addPageTemplates(templates)
    doc.build(story)
    return buf.getvalue()


def _parts(entry: dict, printed_at: datetime, idx: int) -> tuple[list[PageTemplate], list]:
    d = entry["data"]
    st = _styles()
    final = entry["status"] == "final"
    lbl = "FINAL" if final else "DRAFT"
    madrasah = d.get("madrasah") or "Madrasah"
    nama = d["murid"]["nama"]
    sem = d["semester"]
    tahun = (d.get("tahun_ajaran") or "").strip()
    tahfidz = d.get("jenis") == "tahfidz"
    start = {"page": 1}
    gap = 5 * mm

    def common(canvas) -> None:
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
        canvas.drawString(MARGIN, FOOTER_Y, f"{madrasah}  ·  Raport semester {nama}  ·  {sem['nama']}  ·  {lbl}")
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
        canvas.setStrokeColor(ACCENT_300)
        canvas.setLineWidth(1.2)
        _khatam(canvas, MARGIN + 5 * mm, (b1 + b2) / 2 + 1.6 * mm, 8 * mm)
        tx = MARGIN + 14 * mm
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 18)
        canvas.drawString(tx, b1, madrasah)
        canvas.setFillColor(colors.HexColor("#cfe4e8"))
        canvas.setFont("Helvetica", 10)
        canvas.drawString(tx, b2, "Laporan perkembangan semester" + (f"  ·  Tahun Ajaran {tahun}" if tahun else ""))
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 18)
        canvas.drawRightString(PAGE_W - MARGIN, b1, sem["nama"])
        canvas.setFillColor(ACCENT_300)
        _spaced(canvas, PAGE_W - MARGIN, b2, "RAPORT SEMESTER", "Helvetica-Bold", 8.5, 1.8, align="right")
        canvas.restoreState()
        common(canvas)

    def on_later(canvas, _doc) -> None:
        canvas.saveState()
        y = PAGE_H - 13 * mm
        canvas.setFont("Helvetica-Bold", 10)
        canvas.setFillColor(INK)
        canvas.drawString(MARGIN, y, madrasah)
        canvas.setFont("Helvetica", 9.5)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(PAGE_W - MARGIN, y, f"Raport semester {nama}  ·  {sem['nama']}  ·  {lbl}")
        canvas.setStrokeColor(LINE)
        canvas.line(MARGIN, y - 3.5 * mm, PAGE_W - MARGIN, y - 3.5 * mm)
        canvas.restoreState()
        common(canvas)

    bottom = FOOTER_Y + 9 * mm
    first_top = PAGE_H - HEADER_H - 8 * mm
    later_top = PAGE_H - 21 * mm
    templates = [
        PageTemplate(id=f"SFirst{idx}", frames=[Frame(MARGIN, bottom, CONTENT_W, first_top - bottom, id=f"sf{idx}",
                                                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)],
                     onPage=on_first, autoNextPageTemplate=f"SLater{idx}"),
        PageTemplate(id=f"SLater{idx}", frames=[Frame(MARGIN, bottom, CONTENT_W, later_top - bottom, id=f"sl{idx}",
                                                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)],
                     onPage=on_later),
    ]

    # ---------- Identitas ----------
    pill = Pill(lbl, OK, OK_SOFT, OK_LINE) if final else Pill(lbl, WARN, WARN_SOFT, WARN_LINE)
    kv_rows = [[Paragraph("Semester", st["kv_l"]),
                Paragraph(f"{format_date_id(date.fromisoformat(sem['dari']))} – "
                          f"{format_date_id(date.fromisoformat(sem['sampai']))}", st["kv_r"])],
               [Paragraph("Guru kelas", st["kv_l"]), Paragraph(_esc(d.get("guru") or "–"), st["kv_r"])]]
    if final and entry.get("finalized_at"):
        kv_rows.append([Paragraph("Difinalisasi", st["kv_l"]),
                        Paragraph(format_datetime_id(parse_iso(entry["finalized_at"])), st["kv_r"])])
    else:
        kv_rows.append([Paragraph("Dicetak", st["kv_l"]), Paragraph(format_datetime_id(printed_at), st["kv_r"])])
    kv_rows.append([Paragraph("Status", st["kv_l"]), pill])
    right_w = CONTENT_W * 0.5
    kv = Table(kv_rows, colWidths=[right_w * 0.3, right_w * 0.7])
    kv.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (1, -1), "RIGHT")]))
    sub = " · ".join(x for x in (f"NIS {d['murid']['nis']}" if d["murid"].get("nis") else "",
                                 f"Kelas {d['kelas']}", sem["bulan_label"]) if x)
    who = [Paragraph("RAPORT SEMESTER", st["eyebrow"]), Spacer(1, 3), Paragraph(_esc(nama), st["name"]),
           Spacer(1, 2), Paragraph(_esc(sub), st["sub"])]
    story: list = [_flat(Table([[who, "", kv]], colWidths=[CONTENT_W - right_w - gap, gap, right_w])),
                   Spacer(1, 6 * mm)]

    if d.get("bulan_kurang"):
        from core.timeutil import period_label

        txt = ", ".join(period_label(p) for p in d["bulan_kurang"])
        box = Table([[Paragraph(f"<b>Raport bulanan belum lengkap:</b> {_esc(txt)} belum final. Nilai di bawah hanya "
                                "dari bulan yang sudah final; raport semester bisa difinalisasi setelah semua bulan "
                                "final.", st["card_s"])]], colWidths=[CONTENT_W])
        box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), WARN_SOFT), ("BOX", (0, 0), (-1, -1), 0.6, WARN_LINE),
                                 ("ROUNDEDCORNERS", [6, 6, 6, 6]), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 7),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
        story += [box, Spacer(1, 6 * mm)]

    if tahfidz:
        lv, pk, z, m, uj, h = d["level"], d.get("peringkat") or {}, d["ziyadah"], d["murajaah"], d["ujian"], d["kehadiran"]
        naik = lv.get("naik_bulan") or []
        lvl_txt = (f"Naik level di {', '.join(naik)}" if naik else "Tidak ada kenaikan level semester ini")
        if pk.get("overall"):
            rk = f"Peringkat semester: <b>{pk['overall']} dari {pk['jumlah']}</b>" + (
                " (sementara — belum ada ujian di kelas)" if pk.get("sementara") else "")
        elif pk.get("overall_mode") == "belum_ujian":
            rk = "Peringkat semester: <b>belum ada</b> (belum ada nilai ujian)"
        else:
            rk = "Peringkat semester: –"
        lvl_box = Table([[[Paragraph("LEVEL HAFALAN SEMESTER", st["card_l"]), Spacer(1, 3),
                           Paragraph(f"{lv['awal']} <font color='#8b9493'>&#8594;</font> {lv['akhir']}", st["lvl"]),
                           Paragraph(_esc(lvl_txt), ParagraphStyle("lv", parent=st["card_s"], textColor=INK)),
                           Spacer(1, 3), Paragraph(rk, st["card_s"])]]], colWidths=[CONTENT_W])
        lvl_box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), BRAND_50),
                                     ("BOX", (0, 0), (-1, -1), 0.6, BRAND_100), ("ROUNDEDCORNERS", [6, 6, 6, 6]),
                                     ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                                     ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
        story += [lvl_box, Spacer(1, 7 * mm)]

        sc_w = (CONTENT_W - 3 * gap) / 4
        stat = [
            _stat_card("Surah terakhir", z.get("surat_terakhir") or "–",
                       f"Setoran terakhir: {z['setoran_terakhir']}" if z.get("setoran_terakhir") else "–", st, sc_w),
            _stat_card("Hafalan semester", z["jumlah"] if z["baris"] else "–", "Total ziyadah", st, sc_w),
            _stat_card("Rata-rata setoran", f"{_num(z['rata_baris'])} baris" if z.get("rata_baris") is not None
                       else "–", "Per hari setoran ziyadah", st, sc_w),
            _stat_card("Hari setoran ziyadah", f"{z['hari']} hari", f"{h['H']} hari hadir", st, sc_w),
        ]
        story += [KeepTogether([_section("Ringkasan capaian hafalan", st), Spacer(1, 3 * mm),
                                _flat(Table([[stat[0], "", stat[1], "", stat[2], "", stat[3]]],
                                            colWidths=[sc_w, gap, sc_w, gap, sc_w, gap, sc_w]))]), Spacer(1, 7 * mm)]

        card_w = (CONTENT_W - 2 * gap) / 3
        n_bulan = sum(1 for b in d["bulan"] if b["status"] == "final")
        cards = [_nilai_card("Rata-rata ujian", uj, st, [f"Dari {uj['n']} ujian bulanan"], card_w),
                 _nilai_card("Rata-rata ziyadah", z, st, [f"Dari {n_bulan} bulan"], card_w),
                 _nilai_card("Rata-rata murajaah", m, st, [f"Dari {n_bulan} bulan"], card_w)]
        story += [KeepTogether([_section("Nilai semester", st, "rata-rata nilai bulanan, tiga nilai terpisah"),
                                Spacer(1, 3 * mm),
                                _flat(Table([[cards[0], "", cards[1], "", cards[2]]],
                                            colWidths=[card_w, gap, card_w, gap, card_w]))]), Spacer(1, 7 * mm)]

        head = [Paragraph(x, st["th"] if i == 0 else st["thc"]) for i, x in
                enumerate(("BULAN", "UJIAN", "ZIYADAH", "MURAJAAH", "HADIR", "HAFALAN", "LEVEL"))]
        rows = [head]
        for b in d["bulan"]:
            if b["status"] != "final":
                ket = "belum berjalan" if b["status"] == "belum_berjalan" else "raport belum final"
                rows.append([Paragraph(_esc(b["label"]), st["cell"]),
                             Paragraph(f"<i>{ket}</i>", ParagraphStyle("k", parent=st["muted"], fontSize=9)),
                             "", "", "", "", ""])
                continue
            rows.append([Paragraph(_esc(b["label"]), st["cell"]), _pred(b.get("ujian"), st), _pred(b.get("ziyadah"), st),
                         _pred(b.get("murajaah"), st),
                         Paragraph(f"{_num(b['hadir_pct'])}%" if b.get("hadir_pct") is not None else "–", st["cellc"]),
                         Paragraph(_esc(b.get("jumlah") or "–") if b.get("baris") else "–", st["cellc"]),
                         Paragraph(f"{b['level_awal']} → {b['level_akhir']}" if b["naik"] else str(b["level_akhir"]),
                                   st["cellc"])])
        spans = [("SPAN", (1, i), (-1, i)) for i, b in enumerate(d["bulan"], start=1) if b["status"] != "final"]
        w = CONTENT_W
        tbl = _grid(rows, [w * 0.17, w * 0.14, w * 0.14, w * 0.14, w * 0.1, w * 0.2, w * 0.11], st, extra=spans)
        story += [KeepTogether([_section("Perkembangan per bulan", st, "dari raport bulanan final"), Spacer(1, 2 * mm),
                                tbl]), Spacer(1, 7 * mm)]
        story += _kehadiran(h, st, "pertemuan Tahfidz")

    if d.get("umum"):
        u = d["umum"]
        rows = [[Paragraph("KOLOM", st["th"]), Paragraph("RATA-RATA", st["thr"])]]
        for k in u["nilai"]:
            col = PREDIKAT_COLOR.get(k.get("predikat") or "", INK).hexval().replace("0x", "#")
            rows.append([Paragraph(_esc(k["label"]), st["cell"]),
                         Paragraph(f"{_num(k['nilai'])} <font color='{col}'>{_esc(k['predikat_label'])}</font>"
                                   if k.get("nilai") is not None else "–", st["cellr"])])
        if len(rows) > 1:
            story += [KeepTogether([_section("Nilai modul " + ("umum" if tahfidz else "kelas"), st,
                                             "rata-rata nilai bulanan"), Spacer(1, 2 * mm),
                                    _grid(rows, [CONTENT_W * 0.6, CONTENT_W * 0.4], st)]), Spacer(1, 7 * mm)]
        if not tahfidz:
            story += _kehadiran(u["kehadiran"], st, "pertemuan")

    # ---------- Catatan + tanda tangan ----------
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
                               Paragraph(f"........................., {format_date_id(date.fromisoformat(sem['sampai']))}",
                                         ParagraphStyle("pl", parent=st["muted"], alignment=TA_RIGHT)),
                               Spacer(1, 5 * mm), signs]))
    return templates, story


def _kehadiran(h: dict, st: dict, apa: str) -> list:
    tbl = _grid([[Paragraph(x, st["thc"]) for x in ("HADIR", "SAKIT", "IZIN", "ALPA", "PERSEN")],
                 [Paragraph(str(h["H"]), st["cellc"]), Paragraph(str(h["S"]), st["cellc"]),
                  Paragraph(str(h["I"]), st["cellc"]), Paragraph(str(h["A"]), st["cellc"]),
                  Paragraph(f"{_num(h['pct'])}%" if h["pct"] is not None else "–", st["cellc"])]],
                [CONTENT_W / 5] * 5, st)
    absen = h.get("absen") or []
    tidak = h["S"] + h["I"] + h["A"]
    return [KeepTogether([_section("Kehadiran semester", st, f"{h['pertemuan']} {apa}"), Spacer(1, 2 * mm), tbl,
                          Spacer(1, 1.5 * mm),
                          Paragraph(f"<b>Tidak hadir:</b> {tidak} hari" + (f" ({_esc(_tanggal_absen(absen))})"
                                                                            if absen else ""), st["cell"]),
                          Paragraph("Persen hadir = hadir ÷ (hadir + izin + alpa); sakit tidak dihitung.",
                                    st["small"])]), Spacer(1, 7 * mm)]


__all__ = ["build_semester_bundle"]
