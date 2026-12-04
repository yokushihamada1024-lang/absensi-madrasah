// Kelas Saya: daftar kelas, pertemuan hari ini (absensi murid H/S/I/A — tahap 1; isian Tahfidz mode Setoran —
// tahap 2, lihat setoran.js; modul umum — tahap 6, lihat umum.js), dan halaman Murid.
// Satu DOM untuk semua layar: tabel lebar di desktop (≥1024px), kartu per murid di HP — diatur CSS (.mtable).
import { api, ApiError } from "./shared/api.js";
import { clear, el, periodNow, tanggal, todayWib } from "./shared/format.js";
import { busy, haptic, icon } from "./shared/fx.js";
import { createDashboardPage } from "./dashboard.js";
import { createRaportPage, createRaportSemesterPage } from "./raport.js";
import { createMuridPage, hasSetoranData, setoranCells } from "./setoran.js";
import { hasIsian, kelasCard, umumCells } from "./umum.js";

const STATUS = [["H", "Hadir"], ["S", "Sakit"], ["I", "Izin"], ["A", "Alpa"]];
const MODUL_LABEL = { tahfidz: "Tahfidz", template: "Modul umum" };
const MODE_LABEL = { setoran: "Setoran", tajwid: "Tajwid & Tahsin" };
const hasDash = (k) => k.sessions.some((s) => s.modul === "tahfidz" || s.template); // dashboard & raport
const EDIT_WINDOW_DAYS = 7; // sama dengan server (core/kelas.py); server tetap yang memutuskan

function shiftDate(iso, days) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

function params() {
  return new URLSearchParams(location.hash.split("?")[1] || "");
}

const link = (k, c, d) => `/pertemuan?k=${encodeURIComponent(k)}&c=${encodeURIComponent(c)}${d ? `&d=${d}` : ""}`;
const muridLink = (k, m) => `/murid?k=${encodeURIComponent(k)}${m ? `&m=${encodeURIComponent(m)}` : ""}`;

