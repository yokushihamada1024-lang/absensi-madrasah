"""Endpoint admin untuk kelas: murid, guru kelas, jadwal modul, ringkasan & koreksi isian pertemuan (absensi murid,
setoran Tahfidz), ujian, dashboard, dan raport (pantau, unduh, buka kembali). Koreksi admin wajib alasan dan tercatat
di audit."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response

from api.auth import ctx, require_admin
from api.schemas import (
    SemesterIn,
    PERIOD_RE,
    GuruKelasIn,
    JadwalIn,
    LevelIn,
    MuridCreateIn,
    MuridPatchIn,
    PertemuanAdminIn,
    RaportReopenIn,
    TemplateActiveIn,
    TemplateIn,
    UjianReasonIn,
    jadwal_out,
    murid_detail_out,
    murid_out,
    murid_profil_out,
    pertemuan_out,
)
from api.state import AppContext
from core.kelas import Mark
from core.models import AppError, User
from core.timeutil import period_label, period_of, wib_date

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])


def _period(c: AppContext, period: str | None) -> str:
    p = period or period_of(wib_date(c.clock()))
    if not PERIOD_RE.match(p):
        raise AppError("VALIDATION_ERROR", "Periode harus YYYY-MM.", 422)
    return p


# --- murid ------------------------------------------------------------------


@router.get("/murid")
def list_murid(kelas: str | None = None, include_inactive: bool = True, c: AppContext = Depends(ctx)) -> list[dict]:
    return [murid_out(m) for m in c.kelas.list_murid(kelas, include_inactive)]


@router.post("/murid", status_code=201)
def create_murid(body: MuridCreateIn, admin: User = Depends(require_admin), c: AppContext = Depends(ctx)) -> dict:
    return murid_out(c.kelas.add_murid(admin, body.nama, body.kelas, body.nis, body.level))


@router.patch("/murid/{murid_id}")
def patch_murid(murid_id: str, body: MuridPatchIn, admin: User = Depends(require_admin),
                c: AppContext = Depends(ctx)) -> dict:
    return murid_out(c.kelas.update_murid(admin, murid_id, body.nama, body.nis, body.kelas, body.active))


@router.post("/murid/{murid_id}/level")
def set_level(murid_id: str, body: LevelIn, admin: User = Depends(require_admin), c: AppContext = Depends(ctx)) -> dict:
    return murid_out(c.kelas.set_level(admin, murid_id, body.level, body.reason))


# --- ringkasan, guru kelas, jadwal modul --------------------------------------


@router.get("/kelas/overview")
def kelas_overview(period: str | None = Query(default=None), c: AppContext = Depends(ctx)) -> dict:
    p = _period(c, period)
    return {**c.kelas.overview(p), "period_label": period_label(p)}


@router.get("/kelas/{kelas}/absensi")
def kelas_absensi(kelas: str, period: str | None = Query(default=None), c: AppContext = Depends(ctx)) -> dict:
    p = _period(c, period)
    return {**c.kelas.absensi_detail(kelas, p), "period_label": period_label(p)}


@router.put("/kelas/{kelas}/guru")
def put_guru_kelas(kelas: str, body: GuruKelasIn, admin: User = Depends(require_admin),
                   c: AppContext = Depends(ctx)) -> dict:
    return {"kelas": kelas, "guru_user_id": c.kelas.set_guru(admin, kelas, body.user_id)}


@router.get("/kelas/{kelas}/jadwal")
def get_jadwal(kelas: str, c: AppContext = Depends(ctx)) -> list[dict]:
    names = {d.code: d.name for d in c.repo.meta.list_session_defs()}
    return [jadwal_out(j, names) for j in c.kelas.list_jadwal(kelas)]


@router.put("/kelas/{kelas}/jadwal/{code}")
def put_jadwal(kelas: str, code: str, body: JadwalIn, admin: User = Depends(require_admin),
               c: AppContext = Depends(ctx)) -> dict:
    names = {d.code: d.name for d in c.repo.meta.list_session_defs()}
    return jadwal_out(c.kelas.set_jadwal(admin, kelas, code, body.modul, body.active, body.template_id), names)


# --- template modul umum (tahap 6): admin menyusun kolom isian; ubah = versi baru, nonaktif = tidak dihapus -----


@router.get("/template")
def list_template(include_inactive: bool = True, c: AppContext = Depends(ctx)) -> list[dict]:
    return c.kelas.templates.list(include_inactive)


@router.post("/template", status_code=201)
def create_template(body: TemplateIn, admin: User = Depends(require_admin), c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.templates.create(admin, body.nama, [f.model_dump() for f in body.fields])


@router.get("/template/{template_id}")
def get_template(template_id: str, version: int | None = Query(default=None, ge=1),
                 c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.templates.detail(template_id, version)


@router.put("/template/{template_id}")
def put_template(template_id: str, body: TemplateIn, admin: User = Depends(require_admin),
                 c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.templates.update(admin, template_id, body.nama, [f.model_dump() for f in body.fields])


@router.put("/template/{template_id}/active")
def put_template_active(template_id: str, body: TemplateActiveIn, admin: User = Depends(require_admin),
                        c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.templates.set_active(admin, template_id, body.active)


# --- koreksi absensi murid oleh admin (alasan wajib, tercatat di audit) ---------


@router.get("/kelas/{kelas}/pertemuan/{day}/{code}")
def admin_get_pertemuan(kelas: str, day: date, code: str, admin: User = Depends(require_admin),
                        c: AppContext = Depends(ctx)) -> dict:
    return pertemuan_out(c.kelas.get_pertemuan(admin, kelas, day, code))


@router.put("/kelas/{kelas}/pertemuan/{day}/{code}")
def admin_put_pertemuan(kelas: str, day: date, code: str, body: PertemuanAdminIn,
                        admin: User = Depends(require_admin), c: AppContext = Depends(ctx)) -> dict:
    v = c.kelas.save_pertemuan(
        admin, kelas, day, code, mode=body.mode, catatan_tajwid=body.catatan_tajwid,
        catatan_tahsin=body.catatan_tahsin, marks=[Mark(m.murid_id, m.status, m.catatan) for m in body.absensi],
        setoran=[s.to_core() for s in body.setoran], isian=[i.to_core() for i in body.isian],
        kelas_values=body.kelas_values, reason=body.reason)
    return pertemuan_out(v)


@router.get("/kelas/{kelas}/murid/{murid_id}")
def admin_murid_detail(kelas: str, murid_id: str, period: str | None = Query(default=None),
                       admin: User = Depends(require_admin), c: AppContext = Depends(ctx)) -> dict:
    return murid_detail_out(c.kelas.murid_detail(admin, kelas, murid_id, _period(c, period)))


# --- dashboard pemantauan (tahap 4): sama dengan guru, mode baca ---------------


@router.get("/kelas/{kelas}/dashboard")
def admin_kelas_dashboard(kelas: str, period: str | None = Query(default=None), admin: User = Depends(require_admin),
                          c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.dashboard.kelas_dashboard(admin, kelas, _period(c, period))


@router.get("/kelas/{kelas}/murid/{murid_id}/profil")
def admin_murid_profil(kelas: str, murid_id: str, period: str | None = Query(default=None),
                       admin: User = Depends(require_admin), c: AppContext = Depends(ctx)) -> dict:
    return murid_profil_out(c.kelas.dashboard.murid_profil(admin, kelas, murid_id, _period(c, period)))


# --- ujian akhir bulan: lihat, batalkan, buka kembali (alasan wajib, tercatat di audit) ---


@router.get("/kelas/{kelas}/ujian")
def admin_ujian_list(kelas: str, period: str | None = Query(default=None), admin: User = Depends(require_admin),
                     c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.overview(admin, kelas, _period(c, period))


@router.get("/kelas/{kelas}/ujian/{ujian_id}")
def admin_ujian_get(kelas: str, ujian_id: str, admin: User = Depends(require_admin),
                    c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.get(admin, kelas, ujian_id)


@router.post("/kelas/{kelas}/ujian/{ujian_id}/reopen")
def admin_ujian_reopen(kelas: str, ujian_id: str, body: UjianReasonIn, admin: User = Depends(require_admin),
                       c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.reopen(admin, kelas, ujian_id, body.reason)


@router.post("/kelas/{kelas}/ujian/{ujian_id}/cancel")
def admin_ujian_cancel(kelas: str, ujian_id: str, body: UjianReasonIn, admin: User = Depends(require_admin),
                       c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.ujian.cancel(admin, kelas, ujian_id, body.reason)


# --- raport bulanan: pantau, unduh, buka kembali (alasan wajib, tercatat di audit) ---


def _attachment(name: str) -> dict[str, str]:
    return {"Content-Disposition": f'attachment; filename="{name}"'}


@router.get("/raport")
def admin_raport_status(period: str | None = Query(default=None), c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.raport.admin_status(_period(c, period))


@router.get("/kelas/{kelas}/raport")
def admin_raport_list(kelas: str, period: str | None = Query(default=None), admin: User = Depends(require_admin),
                      c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.raport.kelas_raport(admin, kelas, _period(c, period))


@router.post("/kelas/{kelas}/raport/{period}/reopen")
def admin_raport_reopen(kelas: str, period: str, body: RaportReopenIn, admin: User = Depends(require_admin),
                        c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.raport.reopen(admin, kelas, _period(c, period), body.reason, body.murid_ids)


@router.get("/kelas/{kelas}/raport/{period}/zip")
def admin_raport_zip(kelas: str, period: str, admin: User = Depends(require_admin),
                     c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.raport.zip(admin, kelas, _period(c, period))
    return Response(data, media_type="application/zip", headers=_attachment(name))


@router.get("/kelas/{kelas}/raport/{period}/pdf")
def admin_raport_pdf_semua(kelas: str, period: str, admin: User = Depends(require_admin),
                           c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.raport.pdf_semua(admin, kelas, _period(c, period))
    return Response(data, media_type="application/pdf", headers=_attachment(name))


@router.get("/kelas/{kelas}/raport/{period}/{murid_id}/pdf")
def admin_raport_pdf(kelas: str, period: str, murid_id: str, admin: User = Depends(require_admin),
                     c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.raport.pdf(admin, kelas, _period(c, period), murid_id)
    return Response(data, media_type="application/pdf", headers=_attachment(name))


# --- raport semester: atur semester, pantau, unduh, buka kembali (K76+) -----------------------------------


@router.get("/semester")
def admin_semester_list(c: AppContext = Depends(ctx)) -> dict:
    return {"semester": c.kelas.semester.list_semester()}


@router.post("/semester")
def admin_semester_create(body: SemesterIn, admin: User = Depends(require_admin), c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.semester.create(admin, body.nama, body.dari, body.sampai)


@router.put("/semester/{sid}")
def admin_semester_update(sid: str, body: SemesterIn, admin: User = Depends(require_admin),
                          c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.semester.update(admin, sid, body.nama, body.dari, body.sampai, body.active)


@router.get("/kelas/{kelas}/semester/{sid}")
def admin_semester_raport(kelas: str, sid: str, admin: User = Depends(require_admin),
                          c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.semester.kelas_raport(admin, kelas, sid)


@router.post("/kelas/{kelas}/semester/{sid}/reopen")
def admin_semester_reopen(kelas: str, sid: str, body: RaportReopenIn, admin: User = Depends(require_admin),
                          c: AppContext = Depends(ctx)) -> dict:
    return c.kelas.semester.reopen(admin, kelas, sid, body.reason, body.murid_ids)


@router.get("/kelas/{kelas}/semester/{sid}/pdf")
def admin_semester_pdf_semua(kelas: str, sid: str, admin: User = Depends(require_admin),
                             c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.semester.pdf_semua(admin, kelas, sid)
    return Response(data, media_type="application/pdf", headers=_attachment(name))


@router.get("/kelas/{kelas}/semester/{sid}/{murid_id}/pdf")
def admin_semester_pdf(kelas: str, sid: str, murid_id: str, admin: User = Depends(require_admin),
                       c: AppContext = Depends(ctx)) -> Response:
    name, data = c.kelas.semester.pdf(admin, kelas, sid, murid_id)
    return Response(data, media_type="application/pdf", headers=_attachment(name))
