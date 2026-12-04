// Isian Tahfidz mode Setoran (tahap 2): sel tambahan per murid di tabel pertemuan, dan halaman Murid.
// Server (core/tahfidz.py) yang menghitung target, nilai efektif, dan PR; di sini hanya input + tampilan.
// Satu DOM untuk semua layar: sel tabel di desktop, kartu bertumpuk di HP (label dari data-label, lihat styles.css).
import { SURAH, formatRentang, jumlahAyat } from "./shared/quran.js";
import { el, tanggalPendek } from "./shared/format.js";
import { profilSections } from "./shared/dashboard.js";

export const PREDIKAT = [["mumtaz", "Mumtaz"], ["jayyid", "Jayyid"], ["maqbul", "Maqbul"], ["rasib", "Rasib"]];
const LABEL = Object.fromEntries(PREDIKAT);
const COLS = { ziyadah: ["lembar", "halaman", "baris"], murajaah: ["juz", "lembar", "halaman", "baris"] };
const COL_LABEL = { juz: "Juz", lembar: "Lembar", halaman: "Hal", baris: "Baris" };
const kindOf = (jenis) => (jenis === "ziyadah" ? "ziyadah" : "murajaah");

/** Total baris (juz×300 + lembar×30 + halaman×15 + baris). */
export function toBaris(t) {
  return (t.juz || 0) * 300 + (t.lembar || 0) * 30 + (t.halaman || 0) * 15 + (t.baris || 0);
}

function split(total, kind) {
  let rest = total || 0;
  let juz = 0;
  if (kind !== "ziyadah") { juz = Math.floor(rest / 300); rest %= 300; }
  const lembar = Math.floor(rest / 30); rest %= 30;
  return { juz, lembar, halaman: Math.floor(rest / 15), baris: rest % 15 };
}

/** Sama dengan core/tahfidz.py::format_takaran. */
export function formatTakaran(total, kind) {
  const t = split(total, kind);
  return ["juz", "lembar", "halaman", "baris"].filter((k) => t[k]).map((k) => `${t[k]} ${k}`).join(" ") || "0 baris";
}

/** Cek batas kolom di klien (server tetap memutuskan). null = valid. */
function takaranError(t, kind) {
  if (t.baris > 14) return `Baris maksimal 14 — ${t.baris} baris = isi ${Math.floor(t.baris / 15)} halaman ${t.baris % 15} baris.`;
  if (t.halaman > 1) return `Halaman maksimal 1 — ${t.halaman} halaman = isi ${Math.floor(t.halaman / 2)} lembar ${t.halaman % 2} halaman.`;
  if (kind === "murajaah" && t.lembar > 9) return `Lembar maksimal 9 — ${t.lembar} lembar = isi ${Math.floor(t.lembar / 10)} juz ${t.lembar % 10} lembar.`;
  return null;
}

let uid = 0;

/** Kotak angka juz/lembar/halaman/baris. blankIsNull: semua kosong → null (PR belum disetor). */
function takaranInput(kind, value, { disabled, label, blankIsNull, onInput }) {
  const inputs = {};
  const id = `tk${++uid}`;
  const boxes = COLS[kind].map((k) => {
    const v = value ? value[k] : null;
    const inp = el("input", { type: "number", inputmode: "numeric", min: "0", step: "1", id: `${id}-${k}`,
      max: { juz: 30, lembar: kind === "ziyadah" ? 300 : 9, halaman: 1, baris: 14 }[k],
      value: v ? String(v) : "", placeholder: "0", disabled,
      "aria-label": `${label} — ${COL_LABEL[k].toLowerCase()}` });
    inp.addEventListener("input", onInput);
    inputs[k] = inp;
    return el("label", { class: "tk-box", for: inp.id }, el("span", {}, COL_LABEL[k]), inp);
  });
  const node = el("div", { class: "tk", role: "group", "aria-label": label }, boxes);
  return {
    node,
    /** {takaran, error} — takaran null bila blankIsNull & semua kosong. */
    read() {
      const raw = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value.trim()]));
      if (blankIsNull && Object.values(raw).every((v) => v === "")) return { takaran: null, error: null };
      const t = { juz: 0, lembar: 0, halaman: 0, baris: 0 };
      for (const [k, v] of Object.entries(raw)) {
        const n = v === "" ? 0 : Number(v);
        if (!Number.isInteger(n) || n < 0) return { takaran: null, error: "Jumlah harus bilangan bulat ≥ 0." };
        t[k] = n;
      }
      const error = takaranError(t, kind);
      for (const [k, i] of Object.entries(inputs)) {
        i.setAttribute("aria-invalid", String(Boolean(error) && ((k === "baris" && t.baris > 14)
          || (k === "halaman" && t.halaman > 1) || (k === "lembar" && kind === "murajaah" && t.lembar > 9))));
      }
      return { takaran: t, error };
    },
  };
}

