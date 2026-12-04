// Raport bulanan (tahap 5, blueprint §6): daftar draft/final per bulan, catatan guru, PDF, finalisasi, buka kembali.
// Draft dihitung server dari data bulan itu; final = snapshot beku. Semua aturan (syarat naik, kunci data) di server
// (core/raport.py) — halaman ini hanya menampilkan dan meminta konfirmasi yang jelas.
import { api, download } from "./shared/api.js";
import { clear, el, periode, periodNow, shiftPeriod, todayWib } from "./shared/format.js";
import { busy, haptic, icon } from "./shared/fx.js";
import { angka, chip, syaratList } from "./shared/dashboard.js";

const NAIK_TEXT = {
  ya: ["pill-ok", "Memenuhi syarat naik"],
  belum_ujian: ["pill-late", "Belum ujian"],
  tidak: ["pill-idle", "Belum memenuhi"],
};
const GAGAL = { ujian: "ujian", ziyadah: "ziyadah", murajaah: "murajaah", kehadiran: "kehadiran" };

/** Bulan bawaan: awal bulan (tanggal ≤ 7) biasanya waktunya menutup raport bulan lalu. */
function defaultPeriod() {
  return Number(todayWib().slice(8)) <= 7 ? shiftPeriod(periodNow(), -1) : periodNow();
}

/** Dialog konfirmasi (elemen <dialog> native). build() → node isi; collect() melempar Error bila isian salah. */
function ask({ title, build, okText, danger = false, collect = () => true }) {
  return new Promise((resolve) => {
    const body = el("div", { class: "rp-dlg-body" });
    const msg = el("p", { class: "rp-dlg-err", role: "alert" });
    const ok = el("button", { class: "btn" + (danger ? " btn-danger" : ""), type: "submit" }, okText);
    const cancel = el("button", { class: "btn btn-ghost", type: "button" }, "Batal");
    const form = el("form", { method: "dialog" }, el("h2", {}, title), body, msg, el("div", { class: "rp-dlg-btns" }, cancel, ok));
    const dlg = el("dialog", { class: "rp-dialog" }, form);
    body.append(...[build()].flat().filter(Boolean)); // build() mengembalikan node (null dilewati)
    document.body.append(dlg);
    let value = null;
    cancel.addEventListener("click", () => dlg.close());
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      try { value = collect(); } catch (err) { msg.textContent = err.message; return; }
      dlg.close();
    });
    dlg.addEventListener("close", () => { dlg.remove(); resolve(value); });
    dlg.showModal();
  });
}