/** ui = dependensi dari app.js (view, SAME, go, errorBox, loading, emptyState, state). */
export function createKelasPages(ui) {
  const { view, SAME, go, errorBox, loading, emptyState, state, render } = ui;

  /** Bar atas: tautan kembali hanya di layar sempit (di desktop sudah ada sidebar). */
  const top = (label, to) => el("header", { class: "topbar only-narrow" },
    el("button", { class: "btn btn-link", onclick: () => go(to) }, icon("back"), label), el("span"));

  // --- Kelas Saya: daftar kelas + sesi hari ini -----------------------------------------

  function sessionRow(k, s) {
    const state_ = s.filled === 0 ? ["pill-idle", "Belum diisi"]
      : s.filled < s.total ? ["pill-late", `${s.filled}/${s.total} terisi`] : ["pill-ok", `${s.filled}/${s.total} terisi`];
    return el("li", {},
      el("div", {},
        el("div", { class: "when" }, `${s.name} · ${s.start_hhmm}–${s.end_hhmm}`),
        el("div", { class: "sub" }, s.template ? `Modul umum · ${s.template}`
          : `${MODUL_LABEL[s.modul] || s.modul}${s.mode ? ` · ${MODE_LABEL[s.mode] || "Umum"}` : ""}`)),
      el("div", { class: "end" },
        s.total ? el("span", { class: `pill ${state_[0]}` }, state_[1]) : el("span", { class: "pill pill-idle" }, "Tanpa murid"),
        el("button", { class: "btn btn-sm", onclick: () => { haptic(10); go(link(k.name, s.code)); } },
          icon("edit"), s.modul === "tahfidz" || s.template ? "Isi hari ini" : "Isi absensi")));
  }

  async function showKelas() {
    try {
      const data = await api("/api/kelas/mine", { cache: true });
      view(SAME, top("Beranda", "/"),
        el("div", { class: "page-head" }, el("h1", {}, "Kelas Saya"),
          el("p", {}, `Hari ini, ${tanggal(data.today, true)}. Pilih sesi untuk mengisi absensi murid.`)),
        data.kelas.length
          ? el("div", { class: "kelas-grid" }, data.kelas.map((k) => el("section", { class: "card kelas-card" },
            el("div", { class: "card-title" }, k.name,
              el("span", { class: "card-actions" },
                hasDash(k)
                  ? el("button", { class: "btn btn-sm btn-ghost", onclick: () => go(`/dashboard?k=${encodeURIComponent(k.name)}`) },
                    icon("chart"), "Dashboard") : null,
                k.sessions.some((s) => s.modul === "tahfidz")
                  ? el("button", { class: "btn btn-sm btn-ghost", onclick: () => go(`/ujian?k=${encodeURIComponent(k.name)}`) },
                    icon("exam"), "Ujian") : null,
                hasDash(k)
                  ? el("button", { class: "btn btn-sm btn-ghost", onclick: () => go(`/raport?k=${encodeURIComponent(k.name)}`) },
                    icon("file"), "Raport") : null,
                el("button", { class: "btn btn-sm btn-ghost", onclick: () => go(muridLink(k.name)) },
                  icon("users"), `${k.murid_count} murid`))),
            k.sessions.length
              ? el("ul", { class: "list" }, k.sessions.map((s) => sessionRow(k, s)))
              : el("p", { class: "muted small" }, "Admin belum mengatur modul untuk kelas ini."))))
          : emptyState("Anda belum ditunjuk sebagai guru kelas. Hubungi admin."));
    } catch (err) {
      view(SAME, top("Beranda", "/"), errorBox(err), el("button", { class: "btn", onclick: () => render() }, "Coba lagi"));
    }
  }

  async function pageKelas() {
    view(top("Beranda", "/"), loading());
    state.onRevalidated = showKelas;
    await showKelas();
  }

  // --- Pertemuan: absensi murid ---------------------------------------------------------

  function segmented(row, disabled, onPick) {
    const btns = STATUS.map(([k, label]) => el("button", {
      type: "button", class: `seg-btn seg-${k}`, "aria-pressed": String(row.status === k), "aria-label": label,
      title: label, disabled, onclick: () => onPick(k),
    }, k));
    const wrap = el("div", { class: "seg", role: "group", "aria-label": `Kehadiran ${row.nama}` }, btns);
    wrap.refresh = () => btns.forEach((b, i) => b.setAttribute("aria-pressed", String(row.status === STATUS[i][0])));
    return wrap;
  }

  async function pagePertemuan() {
    const p = params();
    const kelas = p.get("k");
    const code = p.get("c");
    if (!kelas || !code) { go("/kelas"); return; }
    const today = todayWib();
    const day = /^\d{4}-\d{2}-\d{2}$/.test(p.get("d") || "") ? p.get("d") : today;
    view(top("Kelas Saya", "/kelas"), loading("Memuat daftar murid…"));
    let data;
    let mine;
    try {
      [data, mine] = await Promise.all([
        api(`/api/kelas/${encodeURIComponent(kelas)}/pertemuan/${day}/${encodeURIComponent(code)}`),
        api("/api/kelas/mine", { cache: true })]);
    } catch (err) {
      view(SAME, top("Kelas Saya", "/kelas"), errorBox(err),
        el("button", { class: "btn", onclick: () => go("/kelas") }, "Kembali ke Kelas Saya"));
      return;
    }

    // Simpan tetap diteruskan walau halaman ditinggalkan (perubahan tidak boleh hilang).
    let chain = Promise.resolve(); // simpan berurutan: tidak ada dua PUT yang saling menimpa
    const rows = data.murid.map((m) => ({ ...m }));
    const dots = new Map(); // murid_id → elemen indikator simpan
    const segs = new Map();
    const banner = el("div", { "aria-live": "polite" });
    const progress = el("span", { class: "pill pill-idle" });
    const allBtn = el("button", { class: "btn btn-ghost btn-sm", type: "button" }, icon("check"), "Tandai semua hadir");
    const readOnly = !data.editable;
    const raportFinal = new Set(data.raport_final || []); // murid dengan raport bulan ini final → barisnya terkunci
    const headerLocked = readOnly || Boolean(data.header_locked); // mode & materi terkunci bila ada raport final
    const tahfidz = data.modul === "tahfidz";
    const setoranMode = tahfidz && data.mode === "setoran";
    const tpl = data.modul === "template" && data.umum ? data.umum.template : null; // modul umum + template terpasang
    const umumMode = Boolean(tpl);
    const muridFields = tpl ? tpl.fields.filter((f) => f.scope === "murid") : [];
    const kelasFields = tpl ? tpl.fields.filter((f) => f.scope === "kelas") : [];
    const ctrls = new Map(); // murid_id → isian setoran (setoran.js)
    const trs = new Map(); // murid_id → <tr>
    const timers = new Map(); // murid_id → timer simpan otomatis

    const showProgress = () => {
      const counted = rows.filter((r) => r.active && r.kelas === kelas);
      const n = counted.filter((r) => r.status).length;
      progress.textContent = `${n}/${counted.length} terisi`;
      progress.className = "pill " + (n === 0 ? "pill-idle" : n < counted.length ? "pill-late" : "pill-ok");
      allBtn.disabled = readOnly || counted.every((r) => r.status || raportFinal.has(r.murid_id));
    };

    const setDot = (id, kind, text) => {
      const d = dots.get(id);
      if (!d) return;
      d.className = `save-state ${kind}`;
      d.textContent = text;
    };

    /** Kirim ke server berurutan; indikator per baris. */
    function send(body, ids) {
      for (const id of ids) setDot(id, "wait", "Menyimpan…");
      chain = chain.then(async () => {
        try {
          const r = await api(`/api/kelas/${encodeURIComponent(kelas)}/pertemuan/${day}/${encodeURIComponent(code)}`,
            { method: "PUT", body });
          clear(banner);
          for (const id of ids) setDot(id, "ok", "Tersimpan");
          return r;
        } catch (err) {
          haptic([20, 40, 20]);
          for (const id of ids) setDot(id, "err", "Gagal");
          clear(banner).append(errorBox(err));
          if (err instanceof ApiError && err.code === "PERTEMUAN_LOCKED") {
            setTimeout(() => { if (location.hash.startsWith("#/pertemuan")) render(); }, 1500);
          }
          return undefined;
        }
      });
      return chain;
    }

    function markRow(row, patch) {
      Object.assign(row, patch);
      segs.get(row.murid_id)?.refresh();
      showProgress();
      if (!row.status) { setDot(row.murid_id, "hint", "Pilih kehadiran dulu"); return Promise.resolve(undefined); }
      return send({ absensi: [{ murid_id: row.murid_id, status: row.status, catatan: row.catatan || "" }] }, [row.murid_id]);
    }

    /** Data setoran/isian terbaru dari server (target, nilai efektif) untuk murid yang baru disimpan. */
    function applySetoran(r, ids) {
      if (!r || !(setoranMode || umumMode)) return;
      for (const m of r.murid) {
        if (!ids.includes(m.murid_id)) continue;
        const row = rows.find((x) => x.murid_id === m.murid_id);
        if (row) { row.setoran = m.setoran; row.isian = m.isian; }
        ctrls.get(m.murid_id)?.update(m.setoran);
      }
    }

    function rerender(row) {
      const old = trs.get(row.murid_id);
      if (old) old.replaceWith(muridRow(row, rows.indexOf(row)));
    }

    async function pickStatus(row, k) {
      if (row.status === k) return;
      const leaving = (setoranMode || umumMode) && row.status === "H" && k !== "H";
      if (leaving && setoranMode && hasSetoranData(row.setoran) && !window.confirm(
        `Isian setoran ${row.nama} di pertemuan ini akan dikosongkan, dan PR murajaahnya pindah ke pertemuan `
        + "setoran berikutnya. Lanjutkan?")) return;
      if (leaving && umumMode && hasIsian(row.isian) && !window.confirm(
        `Isian ${row.nama} di pertemuan ini akan dikosongkan. Lanjutkan?`)) return;
      clearTimeout(timers.get(row.murid_id));
      timers.delete(row.murid_id);
      const flips = (setoranMode || umumMode) && (row.status === "H") !== (k === "H");
      const r = await markRow(row, { status: k });
      if (flips) {
        if (r) applySetoran(r, [row.murid_id]);
        rerender(row);
      }
    }

    function saveSetoran(row) {
      timers.delete(row.murid_id);
      const c = ctrls.get(row.murid_id)?.collect();
      if (!c || row.status !== "H") return;
      if (c.error) { setDot(row.murid_id, "err", "Periksa isian"); return; }
      if (!c.body) return;
      send({ absensi: [{ murid_id: row.murid_id, status: "H", catatan: row.catatan || "" }],
        [umumMode ? "isian" : "setoran"]: [c.body] },
      [row.murid_id]).then((r) => applySetoran(r, [row.murid_id]));
    }

    function scheduleSave(row) {
      const c = ctrls.get(row.murid_id)?.collect();
      clearTimeout(timers.get(row.murid_id));
      if (c && c.error) { setDot(row.murid_id, "err", "Periksa isian"); return; }
      setDot(row.murid_id, "wait", "Belum tersimpan");
      timers.set(row.murid_id, setTimeout(() => saveSetoran(row), 700));
    }

    function muridRow(row, i) {
      const editable = !readOnly && row.active && row.kelas === kelas && !raportFinal.has(row.murid_id);
      const seg = segmented(row, !editable, (k) => { haptic(8); pickStatus(row, k); });
      segs.set(row.murid_id, seg);
      const dot = el("span", { class: "save-state", role: "status" });
      dots.set(row.murid_id, dot);
      const note = el("input", { type: "text", maxlength: "1000", placeholder: setoranMode ? "Catatan kehadiran (opsional)"
        : "Catatan (opsional)", value: row.catatan || "", "aria-label": `Catatan ${row.nama}`, disabled: !editable });
      note.addEventListener("change", () => { markRow(row, { catatan: note.value.trim() }); });
      const sc = setoranMode && row.setoran
        ? setoranCells(row, { editable, onChange: (r) => scheduleSave(r) })
        : umumMode ? umumCells(row, { editable, fields: muridFields, onChange: (r) => scheduleSave(r) }) : null;
      if (sc) ctrls.set(row.murid_id, sc); else ctrls.delete(row.murid_id);
      const tr = el("tr", { class: "mrow" + (row.active && row.kelas === kelas ? "" : " off")
        + (sc && row.status === "H" && setoranMode ? " has-setoran" : ""), role: "row" },
        el("td", { class: "c-no", role: "cell" }, String(i + 1)),
        el("td", { class: "c-name", role: "cell" },
          el("div", { class: "nm" }, tahfidz
            ? el("a", { href: "#" + muridLink(kelas, row.murid_id), class: "nm-link" }, row.nama) : row.nama),
          el("div", { class: "sub" }, [row.nis ? `NIS ${row.nis}` : null, tahfidz ? `Level ${row.level}` : null,
            row.active && row.kelas === kelas ? null : row.active ? `Pindah ke ${row.kelas}` : "Nonaktif",
            raportFinal.has(row.murid_id) ? "Raport final" : null]
            .filter(Boolean).join(" · ")),
          sc ? sc.targetNode : null),
        el("td", { class: "c-att", role: "cell" }, seg),
        ...(sc ? sc.cells : []),
        el("td", { class: "c-note", role: "cell", "data-label": sc && sc.note ? "Catatan" : null },
          sc && sc.note ? sc.note : note),
        el("td", { class: "c-state", role: "cell" }, dot));
      trs.set(row.murid_id, tr);
      return tr;
    }

    function notesCard() {
      const tj = el("textarea", { rows: "2", maxlength: "1000", id: "cat-tajwid", disabled: headerLocked,
        placeholder: "mis. Hukum nun sukun dan tanwin" });
      tj.value = data.catatan_tajwid || "";
      const ts = el("textarea", { rows: "2", maxlength: "1000", id: "cat-tahsin", disabled: headerLocked,
        placeholder: "mis. Makhraj huruf halq" });
      ts.value = data.catatan_tahsin || "";
      const msg = el("div", { "aria-live": "polite" });
      const save = el("button", { class: "btn btn-sm", type: "button", disabled: headerLocked }, icon("check"), "Simpan catatan");
      save.addEventListener("click", async () => {
        busy(save, true);
        clear(msg);
        const r = await send({ catatan_tajwid: tj.value.trim(), catatan_tahsin: ts.value.trim() }, []);
        busy(save, false);
        if (r) msg.append(el("span", { class: "save-state ok" }, "Catatan tersimpan"));
      });
      return el("section", { class: "card" },
        el("div", { class: "card-title" }, "Materi hari ini", el("span", { class: "sub" }, "Sama untuk sekelas")),
        el("label", { for: "cat-tajwid" }, "Materi tajwid"), tj,
        el("label", { for: "cat-tahsin" }, "Materi tahsin"), ts,
        el("div", { class: "row-end" }, msg, save));
    }

    function umumKelasCard() {
      return kelasCard({ fields: kelasFields, values: data.umum.kelas_values || {}, editable: !headerLocked,
        onSave: async (values) => Boolean(await send({ kelas_values: values }, [])) });
    }

    async function setMode(mode) {
      if (mode === data.mode || headerLocked) return;
      const r = await send({ mode }, []);
      if (r) render(); // muat ulang: isian setoran ikut berubah bersama mode
    }

    // --- kepala halaman: kelas / sesi / tanggal ---
    const myKelas = mine.kelas;
    const sessionsOf = (kname) => (myKelas.find((k) => k.name === kname)?.sessions || []);
    const kelasSel = el("select", { id: "pm-kelas", "aria-label": "Kelas" }, myKelas.map((k) =>
      el("option", { value: k.name, selected: k.name === kelas }, k.name)));
    kelasSel.addEventListener("change", () => {
      const first = sessionsOf(kelasSel.value)[0];
      go(first ? link(kelasSel.value, first.code, day) : "/kelas");
    });
    const sesiSel = el("select", { id: "pm-sesi", "aria-label": "Sesi" }, sessionsOf(kelas).map((s) =>
      el("option", { value: s.code, selected: s.code === code }, `${s.name} · ${s.start_hhmm}`)));
    sesiSel.addEventListener("change", () => go(link(kelas, sesiSel.value, day)));
    const dateIn = el("input", { type: "date", id: "pm-tgl", value: day, max: today,
      min: shiftDate(today, -EDIT_WINDOW_DAYS), "aria-label": "Tanggal" });
    dateIn.addEventListener("change", () => { if (dateIn.value) go(link(kelas, code, dateIn.value)); });

    allBtn.addEventListener("click", () => {
      const pending = rows.filter((r) => r.active && r.kelas === kelas && !r.status && !raportFinal.has(r.murid_id));
      if (!pending.length) return;
      haptic(12);
      for (const r of pending) { r.status = "H"; segs.get(r.murid_id)?.refresh(); }
      showProgress();
      const ids = pending.map((r) => r.murid_id);
      send({ absensi: pending.map((r) => ({ murid_id: r.murid_id, status: "H", catatan: r.catatan || "" })) }, ids)
        .then((res) => {
          if (!(setoranMode || umumMode) || !res) return;
          applySetoran(res, ids);
          pending.forEach(rerender);
        });
    });

    function draw() {
      segs.clear();
      dots.clear();
      const modeChips = tahfidz
        ? el("div", { class: "mode-switch", role: "group", "aria-label": "Mode pertemuan" },
          Object.entries(MODE_LABEL).map(([k, label]) => el("button", {
            type: "button", class: "chip", "aria-pressed": String(data.mode === k), disabled: headerLocked,
            onclick: () => setMode(k) }, label)))
        : umumMode ? el("span", { class: "pill pill-info" }, `Modul umum · ${tpl.nama} (v${tpl.version})`)
          : el("span", { class: "pill pill-info" }, `${MODUL_LABEL[data.modul] || data.modul} · absensi saja`);
      ctrls.clear();
      trs.clear();
      const th = (cls, text) => el("th", { class: cls, role: "columnheader" }, text);
      const table = el("table", { class: "mtable" + (setoranMode ? " setoran" : "") + (umumMode ? " setoran umum" : ""),
        role: "table" },
        el("thead", { role: "rowgroup" }, el("tr", { role: "row" },
          th("c-no", "#"), th("c-name", "Murid"), th("c-att", "Kehadiran"),
          ...(setoranMode ? [th("c-setoran", "Setoran"), th("c-jumlah", "Jumlah"), th("c-nilai", "Nilai"),
            th("c-pr", "PR murajaah (jumlah disetor)"), th("c-nmur", "Nilai murajaah"),
            th("c-prnext", "PR berikutnya")] : []),
          ...muridFields.map((f) => th(`c-uf t-${f.tipe}`, f.wajib ? `${f.label} *` : f.label)),
          th("c-note", "Catatan"), th("c-state", ""))),
        el("tbody", { role: "rowgroup" }, rows.map(muridRow)));
      view(SAME, top("Kelas Saya", "/kelas"),
        el("div", { class: "page-head" },
          el("h1", {}, `${tahfidz ? "Tahfidz" : umumMode ? tpl.nama : "Absensi"} ${kelas}`),
          el("p", {}, `${data.session_name} · ${tanggal(day, true)}`)),
        el("section", { class: "card pm-controls" },
          el("div", { class: "pm-selects" },
            myKelas.length > 1 ? el("div", {}, el("label", { for: "pm-kelas" }, "Kelas"), kelasSel) : null,
            el("div", {}, el("label", { for: "pm-sesi" }, "Sesi"), sesiSel),
            el("div", {}, el("label", { for: "pm-tgl" }, "Tanggal"), dateIn)),
          el("div", { class: "pm-mode" }, modeChips)),
        readOnly ? el("div", { class: "alert alert-warn", role: "status" },
          `Tanggal ini sudah lewat batas ubah (${EDIT_WINDOW_DAYS} hari). Hubungi admin bila perlu koreksi.`) : null,
        !readOnly && raportFinal.size ? el("div", { class: "alert alert-warn", role: "status" },
          `Raport bulan ini sudah final untuk ${raportFinal.size} murid — data mereka terkunci`
          + (data.header_locked ? ", begitu juga mode dan materi pertemuan" : "")
          + ". Buka kembali raport di menu Raport bila perlu mengubah.") : null,
        tahfidz && data.mode === "tajwid" ? notesCard() : null,
        data.modul === "template" && data.umum && !tpl ? el("div", { class: "alert alert-warn", role: "status" },
          `${data.umum.alasan} Absensi murid tetap bisa diisi.`) : null,
        umumMode && kelasFields.length ? umumKelasCard() : null,
        el("div", { class: "pm-bar" }, progress,
          el("span", { class: "legend small muted" }, "H Hadir · S Sakit · I Izin · A Alpa"), allBtn),
        banner,
        umumMode && muridFields.length && rows.length ? el("p", { class: "muted small setoran-help" },
          "Isi kehadiran dulu, lalu kolom di samping namanya. Tersimpan otomatis per murid begitu semua kolom wajib (*) terisi.")
          : null,
        setoranMode && rows.length ? el("p", { class: "muted small setoran-help" },
          "Isi kehadiran dulu, lalu setoran. Tersimpan otomatis per murid. Kurang dari minimal baris → Maqbul otomatis; "
          + "dikonversi bila setoran ziyadah berikutnya mencapai target dengan Jayyid/Mumtaz.") : null,
        rows.length ? el("div", { class: "mwrap" }, table)
          : emptyState("Belum ada murid di kelas ini. Admin dapat menambahkannya."));
      showProgress();
    }
    draw();
  }

  const pageMurid = createMuridPage({ view, SAME, go, errorBox, loading, emptyState, api, top, params, periodNow, icon });

  const pageDashboard = createDashboardPage({ view, SAME, go, errorBox, loading, emptyState, top, params });
  const pageRaport = createRaportPage({ view, SAME, go, errorBox, loading, emptyState, top, params });
  const pageRaportSemester = createRaportSemesterPage({ view, SAME, go, errorBox, loading, emptyState, top, params });

  return { pageKelas, pagePertemuan, pageMurid, pageDashboard, pageRaport, pageRaportSemester };
}