function predikatSelect(value, { disabled, label, onChange }) {
  const s = el("select", { disabled, "aria-label": label },
    el("option", { value: "" }, "— nilai —"),
    PREDIKAT.map(([k, l]) => el("option", { value: k, selected: value === k }, l)));
  s.addEventListener("change", onChange);
  return s;
}

function suratSelect(value, { disabled, label, onChange }) {
  const s = el("select", { disabled, "aria-label": label, class: "surat" },
    el("option", { value: "" }, "Surat…"),
    SURAH.map(([n], i) => el("option", { value: String(i + 1), selected: value === i + 1 }, `${i + 1}. ${n}`)));
  s.addEventListener("change", onChange);
  return s;
}

function ayatInput(surat, value, { disabled, label, onInput }) {
  const i = el("input", { type: "number", inputmode: "numeric", min: "1", max: surat ? jumlahAyat(surat) : 286,
    value: value || "", placeholder: "ayat", disabled, "aria-label": label, class: "ayat" });
  i.addEventListener("input", onInput);
  return i;
}

/** Ringkas: "minimal 4 · target 6 (kurang kemarin 2)". */
export function targetText(t) {
  if (!t) return "";
  return t.kurang_kemarin
    ? `minimal ${t.minimal} · target ${t.target} (kurang kemarin ${t.kurang_kemarin})`
    : `minimal ${t.minimal} baris`;
}

/** Label nilai efektif: "Maqbul otomatis · menunggu", "Maqbul otomatis → Jayyid", "Jayyid". */
export function evalLabel(e) {
  if (!e) return null;
  const eff = LABEL[e.nilai_efektif];
  switch (e.status) {
    case "menunggu": return ["auto", "Maqbul otomatis · menunggu"];
    case "dikonversi": return ["conv", `Maqbul otomatis → ${eff}`];
    case "maqbul_final": return ["auto", "Maqbul final"];
    case "rasib": return ["bad", "Rasib (tidak bisa dikonversi)"];
    default: return [e.nilai_efektif === e.nilai_guru ? "" : "conv", eff];
  }
}

function evalChip(e) {
  const l = evalLabel(e);
  return l ? el("span", { class: `eval-chip ${l[0]}`, title: e.alasan }, l[1]) : null;
}

/** Isian setoran berisi sesuatu (untuk konfirmasi sebelum mengubah kehadiran dari Hadir). */
export function hasSetoranData(s) {
  if (!s) return false;
  return Boolean(s.jenis === "ulang" || s.baris || s.nilai_setoran || s.nilai_murajaah || s.dari_surat || s.sampai_surat
    || s.catatan_setoran || (s.pr_next || []).some(Boolean) || (s.pr_due || []).some((p) => p.takaran));
}

const td = (cls, label, ...children) => el("td", { class: cls, role: "cell", "data-label": label }, ...children);

/**
 * Sel isian setoran untuk satu murid. row.setoran = objek dari server (selalu ada untuk modul tahfidz mode setoran).
 * ctx: {editable, onChange(row)}. Mengembalikan {targetNode, cells, note, collect(), update(serverSetoran)}.
 */