/** ui = dependensi dari kelas.js (view, SAME, go, errorBox, loading, emptyState, top, params). */
export function createRaportPage(ui) {
  const { view, SAME, go, errorBox, loading, emptyState, top, params } = ui;
  const link = (k, p) => `/raport?k=${encodeURIComponent(k)}&p=${p}`;

  return async function pageRaport() {
    const q = params();
    const period = /^\d{4}-\d{2}$/.test(q.get("p") || "") && q.get("p") <= periodNow() ? q.get("p") : defaultPeriod();
    view(top("Kelas Saya", "/kelas"), loading("Memuat raport…"));
    let mine;
    try {
      mine = (await api("/api/kelas/mine", { cache: true })).kelas.filter((k) => k.sessions.some((s) => s.modul === "tahfidz" || s.modul === "template"));
    } catch (err) {
      view(SAME, top("Kelas Saya", "/kelas"), errorBox(err));
      return;
    }
    if (!mine.length) {
      view(SAME, top("Kelas Saya", "/kelas"), el("div", { class: "page-head" }, el("h1", {}, "Raport")),
        emptyState("Raport tersedia untuk kelas Tahfidz atau modul umum (dengan template) yang Anda pegang sebagai guru kelas."));
      return;
    }
    const kelas = mine.some((k) => k.name === q.get("k")) ? q.get("k") : mine[0].name;
    const base = `/api/kelas/${encodeURIComponent(kelas)}/raport`;

    const kelasSel = el("select", { id: "rp-kelas", "aria-label": "Kelas" },
      mine.map((k) => el("option", { value: k.name, selected: k.name === kelas }, k.name)));
    kelasSel.addEventListener("change", () => go(link(kelasSel.value, period)));
    const month = el("input", { type: "month", id: "rp-bulan", value: period, max: periodNow(), "aria-label": "Bulan" });
    month.addEventListener("change", () => { if (month.value) go(link(kelas, month.value)); });
    const nav = el("div", { class: "period-nav only-narrow" },
      el("button", { class: "btn btn-sm btn-ghost", type: "button", "aria-label": "Bulan sebelumnya",
        onclick: () => go(link(kelas, shiftPeriod(period, -1))) }, icon("back"), "Sebelumnya"),
      el("strong", {}, periode(period)),
      el("button", { class: "btn btn-sm btn-ghost", type: "button", disabled: period >= periodNow(),
        onclick: () => go(link(kelas, shiftPeriod(period, 1))) }, "Berikutnya"));
    const head = el("div", { class: "page-head" }, el("h1", {}, `Raport ${kelas}`),
      el("p", {}, `${periode(period)} · draft dihitung langsung dari data bulan ini; raport final dibekukan.`));
    const banner = el("div", { "aria-live": "polite" });

    view(SAME, top("Kelas Saya", "/kelas"), head, nav, loading("Memuat raport…"));
    let d;
    try {
      d = await api(`${base}?period=${period}`);
    } catch (err) {
      view(SAME, top("Kelas Saya", "/kelas"), head, nav, errorBox(err),
        el("button", { class: "btn", onclick: () => go(link(kelas, period)) }, "Coba lagi"));
      return;
    }
    const reload = () => go(link(kelas, period) + `&t=${Date.now() % 100000}`);

    const fail = (err) => {
      haptic([20, 40, 20]);
      clear(banner).append(errorBox(err));
      banner.scrollIntoView({ block: "nearest", behavior: "smooth" });
    };

    // --- aksi ------------------------------------------------------------------------------------------

    async function pdf(m, btn, preview) {
      const path = `${base}/${period}/${encodeURIComponent(m.murid_id)}/pdf`;
      busy(btn, true);
      // Jendela dibuka sebelum await agar tidak diblokir browser; isinya diisi setelah PDF selesai dibuat.
      const win = preview ? window.open("", "_blank") : null;
      try {
        if (win) {
          const blob = await api(path, { blob: true });
          win.location.href = URL.createObjectURL(blob);
        } else {
          await download(path, `raport-${period}-${m.nama.replace(/[^\w-]+/g, "-")}.pdf`);
        }
      } catch (err) {
        if (win) win.close();
        fail(err);
      } finally {
        busy(btn, false);
      }
    }

    async function zip(btn) {
      busy(btn, true);
      try { await download(`${base}/${period}/zip`, `raport-${period}-${kelas}.zip`); } catch (err) { fail(err); }
      busy(btn, false);
    }

    async function pdfSemua(btn) {
      busy(btn, true);
      try { await download(`${base}/${period}/pdf`, `raport-${period}-${kelas}-semua.pdf`); } catch (err) { fail(err); }
      busy(btn, false);
    }

    async function finalize(list) {
      const naik = list.filter((m) => m.naik);
      const umumKelas = list.every((m) => m.data.jenis === "umum");
      const belumUjian = list.filter((m) => m.data.kenaikan?.status === "belum_ujian");
      const ok = await ask({
        title: list.length === 1 ? `Finalisasi raport ${list[0].nama}?` : `Finalisasi ${list.length} raport?`,
        okText: list.length === 1 ? "Ya, finalisasi" : `Ya, finalisasi ${list.length} raport`,
        danger: true,
        build: () => [
          d.bulan_berjalan ? el("div", { class: "alert alert-warn" },
            `${periode(period)} belum selesai. Pertemuan sesudah hari ini tidak akan bisa diisi untuk murid yang difinalisasi.`) : null,
          el("p", {}, "Sesudah final:"),
          el("ul", { class: "rp-dlg-list" },
            el("li", {}, el("b", {}, "Nilai raport dibekukan"), " — perubahan data sesudahnya tidak mengubah raport."),
            el("li", {}, el("b", {}, `Data ${periode(period)} terkunci`),
              ` untuk ${list.length === 1 ? "murid ini" : "murid-murid ini"}: kehadiran, ${umumKelas ? "isian modul umum" : "setoran, PR, ujian, juga materi pertemuan"}`
              + " — bagi guru maupun admin, sampai raport dibuka kembali."),
            umumKelas ? el("li", {}, el("b", {}, "Level Tahfidz tidak berubah"), " — raport modul umum tidak memengaruhi level.")
              : el("li", {}, el("b", {}, naik.length ? `Level naik untuk ${naik.length} murid` : "Tidak ada murid yang naik level"),
                naik.length ? `: ${naik.map((m) => `${m.nama} (${m.level_awal} → ${m.level_akhir})`).join(", ")}.`
                  : " bulan ini.", naik.length ? " Level baru berlaku untuk pertemuan berikutnya." : null)),
          belumUjian.length ? el("p", { class: "muted small" },
            `Belum ujian: ${belumUjian.map((m) => m.nama).join(", ")} — level tidak naik walau nilai lain memenuhi.`) : null,
          el("p", { class: "muted small" }, "Raport final masih bisa dibuka kembali oleh Anda atau admin (alasan wajib, tercatat)."),
        ],
      });
      if (!ok) return;
      try {
        const r = await api(`${base}/${period}/finalize`, { method: "POST",
          body: list.length === 1 || list.length < d.counts.draft ? { murid_ids: list.map((m) => m.murid_id) } : {} });
        haptic(15);
        clear(banner).append(el("div", { class: "alert alert-ok", role: "status" },
          `${r.final.length} raport final.${r.naik.length ? ` ${r.naik.length} murid naik level.` : ""}`));
        setTimeout(reload, 900);
      } catch (err) { fail(err); }
    }

    async function reopen(list) {
      const ta = el("textarea", { id: "rp-reason", rows: "3", maxlength: "500", required: true });
      const reason = await ask({
        title: list.length === 1 ? `Buka kembali raport ${list[0].nama}?` : `Buka kembali ${list.length} raport?`,
        okText: "Buka kembali", danger: true,
        build: () => [
          el("p", {}, `Raport kembali menjadi draft dan data ${periode(period)} bisa diubah lagi. `
            + "Kenaikan level dari raport ini dibatalkan (kecuali level sudah diubah manual oleh admin)."),
          el("label", { for: "rp-reason" }, "Alasan (wajib, tercatat di log)"), ta],
        collect: () => {
          const v = ta.value.trim();
          if (!v) throw new Error("Alasan wajib diisi.");
          return v;
        },
      });
      if (!reason) return;
      try {
        const r = await api(`${base}/${period}/reopen`, { method: "POST",
          body: { reason, murid_ids: list.map((m) => m.murid_id) } });
        clear(banner).append(el("div", { class: "alert alert-ok", role: "status" },
          `${r.draft.length} raport dibuka kembali.`
          + (r.level_tidak_dikembalikan.length ? " Sebagian level tidak dikembalikan karena sudah diubah manual." : "")));
        setTimeout(reload, 900);
      } catch (err) { fail(err); }
    }

    // --- tampilan per murid ----------------------------------------------------------------------------

    function nilaiBox(label, n, sub) {
      return el("div", { class: "rp-nilai" }, el("div", { class: "k" }, label),
        el("div", { class: "v" }, n && n.nilai !== null && n.nilai !== undefined ? [angka(n.nilai), " ", chip(n.predikat)]
          : el("span", { class: "muted" }, "–")),
        sub ? el("div", { class: "s" }, sub) : null);
    }

    function ringkasanList(list, judul) {
      return list.length ? el("div", {}, el("p", { class: "small" }, el("b", {}, judul)),
        el("ul", { class: "rp-ring" }, list.map((r) => el("li", {},
          el("span", { class: "when" }, `${r.date.slice(8)}/${r.date.slice(5, 7)} · ${r.session_name}: `),
          r.items.map((i) => `${i.label} ${i.tampil}`).join("; "))))) : null;
    }

    /** Isi kartu raport modul umum: kehadiran, rata-rata per kolom predikat, ringkasan isian. */
    function umumBody(x) {
      const h = x.kehadiran;
      return [
        el("div", { class: "rp-nilais" },
          x.nilai.map((k) => nilaiBox(k.label, k, k.n ? `${k.n}× diisi` : "Belum ada nilai")),
          x.kelas_nilai.map((k) => nilaiBox(`${k.label} (kelas)`, k, `${k.n}× diisi`)),
          el("div", { class: "rp-nilai" }, el("div", { class: "k" }, "Kehadiran"),
            el("div", { class: "v" }, `H${h.H} S${h.S} I${h.I} A${h.A}`),
            el("div", { class: "s" }, `${h.pertemuan} pertemuan`))),
        x.ringkasan.length || x.kelas_ringkasan.length ? el("details", { class: "rp-more" },
          el("summary", {}, `Ringkasan isian (${x.ringkasan.length + x.kelas_ringkasan.length})`),
          ringkasanList(x.kelas_ringkasan, "Isian kelas"), ringkasanList(x.ringkasan, "Isian murid"))
          : el("p", { class: "muted small" }, x.pertemuan ? "Belum ada isian modul untuk murid ini." : "Belum ada pertemuan modul umum bulan ini."),
      ];
    }

    function card(m) {
      const x = m.data;
      const final = m.status === "final";
      const umum = x.jenis === "umum";
      const kn = x.kenaikan;
      const [cls, txt] = umum ? ["", ""] : NAIK_TEXT[kn.status];
      const ta = el("textarea", { rows: "2", maxlength: "2000", id: `rp-cat-${m.murid_id}`, disabled: final || !m.aktif,
        placeholder: "Catatan untuk orang tua / murid (opsional)" });
      ta.value = m.catatan_guru || "";
      const saved = el("span", { class: "save-state", role: "status" });
      const saveBtn = el("button", { class: "btn btn-sm btn-ghost", type: "button", disabled: final || !m.aktif },
        icon("check"), "Simpan");
      saveBtn.addEventListener("click", async () => {
        busy(saveBtn, true);
        try {
          const r = await api(`${base}/${period}`, { method: "PUT", body: { murid_id: m.murid_id, catatan: ta.value } });
          ta.value = r.catatan_guru;
          m.catatan_guru = r.catatan_guru;
          saved.className = "save-state ok";
          saved.textContent = "Tersimpan";
        } catch (err) {
          saved.className = "save-state err";
          saved.textContent = "Gagal";
          fail(err);
        }
        busy(saveBtn, false);
      });
      ta.addEventListener("input", () => { saved.className = "save-state wait"; saved.textContent = "Belum disimpan"; });

      const prev = el("button", { class: "btn btn-sm btn-ghost", type: "button" }, icon("file"), "Pratinjau");
      prev.addEventListener("click", () => pdf(m, prev, true));
      const dl = el("button", { class: "btn btn-sm btn-ghost", type: "button" }, icon("download"), "PDF");
      dl.addEventListener("click", () => pdf(m, dl, false));
      const main = final
        ? el("button", { class: "btn btn-sm btn-ghost rp-danger", type: "button", disabled: Boolean(m.later_final) },
          icon("unlock"), "Buka kembali")
        : el("button", { class: "btn btn-sm", type: "button", disabled: Boolean(m.later_final) }, icon("check"), "Finalisasi");
      main.addEventListener("click", () => (final ? reopen([m]) : finalize([m])));

      const lvl = x.level;
      return el("section", { class: "card rp-card" + (final ? " is-final" : "") },
        el("div", { class: "rp-head" },
          el("div", {},
            el("h3", {}, m.nama),
            el("div", { class: "sub" }, [m.nis ? `NIS ${m.nis}` : null,
              !umum && x.peringkat.overall ? `Peringkat ${x.peringkat.overall} dari ${x.peringkat.jumlah}` : null,
              m.aktif ? null : "Sudah pindah/nonaktif"].filter(Boolean).join(" · "))),
          el("span", { class: `pill ${final ? "pill-ok" : "pill-idle"}` }, final ? "Final" : "Draft")),
        umum ? umumBody(x) : [
        el("div", { class: "rp-level" },
          el("span", { class: "rp-lv" }, `Level ${m.level_awal}`),
          el("span", { "aria-hidden": "true" }, "→"),
          el("span", { class: "rp-lv" + (m.naik ? " up" : "") }, `Level ${m.level_akhir}`),
          el("span", { class: `pill ${cls}` }, final && m.naik ? "Naik level"
            : lvl.maks ? "Memenuhi syarat · level maksimal" : txt),
          kn.status === "tidak" ? el("span", { class: "muted small" }, `belum: ${kn.gagal.map((g) => GAGAL[g]).join(", ")}`) : null),
        el("div", { class: "rp-nilais" },
          nilaiBox("Ujian", x.ujian ? { nilai: x.ujian.nilai, predikat: x.ujian.predikat } : null,
            x.ujian ? `${x.ujian.jumlah_soal} soal` : "Belum ujian"),
          nilaiBox("Ziyadah", x.ziyadah, `${x.ziyadah.n}× · ${x.ziyadah.jumlah || "0 baris"}`),
          nilaiBox("Murajaah", x.murajaah, x.murajaah.jumlah || "0 baris"),
          el("div", { class: "rp-nilai" }, el("div", { class: "k" }, "Kehadiran"),
            el("div", { class: "v" }, `H${x.kehadiran.H} S${x.kehadiran.S} I${x.kehadiran.I} A${x.kehadiran.A}`),
            el("div", { class: "s" }, `${x.kehadiran.pertemuan} pertemuan`))),
        el("details", { class: "rp-more" }, el("summary", {}, "Syarat naik level & hafalan"),
          syaratList(kn),
          el("p", { class: "small" }, el("b", {}, "Rentang ziyadah: "), x.ziyadah.rentang || "–"),
          x.ziyadah.menunggu.length ? el("p", { class: "small muted" },
            `${x.ziyadah.menunggu.length} setoran masih menunggu konversi — dihitung Maqbul bila difinalisasi sekarang.`) : null),
        x.umum ? el("details", { class: "rp-more" }, el("summary", {}, "Modul umum bulan ini"), umumBody(x.umum)) : null],
        m.later_final ? el("p", { class: "alert alert-warn small" },
          `Raport ${periode(m.later_final)} murid ini sudah final. Buka kembali raport bulan itu dulu.`) : null,
        el("label", { for: `rp-cat-${m.murid_id}` }, "Catatan guru"), ta,
        el("div", { class: "rp-actions" }, saved, el("span", { class: "grow" }), saveBtn, prev, dl, m.aktif || final ? main : null),
        final ? el("p", { class: "muted small rp-final-by" },
          `Difinalisasi ${m.finalized_by ? `oleh ${m.finalized_by} ` : ""}· data bulan ini terkunci untuk murid ini.`) : null);
    }

    const drafts = d.murid.filter((m) => m.status === "draft" && m.aktif && !m.later_final);
    const finals = d.murid.filter((m) => m.status === "final" && !m.later_final);
    const zipBtn = el("button", { class: "btn btn-sm btn-ghost", type: "button", disabled: !d.murid.length },
      icon("download"), "ZIP sekelas");
    zipBtn.addEventListener("click", () => zip(zipBtn));
    const pdfBtn = el("button", { class: "btn btn-sm btn-ghost", type: "button", disabled: !d.murid.length },
      icon("download"), "PDF semua");
    pdfBtn.addEventListener("click", () => pdfSemua(pdfBtn));
    const semBtn = el("a", { class: "btn btn-sm btn-ghost", href: `#/raport-semester?k=${encodeURIComponent(kelas)}` },
      icon("file"), "Raport semester");
    const allBtn = el("button", { class: "btn btn-sm", type: "button", disabled: !drafts.length },
      icon("check"), drafts.length ? `Finalisasi semua draft (${drafts.length})` : "Semua sudah final");
    allBtn.addEventListener("click", () => finalize(drafts));
    const reopenAll = finals.length > 1 ? el("button", { class: "btn btn-sm btn-ghost rp-danger", type: "button" },
      icon("unlock"), `Buka kembali semua (${finals.length})`) : null;
    reopenAll?.addEventListener("click", () => reopen(finals));

    const bar = el("section", { class: "card pm-controls" },
      el("div", { class: "pm-selects" },
        mine.length > 1 ? el("div", {}, el("label", { for: "rp-kelas" }, "Kelas"), kelasSel) : null,
        el("div", { class: "only-wide" }, el("label", { for: "rp-bulan" }, "Bulan"), month)),
      el("div", { class: "rp-summary" },
        el("span", { class: "pill pill-ok" }, `Final ${d.counts.final}/${d.counts.total}`),
        el("span", { class: "pill pill-idle" }, `Draft ${d.counts.draft}`),
        el("span", { class: "pill pill-info" }, `Akan naik ${d.counts.akan_naik}`),
        el("span", { class: "grow" }), semBtn, pdfBtn, zipBtn, reopenAll, allBtn));

    view(SAME, top("Kelas Saya", "/kelas"), head, bar, nav,
      d.bulan_berjalan && d.counts.draft ? el("div", { class: "alert alert-warn", role: "status" },
        `${periode(period)} masih berjalan. Finalisasi sebaiknya sesudah pertemuan dan ujian terakhir bulan ini.`) : null,
      banner,
      d.murid.length ? el("div", { class: "rp-grid" }, d.murid.map(card))
        : emptyState("Belum ada murid di kelas ini."));
  };
}


