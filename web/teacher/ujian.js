// Ujian akhir bulan Tahfidz (tahap 3, blueprint §3.5): daftar murid → siapkan soal → layar ujian → hasil.
// Nilai resmi dihitung server (core/ujian.py); di layar ujian nilai sementara dihitung di sini dengan aturan yang sama
// (aritmetika bilangan bulat, bukan float) supaya langsung terlihat saat klik. Klik disimpan ke server setelah tiap
// klik dengan antrean + coba lagi; cadangan di localStorage menjaga klik tak hilang bila koneksi/halaman terputus.
import { api, ApiError } from "./shared/api.js";
import { clear, el, periode, periodNow, shiftPeriod, tanggal } from "./shared/format.js";
import { busy, haptic, icon } from "./shared/fx.js";
import { SURAH, jumlahAyat, namaSurat } from "./shared/quran.js";

const MAX_TAHU = 3;
const MAX_SOAL = 40;
const PRED_LABEL = { mumtaz: "Mumtaz", jayyid: "Jayyid", maqbul: "Maqbul", rasib: "Rasib" };
const PRED_PILL = { mumtaz: "pill-ok", jayyid: "pill-ok", maqbul: "pill-late", rasib: "pill-err" };
const JENIS_LABEL = { salah: "Salah", tahu: "Dikasih tahu" };
const DRAFT_PREFIX = "absensi_ujian_";

export const angka = (v) => (v === null || v === undefined ? "—" : Number(v).toFixed(2).replace(".", ","));
const minus = (v) => (Number(v) === 0 ? "0,00" : `−${angka(v)}`);

/** Sama dengan core/ujian.py::exam_score. Satuan hitung 1/(2n) poin: Salah = n, Dikasih tahu = 2n, bobot soal = 200. */
export function skor(n, klik) {
  const salah = Array(n + 1).fill(0);
  const tahu = Array(n + 1).fill(0);
  for (const k of klik) (k.jenis === "salah" ? salah : tahu)[k.soal] += 1;
  const hundredths = (units) => Math.floor((200 * units + 2 * n) / (4 * n)) / 100; // setengah ke atas, 2 desimal
  let total = 0;
  const soal = [];
  for (let no = 1; no <= n; no++) {
    const t = Math.min(tahu[no], MAX_TAHU);
    const hancur = t >= MAX_TAHU;
    const pot = hancur ? 200 : Math.min(salah[no] * n + t * 2 * n, 200);
    total += pot;
    soal.push({ nomor: no, salah: salah[no], tahu: t, hancur, potongan: hundredths(pot), sisa: hundredths(200 - pot) });
  }
  const nilai = hundredths(Math.max(0, 200 * n - total));
  const predikat = nilai >= 90 ? "mumtaz" : nilai >= 80 ? "jayyid" : nilai >= 70 ? "maqbul" : "rasib";
  return { n, bobot: hundredths(200), soal, total_potongan: hundredths(total), nilai, predikat };
}

const predPill = (p) => el("span", { class: `pill ${PRED_PILL[p] || "pill-idle"}` }, PRED_LABEL[p] || "—");

