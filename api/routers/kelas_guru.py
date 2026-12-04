"""Endpoint guru: Kelas Saya, pertemuan, absensi murid (tahap 1), isian Tahfidz harian (tahap 2), ujian (tahap 3),
dashboard (tahap 4), raport bulanan (tahap 5)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response

from api.auth import ctx, require_guru
from api.schemas import (
    PERIOD_RE,
    PertemuanIn,
    RaportCatatanIn,
    RaportFinalizeIn,
    RaportReopenIn,
    UjianFinishIn,
    UjianKlikIn,
    UjianReasonIn,
    UjianStartIn,
    murid_detail_out,
    murid_out,
    murid_profil_out,
    pertemuan_out,
)
from api.state import AppContext
from core.kelas import Mark
from core.models import AppError, User
from core.timeutil import period_of, wib_date

router = APIRouter(prefix="/api/kelas")


@router.get("/mine")
def kelas_mine(user: User = Depends(require_guru), c: AppContext = Depends(ctx)) -> dict:
    return {"today": wib_date(c.clock()).isoformat(), "kelas": c.kelas.mine(user)}


@router.get("/{kelas}/pertemuan/{day}/{code}")
def get_pertemuan(kelas: str, day: date, code: str, user: User = Depends(require_guru),
                  c: AppContext = Depends(ctx)) -> dict:
    return pertemuan_out(c.kelas.get_pertemuan(user, kelas, day, code))


@router.put("/{kelas}/pertemuan/{day}/{code}")
def put_pertemuan(kelas: str, day: date, code: str, body: PertemuanIn, user: User = Depends(require_guru),
                  c: AppContext = Depends(ctx)) -> dict:
    v = c.kelas.save_pertemuan(
        user, kelas, day, code, mode=body.mode, catatan_tajwid=body.catatan_tajwid,
        catatan_tahsin=body.catatan_tahsin, marks=[Mark(m.murid_id, m.status, m.catatan) for m in body.absensi],
        setoran=[s.to_core() for s in body.setoran], isian=[i.to_core() for i in body.isian],
        kelas_values=body.kelas_values)
    return pertemuan_out(v)


@router.get("/{kelas}/murid")
def list_murid(kelas: str, user: User = Depends(require_guru), c: AppContext = Depends(ctx)) -> list[dict]:
    return [murid_out(m) for m in c.kelas.murid_of_kelas(user, kelas)]


@router.get("/{kelas}/murid/{murid_id}")
def murid_detail(kelas: str, murid_id: str, period: str | None = Query(default=None),
                 user: User = Depends(require_guru), c: AppContext = Depends(ctx)) -> dict:
    p = period or period_of(wib_date(c.clock()))
    if not PERIOD_RE.match(p):
        raise AppError("VALIDATION_ERROR", "Periode harus YYYY-MM.", 422)
    return murid_detail_out(c.kelas.murid_detail(user, kelas, murid_id, p))


# --- dashboard pemantauan (tahap 4) -------------------------------------------------


@router.get("/{kelas}/dashboard")
def kelas_dashboard(kelas: str, period: str | None = Query(default=None), user: User = Depends(require_guru),
                    c: AppContext = Depends(ctx)) -> dict:
    p = _period(c, period)
    return c.kelas.dashboard.kelas_dashboard(user, kelas, p)


@router.get("/{kelas}/murid/{murid_id}/profil")
def murid_profil(kelas: str, murid_id: str, period: str | None = Query(default=None),
                 user: User = Depends(require_guru), c: AppContext = Depends(ctx)) -> dict:
    return murid_profil_out(c.kelas.dashboard.murid_profil(user, kelas, murid_id, _period(c, period)))


# --- ujian akhir bulan (tahap 3) ---------------------------------------------------


def _period(c: AppContext, period: str | None) -> str:
    p = period or period_of(wib_date(c.clock()))
    if not PERIOD_RE.match(p):
        raise AppError("VALIDATION_ERROR", "Periode harus YYYY-MM.", 422)
    return p


@router.get("/{kelas}/ujian")
def ujian_overview(kelas: str, period: str | None = Query(default=None), user: User = Depends(require_guru),
                   c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.overview(user, kelas, _period(c, period))


@router.post("/{kelas}/ujian", status_code=201)
def ujian_start(kelas: str, body: UjianStartIn, user: User = Depends(require_guru),
                c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.start(user, kelas, body.murid_id, [s.model_dump() for s in body.soal], body.period)


@router.get("/{kelas}/ujian/{ujian_id}")
def ujian_get(kelas: str, ujian_id: str, user: User = Depends(require_guru), c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.get(user, kelas, ujian_id)


@router.put("/{kelas}/ujian/{ujian_id}")
def ujian_save(kelas: str, ujian_id: str, body: UjianKlikIn, user: User = Depends(require_guru),
               c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.save_progress(user, kelas, ujian_id, [k.model_dump() for k in body.klik])


@router.post("/{kelas}/ujian/{ujian_id}/finish")
def ujian_finish(kelas: str, ujian_id: str, body: UjianFinishIn, user: User = Depends(require_guru),
                 c: AppContext = Depends(ctx)) -> dict:
    klik = None if body.klik is None else [k.model_dump() for k in body.klik]
    return c.kelas.ujian.finish(user, kelas, ujian_id, klik)


@router.post("/{kelas}/ujian/{ujian_id}/cancel")
def ujian_cancel(kelas: str, ujian_id: str, body: UjianReasonIn, user: User = Depends(require_guru),
                 c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.cancel(user, kelas, ujian_id, body.reason)


@router.post("/{kelas}/ujian/{ujian_id}/reopen")
def ujian_reopen(kelas: str, ujian_id: str, body: UjianReasonIn, user: User = Depends(require_guru),
                 c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.reopen(user, kelas, ujian_id, body.reason)


# --- raport bulanan (tahap 5) ------------------------------------------------------


def _attachment(name: str) -> dict[str, str]:
    return {"Content-Disposition": f'attachment; filename="{name}"'}


@router.get("/{kelas}/raport")
def raport_list(kelas: str, period: str | None = Query(default=None), user: User = Depends(require_guru),
                c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.raport.kelas_raport(user, kelas, _period(c, period))


@router.put("/{kelas}/raport/{period}")
def raport_catatan(kelas: str, period: str, body: RaportCatatanIn, user: User = Depends(require_guru),
                   c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.raport.set_catatan(user, kelas, _period(c, period), body.murid_id, body.catatan)


@router.post("/{kelas}/raport/{period}/finalize")
def raport_finalize(kelas: str, period: str, body: RaportFinalizeIn, user: User = Depends(require_guru),
                    c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.raport.finalize(user, kelas, _period(c, period), body.murid_ids)


@router.post("/{kelas}/raport/{period}/reopen")
def raport_reopen(kelas: str, period: str, body: RaportReopenIn, user: User = Depends(require_guru),
                  c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.raport.reopen(user, kelas, _period(c, period), body.reason, body.murid_ids)


@router.get("/{kelas}/raport/{period}/zip")
def raport_zip(kelas: str, period: str, user: User = Depends(require_guru), c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.raport.zip(user, kelas, _period(c, period))
    return Response(data, media_type="application/zip", headers=_attachment(name))


@router.get("/{kelas}/raport/{period}/pdf")
def raport_pdf_semua(kelas: str, period: str, user: User = Depends(require_guru),
                     c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.raport.pdf_semua(user, kelas, _period(c, period))
    return Response(data, media_type="application/pdf", headers=_attachment(name))


@router.get("/{kelas}/raport/{period}/{murid_id}/pdf")
def raport_pdf(kelas: str, period: str, murid_id: str, user: User = Depends(require_guru),
               c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.raport.pdf(user, kelas, _period(c, period), murid_id)
    return Response(data, media_type="application/pdf", headers=_attachment(name))


# --- raport semester (K76+) -------------------------------------------------------------------------------


@router.get("/{kelas}/semester")
def semester_list(kelas: str, user: User = Depends(require_guru), c: AppContext = Depends(ctx)) -> dict:
    c.kelas.raport._authorize(user, kelas)
    return {"semester": c.kelas.semester.list_semester(include_inactive=False)}


@router.get("/{kelas}/semester/{sid}")
def semester_raport(kelas: str, sid: str, user: User = Depends(require_guru), c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.semester.kelas_raport(user, kelas, sid)


@router.put("/{kelas}/semester/{sid}")
def semester_catatan(kelas: str, sid: str, body: RaportCatatanIn, user: User = Depends(require_guru),
                     c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.semester.set_catatan(user, kelas, sid, body.murid_id, body.catatan)


@router.post("/{kelas}/semester/{sid}/finalize")
def semester_finalize(kelas: str, sid: str, body: RaportFinalizeIn, user: User = Depends(require_guru),
                      c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.semester.finalize(user, kelas, sid, body.murid_ids)


@router.post("/{kelas}/semester/{sid}/reopen")
def semester_reopen(kelas: str, sid: str, body: RaportReopenIn, user: User = Depends(require_guru),
                    c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.semester.reopen(user, kelas, sid, body.reason, body.murid_ids)


@router.get("/{kelas}/semester/{sid}/pdf")
def semester_pdf_semua(kelas: str, sid: str, user: User = Depends(require_guru),
                       c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.semester.pdf_semua(user, kelas, sid)
    return Response(data, media_type="application/pdf", headers=_attachment(name))


@router.get("/{kelas}/semester/{sid}/{murid_id}/pdf")
def semester_pdf(kelas: str, sid: str, murid_id: str, user: User = Depends(require_guru),
                 c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.semester.pdf(user, kelas, sid, murid_id)
    return Response(data, media_type="application/pdf", headers=_attachment(name))