export function setoranCells(row, ctx) {
  const s = row.setoran;
  const hadir = row.status === "H";
  const disabled = !ctx.editable;
  const changed = () => { refresh(); ctx.onChange(row); };

  const targetLine = el("div", { class: "target-line" });
  const chipSlot = el("div", { class: "chip-slot" });
  const hint = el("div", { class: "row-hint", role: "alert" });
  const targetNode = el("div", {}, targetLine, chipSlot);

  if (!hadir) {
    targetLine.textContent = row.status ? "" : `${targetText(s.target)} · isi kehadiran dulu`;
    const na = (cls, label) => td(`${cls} na`, label, el("span", { class: "muted" }, "—"));
    return {
      targetNode, note: null,
      cells: [na("c-setoran", "Setoran"), na("c-jumlah", "Jumlah"), na("c-nilai", "Nilai"),
        na("c-pr", "PR murajaah"), na("c-nmur", "Nilai murajaah"), na("c-prnext", "PR berikutnya")],
      collect: () => ({ body: null }), update: () => {},
    };
  }

  // --- jenis + rentang ---
  let jenis = s.jenis || "ziyadah";
  const jenisBtns = [["ziyadah", "Ziyadah"], ["ulang", "Setoran ulang"]].map(([k, l]) => el("button", {
    type: "button", class: "seg-btn seg-jenis", "aria-pressed": String(jenis === k), disabled,
    onclick: () => { if (jenis === k) return; setJenis(k); changed(); } }, l));
  const jenisSeg = el("div", { class: "jenis", role: "group", "aria-label": `Jenis setoran ${row.nama}` }, jenisBtns);

  const dariS = suratSelect(s.dari_surat, { disabled, label: `Dari surat (${row.nama})`, onChange: () => {
    dariA.max = dariS.value ? jumlahAyat(Number(dariS.value)) : 286;
    if (!sampaiS.value && dariS.value) sampaiS.value = dariS.value; // biasanya satu surat
    sampaiA.max = sampaiS.value ? jumlahAyat(Number(sampaiS.value)) : 286;
    changed();
  } });
  const dariA = ayatInput(s.dari_surat, s.dari_ayat, { disabled, label: `Dari ayat (${row.nama})`, onInput: changed });
  const sampaiS = suratSelect(s.sampai_surat, { disabled, label: `Sampai surat (${row.nama})`, onChange: () => {
    sampaiA.max = sampaiS.value ? jumlahAyat(Number(sampaiS.value)) : 286;
    changed();
  } });
  const sampaiA = ayatInput(s.sampai_surat, s.sampai_ayat, { disabled, label: `Sampai ayat (${row.nama})`,
    onInput: changed });
  const rentang = el("div", { class: "rentang" },
    el("div", { class: "pt" }, el("span", { class: "k" }, "Dari"), dariS, dariA),
    el("div", { class: "pt" }, el("span", { class: "k" }, "Sampai"), sampaiS, sampaiA));

  // --- jumlah (berganti kolom saat jenis berubah) ---
  const jumlahWrap = el("div", { class: "jumlah" });
  let tk;
  function buildTakaran(total) {
    const kind = kindOf(jenis);
    tk = takaranInput(kind, split(total, kind), { disabled, label: `Jumlah setoran ${row.nama}`, onInput: changed });
    jumlahWrap.replaceChildren(tk.node);
  }
  buildTakaran(s.baris);
  const warn = el("div", { class: "below" });

  function setJenis(k) {
    const cur = tk.read().takaran;
    jenis = k;
    jenisBtns.forEach((b, i) => b.setAttribute("aria-pressed", String(["ziyadah", "ulang"][i] === k)));
    buildTakaran(cur ? toBaris(cur) : 0);
    nilaiLabel.textContent = k === "ziyadah" ? "Nilai ziyadah" : "Nilai setoran ulang (masuk murajaah)";
  }

  // --- nilai ---
  const nilai = predikatSelect(s.nilai_setoran, { disabled, label: `Nilai setoran ${row.nama}`, onChange: changed });
  const nilaiLabel = el("div", { class: "k small muted" }, jenis === "ziyadah" ? "Nilai ziyadah" : "Nilai setoran ulang (masuk murajaah)");

  // --- PR murajaah yang terisi otomatis ---
  const prInputs = (s.pr_due || []).map((p) => ({
    p, tk: takaranInput("murajaah", p.takaran, { disabled, blankIsNull: true, label: `Jumlah PR ${p.slot} ${row.nama}`,
      onInput: changed }),
  }));
  const prCell = prInputs.length
    ? el("div", { class: "pr-due" }, prInputs.map(({ p, tk: t }) => el("div", { class: "pr-item" },
      el("div", { class: "isi" }, `PR${p.slot} · ${p.isi}`,
        p.assigned_date ? el("span", { class: "muted small" }, ` · dari ${tanggalPendek(p.assigned_date)}`) : null),
      t.node)))
    : el("span", { class: "muted small" }, "Tidak ada PR");
  const nmur = predikatSelect(s.nilai_murajaah, { disabled, label: `Nilai murajaah ${row.nama}`, onChange: changed });

  // --- PR berikutnya ---
  const nextInputs = [0, 1, 2].map((i) => {
    const inp = el("input", { type: "text", maxlength: "200", value: (s.pr_next || [])[i] || "", disabled,
      placeholder: i === 0 ? "mis. An-Naba' 1–20" : "", "aria-label": `PR ${i + 1} berikutnya ${row.nama}` });
    inp.addEventListener("input", changed);
    return inp;
  });
  const nextCell = el("div", { class: "pr-next" },
    nextInputs.map((inp, i) => el("div", { class: "pt" }, el("span", { class: "k" }, `PR${i + 1}`), inp)));

  const note = el("input", { type: "text", maxlength: "1000", placeholder: "Catatan setoran (opsional)",
    value: s.catatan_setoran || "", disabled, "aria-label": `Catatan setoran ${row.nama}` });
  note.addEventListener("input", changed);

  let server = s;
  function refresh() {
    const t = server.target;
    const cur = tk.read();
    const total = cur.takaran ? toBaris(cur.takaran) : 0;
    targetLine.replaceChildren(jenis === "ziyadah" ? targetText(t) : "Setoran ulang · tanpa minimal baris");
    const below = jenis === "ziyadah" && t && (total > 0 || nilai.value) && total < t.target;
    warn.replaceChildren(below ? el("span", { class: "warn" }, `⚠️ ${total} dari target ${t.target} baris`) : "");
    targetLine.classList.toggle("is-below", Boolean(below));
    chipSlot.replaceChildren(evalChip(server.eval) || "");
    const errs = [cur.error, ...prInputs.map((x) => x.tk.read().error)].filter(Boolean);
    hint.textContent = errs[0] || "";
  }
  refresh();

  return {
    targetNode,
    note: el("div", {}, note, hint),
    cells: [
      td("c-setoran", "Setoran", jenisSeg, rentang),
      td("c-jumlah", "Jumlah", jumlahWrap, warn),
      td("c-nilai", "Nilai", nilaiLabel, nilai),
      td("c-pr", "PR murajaah", prCell),
      td("c-nmur", "Nilai murajaah", nmur),
      td("c-prnext", "PR berikutnya", nextCell),
    ],
    /** Isi baris untuk PUT; {error} bila ada isian di luar batas. */
    collect() {
      const cur = tk.read();
      const prs = prInputs.map(({ p, tk: t }) => ({ p, r: t.read() }));
      const error = cur.error || prs.map((x) => x.r.error).find(Boolean);
      if (error) return { error };
      const num = (i) => (i.value.trim() === "" ? null : Number(i.value));
      return { body: {
        murid_id: row.murid_id, jenis,
        dari_surat: dariS.value ? Number(dariS.value) : null, dari_ayat: dariS.value ? num(dariA) : null,
        sampai_surat: sampaiS.value ? Number(sampaiS.value) : null, sampai_ayat: sampaiS.value ? num(sampaiA) : null,
        takaran: cur.takaran, nilai_setoran: nilai.value || null, nilai_murajaah: nmur.value || null,
        catatan: note.value.trim(),
        pr_setor: prs.map(({ p, r }) => ({ pr_id: p.pr_id, takaran: r.takaran })),
        pr_next: nextInputs.map((i) => i.value.trim()),
      } };
    },
    /** Data terbaru dari server (target, nilai efektif). Input tidak diganti agar ketikan tidak hilang. */
    update(next) {
      if (!next) return;
      server = next;
      row.setoran = next;
      refresh();
    },
  };
}