/** ui = dependensi dari app.js: view, SAME, go, errorBox, loading, emptyState, state. */
export function createUjianPages(ui) {
  const { view, SAME, go, errorBox, loading, emptyState, state } = ui;
  const params = () => new URLSearchParams(location.hash.split("?")[1] || "");
  const link = (k, o = {}) => {
    const q = new URLSearchParams({ k, ...o });
    return `/ujian?${q}`;
  };
  const base = (k) => `/api/kelas/${encodeURIComponent(k)}/ujian`;
  const top = (label, to) => el("header", { class: "topbar only-narrow" },
    el("button", { class: "btn btn-link", onclick: () => go(to) }, icon("back"), label), el("span"));

  // --- 1. Daftar murid + status ujian bulan itu ------------------------------------------------------------

  async function pageList(kelasParam, period) {
    view(top("Kelas Saya", "/kelas"), loading("Memuat daftar ujian…"));
    let mine;
    let data;
    try {
      mine = await api("/api/kelas/mine", { cache: true });
      const ok = mine.kelas.filter((k) => k.sessions.some((s) => s.modul === "tahfidz"));
      if (!ok.length) {
        view(SAME, top("Kelas Saya", "/kelas"),
          el("div", { class: "page-head" }, el("h1", {}, "Ujian")),
          emptyState("Belum ada kelas Tahfidz yang Anda pegang. Ujian akhir bulan hanya untuk kelas Tahfidz."));
        return;
      }
      mine = ok;
      const kelas = ok.some((k) => k.name === kelasParam) ? kelasParam : ok[0].name;
      data = await api(`${base(kelas)}?period=${period}`);
    } catch (err) {
      view(SAME, top("Kelas Saya", "/kelas"), errorBox(err),
        el("button", { class: "btn", onclick: () => go("/kelas") }, "Kembali ke Kelas Saya"));
      return;
    }
    const kelas = data.kelas;
    const minPeriod = shiftPeriod(periodNow(), -1);
    const kelasSel = el("select", { id: "ux-kelas", "aria-label": "Kelas" },
      mine.map((k) => el("option", { value: k.name, selected: k.name === kelas }, k.name)));
    kelasSel.addEventListener("change", () => go(link(kelasSel.value, { p: period })));
    const nav = el("div", { class: "period-nav" },
      el("button", { class: "btn btn-sm btn-ghost", disabled: period <= minPeriod, "aria-label": "Bulan sebelumnya",
        onclick: () => go(link(kelas, { p: shiftPeriod(period, -1) })) }, icon("back"), "Sebelumnya"),
      el("strong", {}, data.period_label),
      el("button", { class: "btn btn-sm btn-ghost", disabled: period >= periodNow(),
        onclick: () => go(link(kelas, { p: shiftPeriod(period, 1) })) }, "Berikutnya"));

    const card = (m) => {
      const statusPill = m.status === "final" ? el("span", { class: "pill pill-ok" }, "Selesai")
        : m.status === "berjalan" ? el("span", { class: "pill pill-info live" }, "Sedang berjalan")
          : el("span", { class: "pill pill-idle" }, "Belum ujian");
      const go_ = m.status === "belum" ? link(kelas, { m: m.murid_id, p: period })
        : link(kelas, { u: m.ujian_id, p: period });
      const label = m.status === "belum" ? "Mulai ujian" : m.status === "berjalan" ? "Lanjutkan" : "Lihat hasil";
      return el("div", { class: `ux-murid st-${m.status}` },
        el("div", { class: "who" },
          el("div", { class: "nm" }, m.nama),
          el("div", { class: "sub" }, [`Level ${m.level}`, m.nis ? `NIS ${m.nis}` : null,
            m.jumlah_soal ? `${m.jumlah_soal} soal` : null,
            m.dibatalkan ? `${m.dibatalkan} ujian dibatalkan` : null,
            m.raport_final ? "Raport final — terkunci" : null].filter(Boolean).join(" · "))),
        el("div", { class: "res" }, statusPill,
          m.status === "final" ? el("span", { class: "nilai" }, el("strong", {}, angka(m.nilai)), predPill(m.predikat)) : null),
        el("button", { class: m.status === "belum" ? "btn" : "btn btn-ghost",
          disabled: m.raport_final && m.status === "belum", onclick: () => { haptic(10); go(go_); } },
          icon(m.status === "final" ? "file" : "play"), label));
    };
    const c = data.counts;
    view(SAME, top("Kelas Saya", "/kelas"),
      el("div", { class: "page-head" }, el("h1", {}, "Ujian akhir bulan"),
        el("p", {}, "Pilih murid, isi soal, lalu catat Salah / Dikasih tahu. Nilai dihitung otomatis.")),
      el("section", { class: "card pm-controls" },
        mine.length > 1 ? el("div", { class: "pm-selects" }, el("div", {}, el("label", { for: "ux-kelas" }, "Kelas"), kelasSel))
          : el("div", { class: "card-title" }, `Kelas ${kelas}`),
        nav),
      el("div", { class: "stats hist-stats" },
        el("div", { class: "stat" }, el("div", { class: "k" }, "Sudah ujian"), el("div", { class: "v" }, `${c.final}/${c.murid}`)),
        el("div", { class: "stat" }, el("div", { class: "k" }, "Sedang berjalan"), el("div", { class: "v" }, String(c.berjalan)))),
      !data.tahfidz ? el("div", { class: "alert alert-warn", role: "status" },
        "Kelas ini belum memakai modul Tahfidz di jadwal. Hubungi admin.") : null,
      data.murid.length ? el("div", { class: "ux-murid-list" }, data.murid.map(card))
        : emptyState("Belum ada murid di kelas ini."));
  }

  // --- 2. Siapkan soal --------------------------------------------------------------------------------------

  async function pagePrepare(kelas, muridId, period) {
    view(top("Daftar ujian", link(kelas, { p: period })), loading("Menyiapkan…"));
    let murid;
    try {
      const list = await api(`/api/kelas/${encodeURIComponent(kelas)}/murid`);
      murid = list.find((m) => m.murid_id === muridId);
      if (!murid) throw new ApiError(404, "MURID_NOT_FOUND", "Murid tidak ditemukan di kelas ini.");
    } catch (err) {
      view(SAME, top("Daftar ujian", link(kelas, { p: period })), errorBox(err));
      return;
    }
    const soal = []; // {surat, ayat} per soal
    let n = 5;
    const rowsBox = el("div", { class: "ux-rows" });
    const info = el("p", { class: "muted small" });
    const msg = el("div", { "aria-live": "polite" });
    const start = el("button", { class: "btn btn-lg", type: "button" }, icon("play"), "Mulai ujian");
    const nInput = el("input", { type: "number", id: "ux-n", min: "1", max: String(MAX_SOAL), inputmode: "numeric", value: String(n),
      "aria-label": "Jumlah soal" });

    const rowError = (s) => {
      if (!s.surat) return "Pilih surat";
      if (!s.ayat) return "Isi ayat awal";
      if (s.ayat < 1 || s.ayat > jumlahAyat(s.surat)) return `${namaSurat(s.surat)} hanya ${jumlahAyat(s.surat)} ayat`;
      return null;
    };
    const check = () => {
      const bad = soal.map(rowError);
      bad.forEach((e, i) => {
        const hint = rowsBox.children[i]?.querySelector(".hint");
        if (hint) hint.textContent = e && (soal[i].surat || soal[i].ayat) ? e : "";
      });
      info.textContent = n >= 1 ? `Bobot tiap soal ${angka(100 / n)} poin (100 ÷ ${n}). Salah −0,5 · Dikasih tahu −1 · ke-3 = soal hancur.` : "";
      start.disabled = bad.some(Boolean) || !(n >= 1 && n <= MAX_SOAL);
    };
    function drawRows() {
      while (soal.length < n) soal.push({ surat: soal.length ? soal[soal.length - 1].surat : null, ayat: null });
      soal.length = n;
      clear(rowsBox);
      soal.forEach((s, i) => {
        const sel = el("select", { "aria-label": `Surat soal ${i + 1}` },
          el("option", { value: "" }, "Pilih surat…"),
          SURAH.map(([nama], j) => el("option", { value: String(j + 1), selected: s.surat === j + 1 }, `${j + 1}. ${nama}`)));
        const ayat = el("input", { type: "number", inputmode: "numeric", min: "1", step: "1", placeholder: "Ayat",
          value: s.ayat ? String(s.ayat) : "", "aria-label": `Ayat awal soal ${i + 1}` });
        sel.addEventListener("change", () => {
          s.surat = sel.value ? Number(sel.value) : null;
          ayat.max = s.surat ? String(jumlahAyat(s.surat)) : "";
          check();
        });
        ayat.addEventListener("input", () => { s.ayat = ayat.value ? Number(ayat.value) : null; check(); });
        if (s.surat) ayat.max = String(jumlahAyat(s.surat));
        rowsBox.append(el("div", { class: "ux-row" },
          el("span", { class: "no" }, String(i + 1)), sel, ayat, el("div", { class: "hint row-hint" })));
      });
      check();
    }
    const setN = (v) => {
      const x = Math.max(1, Math.min(MAX_SOAL, Math.round(Number(v) || 1)));
      n = x;
      nInput.value = String(x);
      drawRows();
    };
    nInput.addEventListener("change", () => setN(nInput.value));
    const quick = el("div", { class: "ux-quick", role: "group", "aria-label": "Jumlah soal cepat" },
      [3, 5, 10, 15].map((v) => el("button", { type: "button", class: "chip", onclick: () => setN(v) }, `${v} soal`)));

    start.addEventListener("click", async () => {
      busy(start, true);
      clear(msg);
      try {
        const body = { murid_id: muridId, soal: soal.map((s) => ({ surat: s.surat, ayat: s.ayat })) };
        if (period !== periodNow()) body.period = period;
        const u = await api(base(kelas), { method: "POST", body });
        haptic(20);
        go(link(kelas, { u: u.ujian_id, p: period }));
      } catch (err) {
        busy(start, false);
        haptic([20, 40, 20]);
        const extra = err instanceof ApiError && err.extra?.ujian_id
          ? [" ", el("button", { class: "btn btn-sm btn-ghost", type: "button",
            onclick: () => go(link(kelas, { u: err.extra.ujian_id, p: period })) }, "Buka ujian itu")] : [];
        msg.append(errorBox(err, extra));
      }
    });

    view(SAME, top("Daftar ujian", link(kelas, { p: period })),
      el("div", { class: "page-head" }, el("h1", {}, `Ujian ${murid.nama}`),
        el("p", {}, `Kelas ${kelas} · Level ${murid.level} · Ujian bulan ${periode(period)}`)),
      el("div", { class: "ux-prep" },
        el("section", { class: "card" },
          el("div", { class: "card-title" }, "Jumlah soal"),
          el("div", { class: "ux-n" }, nInput), quick, info),
        el("section", { class: "card" },
          el("div", { class: "card-title" }, "Surat & ayat awal tiap soal", el("span", { class: "sub" }, "boleh pindah surat")),
          rowsBox),
        msg,
        el("div", { class: "save-bar" }, start)));
    drawRows();
  }

  // --- 3. Layar ujian ---------------------------------------------------------------------------------------

  function pageRun(kelas, d, period) {
    const n = d.jumlah_soal;
    const draftKey = DRAFT_PREFIX + d.ujian_id;
    const readDraft = () => { try { return JSON.parse(localStorage.getItem(draftKey) || "null"); } catch { return null; } };
    const writeDraft = (synced) => { try { localStorage.setItem(draftKey, JSON.stringify({ klik, synced })); } catch { /* penuh/diblokir */ } };

    let klik = d.klik.map((k) => ({ soal: k.soal, jenis: k.jenis }));
    let dirty = false;
    const draft = readDraft();
    if (draft && draft.synced === false && Array.isArray(draft.klik)
      && JSON.stringify(draft.klik) !== JSON.stringify(klik)) { klik = draft.klik; dirty = true; } // klik yang belum sempat terkirim

    const saveState = el("span", { class: "save-state", role: "status" });
    const banner = el("div", { "aria-live": "polite" });
    let saving = false;
    let failures = 0;
    let retry = null;
    let fatal = false;
    const setSave = (kind, text) => { saveState.className = `save-state ${kind}`; saveState.textContent = text; };

    async function flush() {
      if (saving || fatal) return;
      clearTimeout(retry);
      saving = true;
      try {
        while (dirty) {
          dirty = false;
          const snap = klik.map((k) => ({ ...k }));
          setSave("wait", "Menyimpan…");
          try {
            await api(`${base(kelas)}/${d.ujian_id}`, { method: "PUT", body: { klik: snap } });
            failures = 0;
            clear(banner);
          } catch (err) {
            const permanent = err instanceof ApiError && err.status >= 400 && err.status < 500
              && ![408, 429].includes(err.status) && err.code !== "OFFLINE";
            if (permanent) {
              fatal = true;
              setSave("err", "Gagal menyimpan");
              clear(banner).append(errorBox(err), el("button", { class: "btn btn-sm btn-ghost", type: "button",
                onclick: () => { try { localStorage.removeItem(draftKey); } catch { /* abaikan */ } go(link(kelas, { u: d.ujian_id, p: period })); } },
              "Muat ulang dari server"));
              return;
            }
            dirty = true;
            failures += 1;
            setSave("err", "Belum tersimpan — mencoba lagi…");
            retry = setTimeout(flush, Math.min(2000 * 2 ** Math.min(failures, 3), 15000));
            return;
          }
        }
        writeDraft(true);
        setSave("ok", "Tersimpan di server");
      } finally {
        saving = false;
      }
    }
    const onOnline = () => { if (dirty) flush(); };
    const onUnload = (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("online", onOnline);
    window.addEventListener("beforeunload", onUnload);
    state.cleanup.push(() => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("beforeunload", onUnload);
    });

    // --- tampilan ---
    const nilaiEl = el("div", { class: "ux-nilai", "aria-live": "polite" });
    const predEl = el("span");
    const potEl = el("div", { class: "ux-pot" });
    const undoBtn = el("button", { class: "btn btn-ghost btn-lg", type: "button" }, icon("back"), "Batalkan klik terakhir");
    const finishBtn = el("button", { class: "btn btn-lg", type: "button" }, icon("check"), "Selesai ujian");
    const cards = d.soal.map((s) => {
      const refs = {
        potong: el("span", { class: "pot" }), sisa: el("span", { class: "sisa" }), salah: el("span", { class: "cnt" }),
        dots: el("span", { class: "dots", "aria-hidden": "true" }, [0, 1, 2].map(() => el("i"))),
        tahuTxt: el("span", { class: "cnt" }), tag: el("div", { class: "ux-hancur-tag", role: "status" }),
      };
      refs.btnSalah = el("button", { type: "button", class: "ux-btn salah", "aria-label": `Salah, soal ${s.nomor}` },
        "Salah", el("small", {}, "−½"));
      refs.btnTahu = el("button", { type: "button", class: "ux-btn tahu" }, "Dikasih tahu", el("small", {}));
      refs.btnSalah.addEventListener("click", () => add(s.nomor, "salah"));
      refs.btnTahu.addEventListener("click", () => add(s.nomor, "tahu"));
      refs.node = el("article", { class: "ux-soal", "aria-label": `Soal ${s.nomor}` },
        el("header", {}, el("span", { class: "no" }, `Soal ${s.nomor}`), el("span", { class: "lbl" }, s.label)),
        el("div", { class: "ux-meter" },
          el("div", {}, el("span", { class: "k" }, "Potongan"), refs.potong),
          el("div", {}, el("span", { class: "k" }, "Sisa nilai soal"), refs.sisa)),
        el("div", { class: "ux-counts" }, el("span", {}, "Salah ", refs.salah), el("span", {}, "Dikasih tahu ", refs.tahuTxt, refs.dots)),
        refs.tag,
        el("div", { class: "ux-btns" }, refs.btnSalah, refs.btnTahu));
      return refs;
    });

    function refresh() {
      const r = skor(n, klik);
      nilaiEl.textContent = angka(r.nilai);
      clear(predEl).append(predPill(r.predikat));
      potEl.textContent = `Potongan ${minus(r.total_potongan)} dari 100 · ${n} soal × ${angka(r.bobot)}`;
      r.soal.forEach((s, i) => {
        const c = cards[i];
        c.potong.textContent = minus(s.potongan);
        c.sisa.textContent = `${angka(s.sisa)} / ${angka(r.bobot)}`;
        c.salah.textContent = `×${s.salah}`;
        c.tahuTxt.textContent = `${s.tahu}/${MAX_TAHU}`;
        [...c.dots.children].forEach((dot, j) => dot.classList.toggle("on", j < s.tahu));
        c.node.classList.toggle("hancur", s.hancur);
        c.node.classList.toggle("kena", !s.hancur && (s.salah > 0 || s.tahu > 0));
        c.btnSalah.disabled = s.hancur;
        c.btnTahu.disabled = s.hancur;
        c.btnTahu.setAttribute("aria-label", `Dikasih tahu ke-${Math.min(s.tahu + 1, MAX_TAHU)}, soal ${s.nomor}`);
        c.btnTahu.lastChild.textContent = s.hancur ? "—" : `−1 · ke-${s.tahu + 1} dari ${MAX_TAHU}`;
        c.tag.textContent = s.hancur ? `SOAL HANCUR — potongan penuh ${minus(s.potongan)}` : "";
      });
      const last = klik[klik.length - 1];
      undoBtn.disabled = !last;
      undoBtn.replaceChildren(icon("back"), last ? `Batalkan: soal ${last.soal} ${JENIS_LABEL[last.jenis]}` : "Batalkan klik terakhir");
    }

    function change(next, vibrate) {
      klik = next;
      dirty = true;
      writeDraft(false);
      refresh();
      setSave("wait", "Menyimpan…");
      haptic(vibrate);
      flush();
    }
    function add(no, jenis) {
      const s = skor(n, klik).soal[no - 1];
      if (s.hancur) return;
      const hancurBaru = jenis === "tahu" && s.tahu + 1 >= MAX_TAHU;
      change([...klik, { soal: no, jenis }], hancurBaru ? [30, 50, 30] : 10);
    }
    undoBtn.addEventListener("click", () => { if (klik.length) change(klik.slice(0, -1), 8); });

    finishBtn.addEventListener("click", async () => {
      const r = skor(n, klik);
      if (!window.confirm(`Selesaikan ujian ${d.murid.nama}?\nNilai akhir ${angka(r.nilai)} (${PRED_LABEL[r.predikat]}). `
        + "Setelah selesai, ujian hanya bisa diulang dengan membukanya kembali.")) return;
      busy(finishBtn, true);
      try {
        const res = await api(`${base(kelas)}/${d.ujian_id}/finish`, { method: "POST", body: { klik } });
        fatal = true; // tidak ada lagi yang perlu disimpan
        try { localStorage.removeItem(draftKey); } catch { /* abaikan */ }
        haptic([20, 40, 20]);
        view(...resultView(kelas, res, period));
      } catch (err) {
        busy(finishBtn, false);
        haptic([20, 40, 20]);
        clear(banner).append(errorBox(err));
      }
    });

    const cancelBtn = el("button", { class: "btn btn-sm btn-ghost btn-danger-link", type: "button" }, icon("ban"), "Batalkan ujian ini");
    cancelBtn.addEventListener("click", async () => {
      if (!window.confirm(`Batalkan ujian ${d.murid.nama}? Semua klik di ujian ini tidak dipakai. Ujian tetap tercatat berstatus dibatalkan.`)) return;
      busy(cancelBtn, true);
      try {
        fatal = true;
        await api(`${base(kelas)}/${d.ujian_id}/cancel`, { method: "POST", body: {} });
        try { localStorage.removeItem(draftKey); } catch { /* abaikan */ }
        go(link(kelas, { p: period }));
      } catch (err) {
        fatal = false;
        busy(cancelBtn, false);
        clear(banner).append(errorBox(err));
      }
    });

    view(SAME, top("Daftar ujian", link(kelas, { p: period })),
      el("div", { class: "ux-bar" },
        el("div", {}, el("div", { class: "ux-who" }, d.murid.nama, el("span", { class: "sub" }, ` · Level ${d.murid.level} · ${kelas}`)),
          el("div", { class: "ux-nilai-row" }, nilaiEl, predEl), potEl),
        el("div", { class: "ux-save" }, saveState)),
      banner,
      el("div", { class: "ux-grid" }, cards.map((c) => c.node)),
      el("div", { class: "ux-actions" }, undoBtn, finishBtn),
      el("div", { class: "ux-cancel" }, cancelBtn));
    refresh();
    if (dirty) flush(); else setSave("ok", "Tersimpan di server");
  }

  // --- 4. Hasil (selesai / dibatalkan) -------------------------------------------------------------------------

  function resultView(kelas, d, period) {
    const r = d.hasil;
    const final = d.status === "final";
    const reason = el("textarea", { rows: "2", maxlength: "500", id: "ux-alasan", placeholder: "mis. Murid sakit saat ujian" });
    const form = el("section", { class: "card", hidden: true },
      el("div", { class: "card-title" }, "Buka kembali ujian"),
      el("p", { class: "muted small" }, "Ujian ini akan berstatus dibatalkan (tetap tersimpan) dan murid bisa diuji ulang. Tercatat di audit."),
      el("label", { for: "ux-alasan" }, "Alasan (wajib)"), reason, el("div", { "aria-live": "polite", id: "ux-msg" }));
    const confirm = el("button", { class: "btn", type: "button" }, icon("unlock"), "Buka kembali");
    const msg = form.querySelector("#ux-msg");
    confirm.addEventListener("click", async () => {
      if (!reason.value.trim()) { clear(msg).append(el("div", { class: "alert alert-err", role: "alert" }, "Isi alasan dulu.")); return; }
      busy(confirm, true);
      try {
        await api(`${base(kelas)}/${d.ujian_id}/reopen`, { method: "POST", body: { reason: reason.value.trim() } });
        go(link(kelas, { m: d.murid.murid_id, p: period }));
      } catch (err) {
        busy(confirm, false);
        clear(msg).append(errorBox(err));
      }
    });
    form.append(el("div", { class: "row-end" }, confirm));
    const openBtn = el("button", { class: "btn btn-ghost", type: "button", onclick: () => { form.hidden = false; reason.focus(); openBtn.hidden = true; } },
      icon("unlock"), "Buka kembali untuk ujian ulang");
    return [top("Daftar ujian", link(kelas, { p: period })),
      el("div", { class: "page-head" }, el("h1", {}, `Hasil ujian ${d.murid.nama}`),
        el("p", {}, `Kelas ${kelas} · Level ${d.murid.level} · ${d.period_label} · ${tanggal(d.date)}`)),
      el("section", { class: "card ux-hasil" },
        el("div", { class: "ux-nilai-row" },
          el("div", { class: "ux-nilai" }, angka(final ? d.nilai : r?.nilai)),
          final ? predPill(d.predikat) : el("span", { class: "pill pill-idle" }, "Dibatalkan")),
        el("p", { class: "muted small" }, `${d.jumlah_soal} soal × ${angka(r?.bobot)} poin · potongan ${minus(r?.total_potongan)}`
          + (final ? "" : " · ujian ini tidak dipakai (dibatalkan)"))),
      el("div", { class: "mwrap" }, el("table", { class: "mtable hist-table ux-table", role: "table" },
        el("thead", { role: "rowgroup" }, el("tr", { role: "row" },
          ["Soal", "Salah", "Dikasih tahu", "Potongan", "Sisa"].map((h) => el("th", { role: "columnheader" }, h)))),
        el("tbody", { role: "rowgroup" }, (r?.soal || []).map((s, i) => el("tr", { class: "mrow" + (s.hancur ? " hancur-row" : ""), role: "row" },
          el("td", { class: "c-name", "data-label": "Soal" }, el("div", { class: "nm" }, `Soal ${s.nomor}`),
            el("div", { class: "sub" }, d.soal[i]?.label || "")),
          el("td", { class: "c-att", "data-label": "Salah" }, `×${s.salah}`),
          el("td", { class: "c-jumlah", "data-label": "Dikasih tahu" }, s.hancur ? el("strong", { class: "warn" }, "HANCUR (3/3)") : `${s.tahu}/${MAX_TAHU}`),
          el("td", { class: "c-nilai", "data-label": "Potongan" }, minus(s.potongan)),
          el("td", { class: "c-nmur", "data-label": "Sisa" }, angka(s.sisa))))))),
      el("div", { class: "ux-after" },
        ...(final ? [openBtn, form] : []),
        el("button", { class: "btn btn-ghost", onclick: () => go(link(kelas, { p: period })) }, "Kembali ke daftar"))];
  }

  async function pageExam(kelas, ujianId, period) {
    view(top("Daftar ujian", link(kelas, { p: period })), loading("Memuat ujian…"));
    let d;
    try {
      d = await api(`${base(kelas)}/${ujianId}`);
    } catch (err) {
      view(SAME, top("Daftar ujian", link(kelas, { p: period })), errorBox(err),
        el("button", { class: "btn", onclick: () => go(link(kelas, { p: period })) }, "Kembali ke daftar"));
      return;
    }
    if (d.status === "berjalan") pageRun(kelas, d, period);
    else view(SAME, ...resultView(kelas, d, period));
  }

  return async function pageUjian() {
    const p = params();
    const period = /^\d{4}-\d{2}$/.test(p.get("p") || "") ? p.get("p") : periodNow();
    const kelas = p.get("k");
    if (p.get("u") && kelas) await pageExam(kelas, p.get("u"), period);
    else if (p.get("m") && kelas) await pagePrepare(kelas, p.get("m"), period);
    else await pageList(kelas, period);
  };
}