// --- Raport semester (K76+) ---------------------------------------------------------------------------------
// Rangkuman raport bulanan final dalam satu semester (rentang diatur admin). Finalisasi hanya bila semua bulan
// semester sudah final; buka kembali wajib alasan. Aturan di server (core/raport_semester.py).

export function createRaportSemesterPage(ui) {
  const { view, SAME, go, errorBox, loading, emptyState, top, params } = ui;
  const link = (k, s) => `/raport-semester?k=${encodeURIComponent(k)}${s ? `&s=${encodeURIComponent(s)}` : ""}`;

  return async function pageRaportSemester() {
    const q = params();
    view(top("Raport bulanan", "/raport"), loading("Memuat raport semester…"));
    let mine;
    try {
      mine = (await api("/api/kelas/mine", { cache: true })).kelas.filter((k) => k.sessions.some((s) => s.modul === "tahfidz" || s.modul === "template"));
    } catch (err) {
      view(SAME, top("Raport bulanan", "/raport"), errorBox(err));
      return;
    }
    const head = (sub) => el("div", { class: "page-head" }, el("h1", {}, "Raport semester"), sub ? el("p", {}, sub) : null);
    if (!mine.length) {
      view(SAME, top("Raport bulanan", "/raport"), head(), emptyState("Raport tersedia untuk kelas Tahfidz atau modul umum yang Anda pegang."));
      return;
    }
    const kelas = mine.some((k) => k.name === q.get("k")) ? q.get("k") : mine[0].name;
    const kbase = `/api/kelas/${encodeURIComponent(kelas)}/semester`;
    let sems;
    try {
      sems = (await api(kbase)).semester;
    } catch (err) {
      view(SAME, top("Raport bulanan", "/raport"), head(), errorBox(err));
      return;
    }
    if (!sems.length) {
      view(SAME, top("Raport bulanan", "/raport"), head(),
        emptyState("Admin belum mengatur semester. Minta admin menambahkan semester di Pengaturan."));
      return;
    }
    const sem = sems.find((s) => s.semester_id === q.get("s")) || sems.find((s) => s.berjalan) || sems[sems.length - 1];
    const base = `${kbase}/${encodeURIComponent(sem.semester_id)}`;

    const kelasSel = el("select", { id: "rs-kelas", "aria-label": "Kelas" },
      mine.map((k) => el("option", { value: k.name, selected: k.name === kelas }, k.name)));
    kelasSel.addEventListener("change", () => go(link(kelasSel.value, sem.semester_id)));
    const semSel = el("select", { id: "rs-sem", "aria-label": "Semester" },
      sems.map((s) => el("option", { value: s.semester_id, selected: s.semester_id === sem.semester_id }, s.nama)));
    semSel.addEventListener("change", () => go(link(kelas, semSel.value)));
    const h = head(`${sem.label} · ${sem.bulan_label} · dirangkum dari raport bulanan yang sudah final.`);
    const banner = el("div", { "aria-live": "polite" });

    view(SAME, top("Raport bulanan", "/raport"), h, loading("Memuat raport semester…"));
    let d;
    try {
      d = await api(base);
    } catch (err) {
      view(SAME, top("Raport bulanan", "/raport"), h, errorBox(err));
      return;
    }
    const reload = () => go(link(kelas, sem.semester_id) + `&t=${Date.now() % 100000}`);
    const fail = (err) => {
      haptic([20, 40, 20]);
      clear(banner).append(errorBox(err));
      banner.scrollIntoView({ block: "nearest", behavior: "smooth" });
    };
    const safe = (s) => s.replace(/[^\w-]+/g, "-");

    async function pdf(m, btn, preview) {
      const path = `${base}/${encodeURIComponent(m.murid_id)}/pdf`;
      busy(btn, true);
      const win = preview ? window.open("", "_blank") : null;
      try {
        if (win) win.location.href = URL.createObjectURL(await api(path, { blob: true }));
        else await download(path, `raport-semester-${safe(sem.nama)}-${safe(m.nama)}.pdf`);
      } catch (err) {
        if (win) win.close();
        fail(err);
      } finally {
        busy(btn, false);
      }
    }

    async function finalize(list) {
      const ok = await ask({
        title: list.length === 1 ? `Finalisasi raport semester ${list[0].nama}?` : `Finalisasi ${list.length} raport semester?`,
        okText: "Ya, finalisasi", danger: true,
        build: () => [
          el("p", {}, "Sesudah final, isi raport semester dibekukan dan raport bulanan "
            + `${sem.bulan_label} untuk ${list.length === 1 ? "murid ini" : "murid-murid ini"} tidak bisa dibuka kembali `
            + "sampai raport semester dibuka kembali."),
          el("p", { class: "muted small" }, "Raport semester tidak mengubah level. Bisa dibuka kembali oleh Anda atau admin (alasan wajib)."),
        ],
      });
      if (!ok) return;
      try {
        const r = await api(`${base}/finalize`, { method: "POST",
          body: list.length === 1 || list.length < d.counts.draft ? { murid_ids: list.map((m) => m.murid_id) } : {} });
        haptic(15);
        clear(banner).append(el("div", { class: "alert alert-ok", role: "status" }, `${r.final.length} raport semester final.`));
        setTimeout(reload, 900);
      } catch (err) { fail(err); }
    }

    async function reopen(list) {
      const ta = el("textarea", { id: "rs-reason", rows: "3", maxlength: "500", required: true });
      const reason = await ask({
        title: list.length === 1 ? `Buka kembali raport semester ${list[0].nama}?` : `Buka kembali ${list.length} raport semester?`,
        okText: "Buka kembali", danger: true,
        build: () => [el("p", {}, "Raport semester kembali menjadi draft; raport bulanannya bisa dibuka kembali lagi."),
          el("label", { for: "rs-reason" }, "Alasan (wajib, tercatat di log)"), ta],
        collect: () => {
          const v = ta.value.trim();
          if (!v) throw new Error("Alasan wajib diisi.");
          return v;
        },
      });
      if (!reason) return;
      try {
        const r = await api(`${base}/reopen`, { method: "POST", body: { reason, murid_ids: list.map((m) => m.murid_id) } });
        clear(banner).append(el("div", { class: "alert alert-ok", role: "status" }, `${r.draft.length} raport semester dibuka kembali.`));
        setTimeout(reload, 900);
      } catch (err) { fail(err); }
    }

    const nilaiBox = (label, n, sub) => el("div", { class: "rp-nilai" }, el("div", { class: "k" }, label),
      el("div", { class: "v" }, n && n.nilai !== null && n.nilai !== undefined ? [angka(n.nilai), " ", chip(n.predikat)]
        : el("span", { class: "muted" }, "–")),
      sub ? el("div", { class: "s" }, sub) : null);
    const hadirBox = (hd) => el("div", { class: "rp-nilai" }, el("div", { class: "k" }, "Kehadiran"),
      el("div", { class: "v" }, `H${hd.H} S${hd.S} I${hd.I} A${hd.A}`),
      el("div", { class: "s" }, hd.pct !== null ? `${angka(hd.pct)}% hadir` : `${hd.pertemuan} pertemuan`));

    function card(m) {
      const x = m.data;
      const final = m.status === "final";
      const tahfidz = x.jenis === "tahfidz";
      const nFinal = x.bulan.filter((b) => b.status === "final").length;
      const ta = el("textarea", { rows: "2", maxlength: "2000", id: `rs-cat-${m.murid_id}`, disabled: final || !m.aktif,
        placeholder: "Catatan semester untuk orang tua / murid (opsional)" });
      ta.value = m.catatan_guru || "";
      const saved = el("span", { class: "save-state", role: "status" });
      const saveBtn = el("button", { class: "btn btn-sm btn-ghost", type: "button", disabled: final || !m.aktif }, icon("check"), "Simpan");
      saveBtn.addEventListener("click", async () => {
        busy(saveBtn, true);
        try {
          const r = await api(base, { method: "PUT", body: { murid_id: m.murid_id, catatan: ta.value } });
          ta.value = r.catatan_guru;
          saved.className = "save-state ok";
          saved.textContent = "Tersimpan";
        } catch (err) {
          saved.className = "save-state err";
          saved.textContent = "Gagal";
          fail(err);
        }
        busy(saveBtn, false);
      });
      ta.addEventListener("input", () => { saved.className = "save-state wait"; saved.textContent = "Belum disimpan"; });
      const prev = el("button", { class: "btn btn-sm btn-ghost", type: "button" }, icon("file"), "Pratinjau");
      prev.addEventListener("click", () => pdf(m, prev, true));
      const dl = el("button", { class: "btn btn-sm btn-ghost", type: "button" }, icon("download"), "PDF");
      dl.addEventListener("click", () => pdf(m, dl, false));
      const main = final
        ? el("button", { class: "btn btn-sm btn-ghost rp-danger", type: "button" }, icon("unlock"), "Buka kembali")
        : el("button", { class: "btn btn-sm", type: "button", disabled: m.bulan_kurang.length > 0 }, icon("check"), "Finalisasi");
      main.addEventListener("click", () => (final ? reopen([m]) : finalize([m])));
      const pk = x.peringkat || {};
      return el("section", { class: "card rp-card" + (final ? " is-final" : "") },
        el("div", { class: "rp-head" },
          el("div", {}, el("h3", {}, m.nama),
            el("div", { class: "sub" }, [tahfidz && pk.overall ? `Peringkat semester ${pk.overall} dari ${pk.jumlah}` : null,
              `${nFinal}/${x.bulan.length} bulan final`, m.aktif ? null : "Sudah pindah/nonaktif"].filter(Boolean).join(" · "))),
          el("span", { class: `pill ${final ? "pill-ok" : "pill-idle"}` }, final ? "Final" : "Draft")),
        !final && m.bulan_kurang.length ? el("p", { class: "alert alert-warn small" },
          `Raport bulanan belum final: ${m.bulan_kurang.map(periode).join(", ")}. Finalisasi raport bulan itu dulu.`) : null,
        tahfidz ? [
          el("div", { class: "rp-level" }, el("span", { class: "rp-lv" }, `Level ${x.level.awal}`),
            el("span", { "aria-hidden": "true" }, "→"),
            el("span", { class: "rp-lv" + (x.level.akhir > x.level.awal ? " up" : "") }, `Level ${x.level.akhir}`)),
          el("div", { class: "rp-nilais" },
            nilaiBox("Rata-rata ujian", x.ujian, `${x.ujian.n} ujian`),
            nilaiBox("Rata-rata ziyadah", x.ziyadah, x.ziyadah.jumlah || "0 baris"),
            nilaiBox("Rata-rata murajaah", x.murajaah, x.murajaah.jumlah || "0 baris"),
            hadirBox(x.kehadiran))] : null,
        x.umum ? el(tahfidz ? "details" : "div", { class: tahfidz ? "rp-more" : "" },
          tahfidz ? el("summary", {}, "Modul umum semester ini") : null,
          el("div", { class: "rp-nilais" }, x.umum.nilai.map((k) => nilaiBox(k.label, k, `${k.n} bulan`)),
            tahfidz ? null : hadirBox(x.umum.kehadiran))) : null,
        el("label", { for: `rs-cat-${m.murid_id}` }, "Catatan guru"), ta,
        el("div", { class: "rp-actions" }, saved, el("span", { class: "grow" }), saveBtn, prev, dl, m.aktif || final ? main : null));
    }

    const siap = d.murid.filter((m) => m.status === "draft" && m.aktif && !m.bulan_kurang.length);
    const finals = d.murid.filter((m) => m.status === "final");
    const pdfBtn = el("button", { class: "btn btn-sm btn-ghost", type: "button", disabled: !d.murid.length }, icon("download"), "PDF semua");
    pdfBtn.addEventListener("click", async () => {
      busy(pdfBtn, true);
      try { await download(`${base}/pdf`, `raport-semester-${safe(sem.nama)}-${safe(kelas)}-semua.pdf`); } catch (err) { fail(err); }
      busy(pdfBtn, false);
    });
    const allBtn = el("button", { class: "btn btn-sm", type: "button", disabled: !siap.length },
      icon("check"), siap.length ? `Finalisasi yang siap (${siap.length})` : "Belum ada yang siap");
    allBtn.addEventListener("click", () => finalize(siap));
    const reopenAll = finals.length > 1 ? el("button", { class: "btn btn-sm btn-ghost rp-danger", type: "button" },
      icon("unlock"), `Buka kembali semua (${finals.length})`) : null;
    reopenAll?.addEventListener("click", () => reopen(finals));

    const bar = el("section", { class: "card pm-controls" },
      el("div", { class: "pm-selects" },
        mine.length > 1 ? el("div", {}, el("label", { for: "rs-kelas" }, "Kelas"), kelasSel) : null,
        el("div", {}, el("label", { for: "rs-sem" }, "Semester"), semSel)),
      el("div", { class: "rp-summary" },
        el("span", { class: "pill pill-ok" }, `Final ${d.counts.final}/${d.counts.total}`),
        el("span", { class: "pill pill-idle" }, `Draft ${d.counts.draft}`),
        el("span", { class: "pill pill-info" }, `Siap final ${d.counts.siap}`),
        el("span", { class: "grow" }), pdfBtn, reopenAll, allBtn));

    view(SAME, top("Raport bulanan", "/raport"), h, bar, banner,
      d.murid.length ? el("div", { class: "rp-grid" }, d.murid.map(card)) : emptyState("Belum ada murid di kelas ini."));
  };
}