// --- halaman Murid: daftar & detail ------------------------------------------------------------------

const STATUS_LABEL = { H: "Hadir", S: "Sakit", I: "Izin", A: "Alpa" };

export function rentangText(x) {
  return formatRentang(x.dari_surat, x.dari_ayat, x.sampai_surat, x.sampai_ayat);
}

function shiftPeriod(p, delta) {
  let [y, m] = p.split("-").map(Number);
  m += delta;
  if (m < 1) { m = 12; y -= 1; }
  if (m > 12) { m = 1; y += 1; }
  return `${y}-${String(m).padStart(2, "0")}`;
}

/** ui = {view, SAME, go, errorBox, loading, emptyState, api, top, params, periodNow, icon} dari kelas.js. */
export function createMuridPage(ui) {
  const { view, SAME, go, errorBox, loading, emptyState, api, top, params, periodNow, icon } = ui;
  const link = (k, m, p) => `/murid?k=${encodeURIComponent(k)}${m ? `&m=${encodeURIComponent(m)}` : ""}${p ? `&p=${p}` : ""}`;

  async function pageList(kelas) {
    view(top("Kelas Saya", "/kelas"), loading("Memuat murid…"));
    try {
      const murid = await api(`/api/kelas/${encodeURIComponent(kelas)}/murid`);
      view(SAME, top("Kelas Saya", "/kelas"),
        el("div", { class: "page-head" }, el("h1", {}, `Murid ${kelas}`),
          el("p", {}, "Pilih murid untuk melihat setoran, nilai efektif, dan PR murajaah.")),
        murid.length
          ? el("section", { class: "card" }, el("ul", { class: "list" }, murid.map((m) => el("li", {},
            el("div", {}, el("div", { class: "when" }, m.nama),
              el("div", { class: "sub" }, [m.nis ? `NIS ${m.nis}` : null, `Level ${m.level}`].filter(Boolean).join(" · "))),
            el("button", { class: "btn btn-sm btn-ghost", onclick: () => go(link(kelas, m.murid_id)) },
              icon("file"), "Detail")))))
          : emptyState("Belum ada murid di kelas ini."));
    } catch (err) {
      view(SAME, top("Kelas Saya", "/kelas"), errorBox(err));
    }
  }

  function itemRow(x) {
    const tajwid = x.mode === "tajwid";
    const hadirSetoran = x.status === "H" && !tajwid;
    const isi = hadirSetoran && (x.nilai_setoran || x.baris || x.jenis === "ulang");
    const e = x.eval;
    const nilaiCell = !isi ? el("span", { class: "muted" }, "—")
      : x.jenis === "ulang" ? el("span", {}, x.nilai_setoran ? LABEL[x.nilai_setoran] : "—",
        el("span", { class: "muted small" }, " (masuk murajaah)"))
      : e ? el("span", {}, LABEL[e.nilai_guru], " → ", el("strong", {}, LABEL[e.nilai_efektif]))
      : el("span", { class: "muted" }, "nilai belum diisi");
    const mur = [
      ...x.pr_setor.map((p) => `PR${p.slot} ${p.isi}: ${p.jumlah}`),
      ...x.pr_tidak_disetor.map((p) => `PR${p.slot} ${p.isi}: tidak disetor`),
      x.nilai_murajaah ? `Nilai ${LABEL[x.nilai_murajaah]}` : null,
    ].filter(Boolean);
    return el("tr", { class: "mrow hist" + (hadirSetoran ? "" : " off") },
      td("c-name", "", el("div", { class: "nm" }, tanggalPendek(x.date)),
        el("div", { class: "sub" }, [x.session_name, tajwid ? "Tajwid & Tahsin" : null].filter(Boolean).join(" · "))),
      td("c-att", "Kehadiran", x.status ? el("span", { class: `pill ${x.status === "H" ? "pill-ok" : "pill-late"}` },
        STATUS_LABEL[x.status]) : el("span", { class: "muted" }, "—")),
      td("c-setoran", "Setoran", isi ? el("div", {}, el("div", {}, x.jenis === "ulang" ? "Setoran ulang" : "Ziyadah"),
        el("div", { class: "sub" }, x.rentang || "")) : el("span", { class: "muted" }, "—")),
      td("c-jumlah", "Jumlah", isi ? el("div", {}, x.jumlah,
        x.jenis === "ziyadah" && x.target ? el("div", { class: "sub" + (e && e.below_target ? " warn" : "") },
          `${e && e.below_target ? "⚠️ " : ""}${x.baris} / target ${x.target.target}`) : null) : el("span", { class: "muted" }, "—")),
      td("c-nilai", "Nilai guru → efektif", nilaiCell),
      td("c-alasan", "Alasan", e ? el("span", { class: "small" }, e.alasan) : el("span", { class: "muted" }, "—")),
      td("c-pr", "Murajaah", mur.length ? el("ul", { class: "mini" }, mur.map((t) => el("li", {}, t)))
        : el("span", { class: "muted" }, "—")),
      td("c-prnext", "PR berikutnya", x.pr_next.length
        ? el("ul", { class: "mini" }, x.pr_next.map((p) => el("li", {}, `PR${p.slot} ${p.isi}`)))
        : el("span", { class: "muted" }, "—")));
  }

  async function pageDetail(kelas, muridId, period) {
    view(top("Murid", link(kelas)), loading("Memuat setoran…"));
    let d;
    try {
      d = await api(`/api/kelas/${encodeURIComponent(kelas)}/murid/${encodeURIComponent(muridId)}/profil?period=${period}`);
    } catch (err) {
      view(SAME, top("Murid", link(kelas)), errorBox(err),
        el("button", { class: "btn", onclick: () => go(link(kelas)) }, "Kembali ke daftar murid"));
      return;
    }
    const nav = el("div", { class: "period-nav" },
      el("button", { class: "btn btn-sm btn-ghost", "aria-label": "Bulan sebelumnya",
        onclick: () => go(link(kelas, muridId, shiftPeriod(period, -1))) }, icon("back"), "Sebelumnya"),
      el("strong", {}, d.period_label),
      el("button", { class: "btn btn-sm btn-ghost", disabled: period >= periodNow(),
        onclick: () => go(link(kelas, muridId, shiftPeriod(period, 1))) }, "Berikutnya"));
    const rows = d.items;
    view(SAME, top("Murid", link(kelas)),
      el("div", { class: "page-head" }, el("h1", {}, d.murid.nama),
        el("p", {}, [`Kelas ${kelas}`, `Level ${d.murid.level}`, d.murid.nis ? `NIS ${d.murid.nis}` : null]
          .filter(Boolean).join(" · "))),
      nav,
      ...profilSections(d),
      el("h2", { class: "section-h" }, "Setoran bulan ini"),
      el("p", { class: "muted small" },
        "Nilai efektif dihitung otomatis dari baris & nilai guru: kurang dari minimal → Maqbul otomatis, "
        + "dikonversi bila setoran ziyadah berikutnya mencapai target dengan Jayyid/Mumtaz."),
      rows.length
        ? el("div", { class: "mwrap" }, el("table", { class: "mtable hist-table", role: "table" },
          el("thead", { role: "rowgroup" }, el("tr", { role: "row" },
            ["Tanggal", "Kehadiran", "Setoran", "Jumlah", "Nilai guru → efektif", "Alasan", "Murajaah", "PR berikutnya"]
              .map((h) => el("th", { role: "columnheader" }, h)))),
          el("tbody", { role: "rowgroup" }, rows.map(itemRow))))
        : emptyState("Belum ada pertemuan Tahfidz bulan ini."));
  }

  return async function pageMurid() {
    const p = params();
    const kelas = p.get("k");
    if (!kelas) { go("/kelas"); return; }
    const m = p.get("m");
    const period = /^\d{4}-\d{2}$/.test(p.get("p") || "") ? p.get("p") : periodNow();
    if (m) await pageDetail(kelas, m, period);
    else await pageList(kelas);
  };
}

export { LABEL as PREDIKAT_LABEL };
