// Kelas (tahap 1): ringkasan absensi murid per kelas, kelola murid, guru kelas, dan jadwal modul.
// Tahap 3: daftar ujian akhir bulan di drill-down kelas (rincian, buka kembali, batalkan).
// Tahap 5: tab Raport — status draft/final per kelas, PDF & ZIP, buka kembali raport final (alasan wajib).
import { api, download } from "../shared/api.js";
import { periode, periodNow, shiftPeriod, tanggal } from "../shared/format.js";
import { chip, profilSections, renderDashboard, renderLintas } from "../shared/dashboard.js";
import { mount, refresh } from "../app.js";
import { templateTab } from "./template.js";
import { act, alertBox, askReason, cardHead, confirmDialog, el, field, icon, input, loading, modal, select, table, toast, toastErr }
  from "../ui.js";

const TABS = [["ringkasan", "Ringkasan"], ["dashboard", "Dashboard"], ["raport", "Raport"], ["semester", "Raport semester"],
  ["murid", "Murid"],
  ["guru", "Guru & jadwal"], ["template", "Template"]];
const MODUL = { tahfidz: "Tahfidz", template: "Modul umum" };
const STATUS = [["H", "Hadir"], ["S", "Sakit"], ["I", "Izin"], ["A", "Alpa"]];
const PRED = { mumtaz: "Mumtaz", jayyid: "Jayyid", maqbul: "Maqbul", rasib: "Rasib" };
const PRED_PILL = { mumtaz: "pill-ok", jayyid: "pill-ok", maqbul: "pill-late", rasib: "pill-err" };
const UJIAN_STATUS = { final: ["pill-ok", "Selesai"], berjalan: ["pill-info", "Berjalan"], dibatalkan: ["pill-idle", "Dibatalkan"] };
const angka = (v) => (v === null || v === undefined ? "–" : Number(v).toFixed(2).replace(".", ","));

function query() {
  const p = new URLSearchParams(location.hash.split("?")[1] || "");
  return {
    tab: TABS.some(([k]) => k === p.get("t")) ? p.get("t") : "ringkasan",
    period: /^\d{4}-\d{2}$/.test(p.get("p") || "") ? p.get("p") : periodNow(),
    kelas: p.get("k") || "",
    murid: p.get("m") || "",
    all: p.get("all") === "1",
    sem: p.get("s") || "",
  };
}

function to(patch) {
  const q = { ...query(), ...patch };
  if (!("murid" in patch)) q.murid = ""; // pindah kelas/bulan/tab menutup detail murid
  const p = new URLSearchParams({ t: q.tab, p: q.period });
  if (q.kelas) p.set("k", q.kelas);
  if (q.murid && q.tab === "dashboard") p.set("m", q.murid);
  if (q.all) p.set("all", "1");
  if (q.sem && q.tab === "semester") p.set("s", q.sem);
  location.hash = `#/kelas?${p}`;
}

const pct = (v) => (v === null || v === undefined ? "–" : `${String(v).replace(".", ",")}%`);

function periodNav(period) {
  const picker = input({ type: "month", value: period, max: periodNow(), "aria-label": "Pilih bulan" });
  picker.addEventListener("change", () => { if (picker.value) to({ period: picker.value, murid: query().murid }); });
  return el("div", { class: "period-nav" },
    el("button", { class: "pn-btn", type: "button", "aria-label": "Bulan sebelumnya", onclick: () => to({ period: shiftPeriod(period, -1), murid: query().murid }) }, icon("back")),
    el("label", { class: "pn-label" }, el("span", {}, periode(period)), picker),
    el("button", { class: "pn-btn", type: "button", "aria-label": "Bulan berikutnya", disabled: period >= periodNow(),
      onclick: () => to({ period: shiftPeriod(period, 1), murid: query().murid }) }, icon("next")));
}

function tabs(active) {
  return el("div", { class: "tabs", role: "tablist" }, TABS.map(([k, label]) =>
    el("button", { class: "btn", role: "tab", "aria-selected": String(active === k), onclick: () => to({ tab: k }) }, label)));
}

// --- aksi murid ----------------------------------------------------------------------------

function kelasOptions(kelas, value) {
  return select(kelas.map((k) => [k.name, k.name]), value);
}

async function addMurid(kelasList, defaultKelas) {
  const nama = input({ maxlength: "100" });
  const nis = input({ maxlength: "32", inputmode: "numeric" });
  const kelas = kelasOptions(kelasList, defaultKelas || kelasList[0]?.name);
  const level = input({ type: "number", min: "1", max: "15", value: "1" });
  const body = await modal({
    title: "Tambah murid",
    build: (b) => b.append(field("Nama murid", nama), field("NIS (opsional)", nis), field("Kelas", kelas),
      field("Level tahfidz", level, "1–15. Murid baru biasanya level 1.")),
    collect: () => {
      if (!nama.value.trim()) throw new Error("Nama murid wajib diisi.");
      const lv = Number(level.value);
      if (!Number.isInteger(lv) || lv < 1 || lv > 15) throw new Error("Level harus 1–15.");
      return { nama: nama.value.trim(), nis: nis.value.trim(), kelas: kelas.value, level: lv };
    },
  });
  if (!body) return;
  try {
    await api("/api/admin/murid", { method: "POST", body });
    toast("Murid ditambahkan.");
    refresh();
  } catch (err) { toastErr(err); }
}

async function editMurid(m, kelasList) {
  const nama = input({ value: m.nama, maxlength: "100" });
  const nis = input({ value: m.nis, maxlength: "32" });
  const kelas = kelasOptions(kelasList, m.kelas);
  const body = await modal({
    title: `Ubah murid — ${m.nama}`,
    build: (b) => b.append(field("Nama murid", nama), field("NIS", nis),
      field("Kelas", kelas, "Pindah kelas: riwayat absensi lama tetap di kelas sebelumnya.")),
    collect: () => {
      if (!nama.value.trim()) throw new Error("Nama murid wajib diisi.");
      return { nama: nama.value.trim(), nis: nis.value.trim(), kelas: kelas.value };
    },
  });
  if (!body) return;
  try {
    await api(`/api/admin/murid/${m.murid_id}`, { method: "PATCH", body });
    toast("Data murid diperbarui.");
    refresh();
  } catch (err) { toastErr(err); }
}

async function setLevel(m) {
  const level = input({ type: "number", min: "1", max: "15", value: String(m.level) });
  const reason = el("textarea", { maxlength: "500", required: true });
  const body = await modal({
    title: `Ubah level — ${m.nama}`, okText: "Simpan level", danger: true,
    build: (b) => b.append(
      el("p", { class: "muted small" }, "Level naik otomatis lewat ujian akhir bulan. Ubah manual hanya untuk koreksi atau murid pindahan; tercatat di log."),
      field("Level baru (1–15)", level), field("Alasan (wajib)", reason)),
    collect: () => {
      const lv = Number(level.value);
      if (!Number.isInteger(lv) || lv < 1 || lv > 15) throw new Error("Level harus 1–15.");
      if (!reason.value.trim()) throw new Error("Alasan wajib diisi.");
      return { level: lv, reason: reason.value.trim() };
    },
  });
  if (!body) return;
  try {
    await api(`/api/admin/murid/${m.murid_id}/level`, { method: "POST", body });
    toast("Level diperbarui.");
    refresh();
  } catch (err) { toastErr(err); }
}

async function toggleMurid(m) {
  const on = !m.active;
  const ok = await confirmDialog(on ? "Aktifkan murid?" : "Nonaktifkan murid?",
    on ? `${m.nama} muncul lagi di daftar absensi kelas ${m.kelas}.`
      : `${m.nama} tidak muncul lagi di daftar absensi. Riwayat absensinya tetap tersimpan.`,
    on ? "Aktifkan" : "Nonaktifkan", !on);
  if (!ok) return;
  try {
    await api(`/api/admin/murid/${m.murid_id}`, { method: "PATCH", body: { active: on } });
    toast(on ? "Murid diaktifkan." : "Murid dinonaktifkan.");
    refresh();
  } catch (err) { toastErr(err); }
}

// --- aksi guru kelas & jadwal ---------------------------------------------------------------

async function setGuru(k, gurus) {
  const sel = select([["", "— Belum ada guru kelas —"], ...gurus.map((g) => [g.user_id, g.name])], k.guru?.user_id || "");
  const body = await modal({
    title: `Guru kelas — ${k.name}`,
    build: (b) => b.append(
      el("p", { class: "muted small" }, "Satu kelas punya satu guru kelas. Satu guru boleh memegang beberapa kelas. "
        + "Hanya guru kelas yang bisa mengisi absensi murid kelas ini."),
      field("Guru kelas", sel)),
    collect: () => ({ user_id: sel.value || null }),
  });
  if (!body) return;
  try {
    await api(`/api/admin/kelas/${encodeURIComponent(k.name)}/guru`, { method: "PUT", body });
    toast("Guru kelas disimpan.");
    refresh();
  } catch (err) { toastErr(err); }
}

async function setJadwal(k, defs) {
  const cur = new Map(k.jadwal.map((j) => [j.code, j]));
  let tpls = [];
  try { tpls = await api("/api/admin/template"); } catch (err) { toastErr(err); return; }
  const rows = defs.map((d) => {
    const j = cur.get(d.code);
    const modul = select([["", "Tidak ada kelas"], ["tahfidz", "Tahfidz"], ["template", "Modul umum"]], j && j.active ? j.modul : "",
      { "aria-label": `Modul ${d.name}` });
    // Template aktif + template yang sudah terpasang (walau nonaktif, agar pilihan lama tidak hilang diam-diam).
    const opts = [["", "— absensi saja (tanpa template) —"], ...tpls.filter((t) => t.active || t.template_id === j?.template_id)
      .map((t) => [t.template_id, t.active ? t.nama : `${t.nama} (nonaktif)`])];
    const tpl = select(opts, j?.template_id || "", { "aria-label": `Template ${d.name}` });
    const tplField = field("Template", tpl);
    const sync = () => { tplField.hidden = modul.value !== "template"; };
    modul.addEventListener("change", sync);
    sync();
    return { d, j, modul, tpl, node: el("div", { class: "tpl-jadwal" }, field(`${d.name} (${d.start_hhmm}–${d.end_hhmm})`, modul), tplField) };
  });
  const body = await modal({
    title: `Jadwal modul — ${k.name}`,
    build: (b) => b.append(
      el("p", { class: "muted small" }, "Tentukan modul untuk tiap sesi. Guru kelas hanya bisa membuka pertemuan pada sesi yang punya modul. "
        + "Modul umum memakai template kolom isian (atur di tab Template)."),
      ...rows.map((r) => r.node)),
    collect: () => rows.map((r) => ({ code: r.d.code, modul: r.modul.value, template_id: r.modul.value === "template" ? r.tpl.value : "" })),
  });
  if (!body) return;
  try {
    for (const { code, modul, template_id } of body) {
      const j = cur.get(code);
      if (modul === "" && (!j || !j.active)) continue;
      if (modul !== "" && j && j.active && j.modul === modul && (modul !== "template" || (j.template_id || "") === template_id)) continue;
      const payload = modul === "" ? { modul: j.modul, active: false, ...(j.template_id ? { template_id: j.template_id } : {}) }
        : { modul, active: true, ...(modul === "template" ? { template_id: template_id || null } : {}) };
      await api(`/api/admin/kelas/${encodeURIComponent(k.name)}/jadwal/${code}`, { method: "PUT", body: payload });
    }
    toast("Jadwal modul disimpan.");
    refresh();
  } catch (err) { toastErr(err); }
}

// --- koreksi absensi pertemuan ---------------------------------------------------------------

async function koreksi(kelas, p) {
  let v;
  try {
    v = await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/pertemuan/${p.date}/${p.code}`);
  } catch (err) { toastErr(err); return; }
  const sels = v.murid.map((m) => [m, select([["", "— belum diabsen —"], ...STATUS.map(([k, l]) => [k, `${k} · ${l}`])], m.status || "")]);
  const reason = el("textarea", { maxlength: "500", required: true });
  const body = await modal({
    title: `Koreksi absensi — ${kelas}`, okText: "Simpan koreksi", danger: true,
    build: (b) => b.append(
      el("p", { class: "muted small" }, `${p.session_name} · ${tanggal(p.date, true)}. Perubahan tercatat di log beserta alasannya.`),
      el("div", { class: "koreksi-list" }, sels.map(([m, s]) => el("div", { class: "koreksi-row" },
        el("span", {}, m.nama, m.active ? null : el("span", { class: "muted small" }, " (nonaktif)")), s))),
      field("Alasan koreksi (wajib)", reason)),
    collect: () => {
      if (!reason.value.trim()) throw new Error("Alasan wajib diisi.");
      const absensi = sels.filter(([m, s]) => s.value && s.value !== (m.status || ""))
        .map(([m, s]) => ({ murid_id: m.murid_id, status: s.value, catatan: m.catatan || "" }));
      if (!absensi.length) throw new Error("Belum ada perubahan.");
      return { absensi, reason: reason.value.trim() };
    },
  });
  if (!body) return;
  try {
    await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/pertemuan/${p.date}/${p.code}`, { method: "PUT", body });
    toast("Koreksi disimpan.");
    refresh();
  } catch (err) { toastErr(err); }
}

// --- ujian akhir bulan (tahap 3) ----------------------------------------------------------------

async function rincianUjian(kelas, u) {
  let d;
  try {
    d = await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/ujian/${u.ujian_id}`);
  } catch (err) { toastErr(err); return; }
  const r = d.hasil;
  await modal({
    title: `Ujian ${d.murid.nama} — ${d.period_label}`, okText: "Tutup",
    build: (b) => b.append(
      el("p", { class: "muted small" }, `${tanggal(d.date)} · guru ${d.guru_name || "–"} · ${d.jumlah_soal} soal × ${angka(r?.bobot)} poin · `
        + `${UJIAN_STATUS[d.status][1]}`),
      el("p", {}, el("strong", {}, `Nilai ${angka(d.status === "final" ? d.nilai : r?.nilai)}`),
        d.predikat ? el("span", { class: `pill ${PRED_PILL[d.predikat]}` }, PRED[d.predikat]) : null,
        d.status === "dibatalkan" ? el("span", { class: "muted small" }, " (ujian ini tidak dipakai)") : null),
      table([
        { label: "Soal", render: (s) => `${s.nomor}. ${d.soal[s.nomor - 1]?.label || ""}` },
        { label: "Salah", class: "center", render: (s) => s.salah },
        { label: "Dikasih tahu", class: "center", render: (s) => (s.hancur ? el("span", { class: "pill pill-err" }, "Hancur 3/3") : `${s.tahu}/3`) },
        { label: "Potongan", class: "center", render: (s) => `−${angka(s.potongan)}` },
        { label: "Sisa", class: "center", render: (s) => angka(s.sisa) },
      ], r?.soal || [], { empty: "Belum ada soal." })),
  });
}

async function ubahUjian(kelas, u, kind) {
  const reopen = kind === "reopen";
  const reason = await askReason(reopen ? `Buka kembali ujian ${u.nama}?` : `Batalkan ujian ${u.nama}?`,
    reopen ? "Ujian ini jadi berstatus dibatalkan (tetap tersimpan) dan guru dapat mengujinya ulang. Tercatat di log."
      : "Ujian yang sedang berjalan dibatalkan dan tidak dihitung. Tercatat di log.",
    reopen ? "Buka kembali" : "Batalkan ujian");
  if (!reason) return;
  try {
    await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/ujian/${u.ujian_id}/${kind}`, { method: "POST", body: { reason } });
    toast(reopen ? "Ujian dibuka kembali. Guru dapat mengujinya ulang." : "Ujian dibatalkan.");
    refresh();
  } catch (err) { toastErr(err); }
}

function ujianCard(d) {
  const belum = d.murid.filter((m) => m.status === "belum").map((m) => m.nama);
  return el("section", { class: "card" },
    cardHead(`Ujian akhir bulan — ${d.kelas}`, `${d.period_label} · Selesai ${d.counts.final}/${d.counts.murid} murid`
      + `${d.counts.berjalan ? ` · ${d.counts.berjalan} sedang berjalan` : ""}. Murid hanya punya satu ujian selesai per bulan; `
      + "mengulang berarti membuka kembali ujian lama (tetap tersimpan sebagai dibatalkan)."),
    !d.tahfidz ? alertBox("warn", "Kelas ini belum memakai modul Tahfidz di jadwal, jadi guru belum bisa menguji.") : null,
    table([
      { label: "Murid", render: (u) => u.nama },
      { label: "Tanggal", class: "nowrap", render: (u) => tanggal(u.date) },
      { label: "Soal", class: "center", render: (u) => u.jumlah_soal },
      { label: "Nilai", class: "center", render: (u) => angka(u.nilai) },
      { label: "Predikat", render: (u) => (u.predikat ? el("span", { class: `pill ${PRED_PILL[u.predikat]}` }, PRED[u.predikat]) : "–") },
      { label: "Status", render: (u) => el("span", { class: `pill ${UJIAN_STATUS[u.status][0]}` }, UJIAN_STATUS[u.status][1]) },
      { label: "Aksi", class: "actions", render: (u) => el("div", { class: "btns row-actions" },
        act("file", "Rincian", { size: "sm", onclick: () => rincianUjian(d.kelas, u) }),
        u.status === "final" ? act("unlock", "Buka kembali", { size: "sm", variant: "danger", onclick: () => ubahUjian(d.kelas, u, "reopen") }) : null,
        u.status === "berjalan" ? act("ban", "Batalkan", { size: "sm", variant: "danger", onclick: () => ubahUjian(d.kelas, u, "cancel") }) : null) },
    ], d.ujian, { empty: "Belum ada ujian pada bulan ini." }),
    belum.length ? el("p", { class: "muted small gap-top" }, `Belum ujian: ${belum.join(", ")}.`) : null);
}

// --- tab Ringkasan ---------------------------------------------------------------------------

function todayPill(t) {
  if (t.missing) return el("span", { class: "pill pill-err" }, "Belum diisi");
  if (t.partial) return el("span", { class: "pill pill-late" }, `${t.filled}/${t.total} terisi`);
  if (t.filled && t.filled >= t.total) return el("span", { class: "pill pill-ok" }, `${t.filled}/${t.total} terisi`);
  return el("span", { class: "pill pill-idle" }, t.due ? "Belum diisi" : "Menunggu");
}

function kelasCard(k, selected) {
  const a = k.absensi;
  return el("article", { class: "card kcard" + (selected ? " selected" : "") },
    el("div", { class: "kcard-head" },
      el("div", {}, el("h3", {}, k.name),
        el("p", { class: "muted small" }, k.guru ? `Guru kelas: ${k.guru.name}` : "Belum ada guru kelas")),
      el("span", { class: "pill pill-info" }, `${k.murid_count} murid`)),
    el("div", { class: "kcard-stats" },
      el("div", {}, el("div", { class: "k" }, "Kehadiran murid"), el("div", { class: "v" }, pct(a.hadir_pct))),
      el("div", {}, el("div", { class: "k" }, "Pertemuan"), el("div", { class: "v" }, String(k.pertemuan_count)))),
    el("p", { class: "muted small" }, `H ${a.H} · S ${a.S} · I ${a.I} · A ${a.A}`),
    k.tahfidz ? tahfidzStats(k.tahfidz) : null,
    k.umum ? umumStats(k.umum) : null,
    k.today.length
      ? el("ul", { class: "kcard-today" }, k.today.map((t) => el("li", {},
        el("span", {}, `Hari ini · ${t.name} · ${MODUL[t.modul] || t.modul}`), todayPill(t))))
      : null,
    k.issues.length ? el("div", { class: "kcard-issues" }, k.issues.map((i) => el("span", { class: "pill pill-late" }, i))) : null,
    el("div", { class: "btns" },
      act("arrow", "Lihat absensi", { size: "sm", variant: selected ? "primary" : "soft", onclick: () => to({ kelas: k.name }) }),
      k.tahfidz || k.umum ? act("chart", "Dashboard", { size: "sm", variant: "primary", onclick: () => to({ tab: "dashboard", kelas: k.name }) }) : null));
}

function umumStats(u) {
  return el("ul", { class: "kcard-umum" },
    el("li", {}, el("span", {}, "Modul umum bulan ini"), el("span", {}, `${u.pertemuan} pertemuan`)),
    el("li", {}, el("span", {}, "Kehadiran"), el("span", {}, pct(u.hadir_pct))),
    u.kolom.map((k) => el("li", {}, el("span", {}, `Rata-rata ${k.label}`),
      el("span", {}, k.rata.nilai === null ? "–" : [angka(k.rata.nilai), " ", chip(k.rata.predikat)]))));
}

function tahfidzStats(t) {
  const row = (label, n) => el("li", {}, el("span", {}, label),
    el("span", {}, n.nilai === null ? "–" : [angka(n.nilai), " ", chip(n.predikat)]));
  return el("ul", { class: "kcard-tahfidz" },
    row("Rata-rata ziyadah", t.ziyadah), row("Rata-rata murajaah", t.murajaah),
    el("li", {}, el("span", {}, "Ujian selesai"), el("span", {}, `${t.ujian_selesai}/${t.ujian_total}`)),
    el("li", {}, el("span", {}, "Siap naik level"), el("span", {}, String(t.siap_naik))));
}

async function ringkasan(q) {
  const ov = await api(`/api/admin/kelas/overview?period=${q.period}`, { cache: true });
  const missing = ov.kelas.flatMap((k) => k.today.filter((t) => t.missing).map((t) => `${k.name} (${t.name})`));
  const nodes = [
    el("div", { class: "toolbar" }, periodNav(q.period)),
    missing.length ? alertBox("warn", `Pertemuan hari ini belum diisi: ${missing.join(", ")}.`) : null,
    ov.kelas.length
      ? el("div", { class: "grid grid-3" }, ov.kelas.map((k) => kelasCard(k, k.name === q.kelas)))
      : alertBox("warn", "Belum ada kelas aktif. Tambahkan kelas di Pengaturan."),
    ov.lintas.kelas_tahfidz.length
      ? el("section", { class: "card" },
        cardHead("Peringkat lintas kelas Tahfidz", `${periode(q.period)} · hanya membandingkan kelas Tahfidz (${ov.lintas.kelas_tahfidz.join(", ")}); `
          + "10 teratas per papan. Kelas non-Tahfidz tidak dibandingkan."),
        ov.lintas.sementara ? alertBox("warn", "Belum ada murid yang ujian bulan ini — overall memakai skor sementara (45% ziyadah + 45% murajaah + 10% kehadiran).") : null,
        renderLintas(ov.lintas))
      : null,
  ];
  if (q.kelas && ov.kelas.some((k) => k.name === q.kelas)) {
    const [d, uj] = await Promise.all([
      api(`/api/admin/kelas/${encodeURIComponent(q.kelas)}/absensi?period=${q.period}`, { cache: true }),
      api(`/api/admin/kelas/${encodeURIComponent(q.kelas)}/ujian?period=${q.period}`)]);
    const t = d.totals;
    nodes.push(
      el("section", { class: "card" },
        cardHead(`Absensi murid — ${d.kelas}`, `${d.period_label} · Kehadiran ${pct(t.hadir_pct)} (H ${t.H} · S ${t.S} · I ${t.I} · A ${t.A}). `
          + "Persen hadir = H ÷ (H+I+A); sakit tidak dihitung."),
        el("h3", {}, "Per pertemuan"),
        table([
          { label: "Tanggal", class: "nowrap", render: (p) => tanggal(p.date) },
          { label: "Sesi", render: (p) => `${p.session_name} · ${MODUL[p.modul] || p.modul}` },
          { label: "Guru", render: (p) => p.guru_name || "–" },
          { label: "H", class: "center", render: (p) => p.H },
          { label: "S", class: "center", render: (p) => p.S },
          { label: "I", class: "center", render: (p) => p.I },
          { label: "A", class: "center", render: (p) => p.A },
          { label: "Terisi", class: "center", render: (p) => el("span", { class: "pill " + (p.filled >= p.total && p.total ? "pill-ok" : "pill-late") },
            `${p.filled}/${p.total}`) },
          { label: "Aksi", class: "actions", render: (p) => act("edit", "Koreksi", { size: "sm", onclick: () => koreksi(d.kelas, p) }) },
        ], d.pertemuan, { empty: "Belum ada pertemuan pada bulan ini." }),
        el("h3", { class: "gap-top" }, "Per murid"),
        table([
          { label: "Murid", render: (m) => m.nama },
          { label: "Level", class: "center", render: (m) => m.level },
          { label: "H", class: "center", render: (m) => m.H },
          { label: "S", class: "center", render: (m) => m.S },
          { label: "I", class: "center", render: (m) => m.I },
          { label: "A", class: "center", render: (m) => m.A },
          { label: "Kehadiran", class: "center", render: (m) => pct(m.hadir_pct) },
        ], d.murid, { empty: "Belum ada absensi murid pada bulan ini." })),
      ujianCard(uj));
  }
  return nodes;
}

// --- tab Dashboard (mode baca; tampilan sama dengan guru) -----------------------------------------

const LABEL_H = { H: "Hadir", S: "Sakit", I: "Izin", A: "Alpa" };

async function profilMurid(q) {
  const kk = encodeURIComponent(q.kelas);
  const p = await api(`/api/admin/kelas/${kk}/murid/${encodeURIComponent(q.murid)}/profil?period=${q.period}`);
  return [
    el("div", { class: "toolbar" },
      act("back", `Dashboard ${q.kelas}`, { onclick: () => to({ murid: "" }) }), el("div", { class: "grow" }), periodNav(q.period)),
    el("div", { class: "page-head" }, el("div", {}, el("h2", {}, p.murid.nama),
      el("p", { class: "muted" }, [`Kelas ${p.kelas}`, `Level ${p.murid.level}`, p.murid.nis ? `NIS ${p.murid.nis}` : null, p.period_label]
        .filter(Boolean).join(" · ")))),
    el("div", { class: "dash" }, ...profilSections(p)),
    el("section", { class: "card" },
      cardHead("Setoran bulan ini", "Nilai guru → nilai efektif beserta alasannya (koreksi data lewat tab Ringkasan)."),
      table([
        { label: "Tanggal", class: "nowrap", render: (x) => tanggal(x.date) },
        { label: "Sesi", render: (x) => `${x.session_name}${x.mode === "tajwid" ? " · Tajwid & Tahsin" : ""}` },
        { label: "Hadir", class: "center", render: (x) => (x.status ? LABEL_H[x.status] : "–") },
        { label: "Setoran", render: (x) => (x.baris || x.nilai_setoran ? `${x.jenis === "ulang" ? "Ulang" : "Ziyadah"} · ${x.rentang || "–"}` : "–") },
        { label: "Jumlah", render: (x) => (x.baris ? `${x.jumlah}${x.jenis === "ziyadah" && x.target ? ` / target ${x.target.target}` : ""}` : "–") },
        { label: "Nilai guru → efektif", render: (x) => (x.eval ? `${PRED[x.eval.nilai_guru]} → ${PRED[x.eval.nilai_efektif]}`
          : x.nilai_setoran ? PRED[x.nilai_setoran] : "–") },
        { label: "Alasan", render: (x) => (x.eval ? x.eval.alasan : "") },
        { label: "Murajaah", render: (x) => [...x.pr_setor.map((r) => `PR${r.slot}: ${r.jumlah}`), x.nilai_murajaah ? `Nilai ${PRED[x.nilai_murajaah]}` : null]
          .filter(Boolean).join(" · ") || "–" },
      ], p.items, { empty: "Belum ada pertemuan Tahfidz bulan ini." })),
  ];
}

async function dashboardTab(q) {
  const ov = await api(`/api/admin/kelas/overview?period=${q.period}`, { cache: true });
  const tahfidz = ov.kelas.filter((k) => k.tahfidz || k.umum);
  if (!tahfidz.length) return [alertBox("warn", "Belum ada kelas dengan modul Tahfidz atau modul umum. Atur di tab Guru & jadwal.")];
  const kelas = tahfidz.some((k) => k.name === q.kelas) ? q.kelas : tahfidz[0].name;
  if (q.murid && ov.kelas.find((k) => k.name === kelas)?.tahfidz) return profilMurid({ ...q, kelas });
  const sel = select(tahfidz.map((k) => [k.name, k.name]), kelas, { "aria-label": "Pilih kelas" });
  sel.addEventListener("change", () => to({ tab: "dashboard", kelas: sel.value }));
  const d = await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/dashboard?period=${q.period}`);
  const g = ov.kelas.find((k) => k.name === kelas)?.guru;
  return [
    el("div", { class: "toolbar" }, field("Kelas", sel), el("div", { class: "grow" }), periodNav(q.period)),
    el("p", { class: "muted small" }, `${g ? `Guru kelas: ${g.name}. ` : ""}Mode baca — koreksi data lewat tab Ringkasan (alasan wajib, tercatat di log).`),
    renderDashboard(d, { onMurid: (id) => to({ tab: "dashboard", kelas, murid: id }) }),
  ];
}

// --- tab Raport (tahap 5) ----------------------------------------------------------------------

const RAPORT_STATUS = { final: ["pill-ok", "Final"], sebagian: ["pill-late", "Sebagian final"], draft: ["pill-idle", "Draft"] };
const safeName = (s) => s.replace(/[^\w-]+/g, "-");

async function unduh(path, filename, btn) {
  btn.disabled = true;
  try { await download(path, filename); } catch (err) { toastErr(err); }
  btn.disabled = false;
}

async function bukaRaport(kelas, period, list) {
  const one = list.length === 1;
  const reason = await askReason(one ? `Buka kembali raport ${list[0].nama}?` : `Buka kembali ${list.length} raport ${kelas}?`,
    `Raport ${periode(period)} kembali menjadi draft dan data bulan itu bisa diubah lagi. Kenaikan level dari raport ini `
    + "dibatalkan, kecuali level murid sudah diubah manual sesudahnya. Guru kelas perlu memfinalisasi ulang. Tercatat di log.",
    "Buka kembali");
  if (!reason) return;
  try {
    const r = await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/raport/${period}/reopen`,
      { method: "POST", body: { reason, murid_ids: list.map((m) => m.murid_id) } });
    toast(`${r.draft.length} raport dibuka kembali.`
      + (r.level_tidak_dikembalikan.length ? ` ${r.level_tidak_dikembalikan.length} level tidak dikembalikan (sudah diubah manual).` : ""));
    refresh();
  } catch (err) { toastErr(err); }
}

function nilaiCell(n) {
  return n && n.nilai !== null && n.nilai !== undefined ? el("span", {}, angka(n.nilai), " ", chip(n.predikat)) : "–";
}

function umumNilai(x) {
  const h = x.kehadiran;
  return el("dl", { class: "rp-nilai3" },
    x.nilai.flatMap((k) => [el("dt", {}, k.label), el("dd", {}, nilaiCell(k))]),
    el("dt", {}, "Hadir"), el("dd", {}, `H${h.H} S${h.S} I${h.I} A${h.A}`));
}

async function raportTab(q) {
  const st = await api(`/api/admin/raport?period=${q.period}`, { cache: true });
  const nav = el("div", { class: "toolbar" }, el("p", { class: "muted small grow" },
    "Finalisasi dilakukan guru kelas di aplikasi guru. Raport final membekukan nilai, menaikkan level yang memenuhi syarat, "
    + "dan mengunci data bulan itu (termasuk untuk admin) sampai dibuka kembali."), periodNav(q.period));
  if (!st.kelas.length) return [nav, alertBox("warn", "Belum ada kelas dengan modul Tahfidz atau modul umum. Atur di tab Guru & jadwal.")];
  const kelas = st.kelas.some((k) => k.kelas === q.kelas) ? q.kelas : st.kelas[0].kelas;
  const ringkas = table([
    { label: "Kelas", render: (k) => k.kelas },
    { label: "Guru kelas", render: (k) => k.guru || "–" },
    { label: "Murid", class: "center", render: (k) => k.murid },
    { label: "Final", class: "center", render: (k) => k.final },
    { label: "Draft", class: "center", render: (k) => k.draft },
    { label: "Naik level", class: "center", render: (k) => k.naik },
    { label: "Status", render: (k) => el("span", { class: `pill ${RAPORT_STATUS[k.status][0]}` }, RAPORT_STATUS[k.status][1]) },
    { label: "Aksi", class: "actions", render: (k) => el("div", { class: "btns row-actions" },
      act("users", "Rincian", { size: "sm", variant: k.kelas === kelas ? "primary" : undefined, onclick: () => to({ kelas: k.kelas }) })) },
  ], st.kelas, { rowClass: (k) => (k.kelas === kelas ? "selected" : null) });

  let d;
  try {
    d = await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/raport?period=${q.period}`);
  } catch (err) {
    return [nav, el("section", { class: "card" }, ringkas), alertBox("err", err.message || "Gagal memuat raport.")];
  }
  const base = `/api/admin/kelas/${encodeURIComponent(kelas)}/raport/${q.period}`;
  const finals = d.murid.filter((m) => m.status === "final" && !m.later_final);
  const zipBtn = act("download", "ZIP sekelas", { size: "sm", onclick: () => unduh(`${base}/zip`, `raport-${q.period}-${kelas}.zip`, zipBtn) });
  zipBtn.disabled = !d.murid.length;
  const pdfBtn = act("download", "PDF semua murid", { size: "sm", onclick: () => unduh(`${base}/pdf`, `raport-${q.period}-${kelas}-semua.pdf`, pdfBtn) });
  pdfBtn.disabled = !d.murid.length;
  const detail = el("section", { class: "card" },
    cardHead(`Raport ${kelas} — ${d.period_label}`,
      `Guru kelas: ${d.guru || "–"} · Final ${d.counts.final}/${d.counts.total} · Draft ${d.counts.draft}`
      + (d.counts.akan_naik ? ` · ${d.counts.akan_naik} draft memenuhi syarat naik` : ""),
      pdfBtn, zipBtn,
      finals.length > 1 ? act("unlock", `Buka kembali semua (${finals.length})`, { size: "sm", variant: "danger",
        onclick: () => bukaRaport(kelas, q.period, finals) }) : null),
    d.bulan_berjalan ? alertBox("warn", `${d.period_label} masih berjalan; nilai draft masih bisa berubah.`) : null,
    table([
      { label: "Murid", render: (m) => el("div", {}, m.nama,
        m.aktif ? null : el("div", { class: "muted small" }, "Sudah pindah/nonaktif")) },
      { label: "Level", class: "nowrap", render: (m) => m.data.jenis === "umum" ? el("span", { class: "muted" }, "–")
        : el("span", {}, `${m.level_awal} → ${m.level_akhir}`,
          m.naik ? el("span", { class: "pill pill-ok rp-naik" }, m.status === "final" ? "Naik" : "Akan naik") : null) },
      { label: "Nilai", render: (m) => m.data.jenis === "umum" ? umumNilai(m.data) : el("dl", { class: "rp-nilai3" },
        el("dt", {}, "Ujian"), el("dd", {}, m.data.ujian ? nilaiCell(m.data.ujian) : el("span", { class: "muted" }, "Belum ujian")),
        el("dt", {}, "Ziyadah"), el("dd", {}, nilaiCell(m.data.ziyadah)),
        el("dt", {}, "Murajaah"), el("dd", {}, nilaiCell(m.data.murajaah))) },
      { label: "Status", render: (m) => el("div", {},
        el("span", { class: `pill ${m.status === "final" ? "pill-ok" : "pill-idle"}` }, m.status === "final" ? "Final" : "Draft"),
        m.status === "final" && m.finalized_by ? el("div", { class: "muted small" }, `oleh ${m.finalized_by}`) : null,
        m.later_final ? el("div", { class: "muted small" }, `${periode(m.later_final)} sudah final`) : null) },
      { label: "Aksi", class: "actions", render: (m) => {
        const pdf = act("download", "PDF", { size: "sm",
          onclick: () => unduh(`${base}/${encodeURIComponent(m.murid_id)}/pdf`, `raport-${q.period}-${safeName(m.nama)}.pdf`, pdf) });
        return el("div", { class: "btns row-actions" }, pdf,
          m.status === "final" ? act("unlock", "Buka kembali", { size: "sm", variant: "danger", disabled: Boolean(m.later_final),
            onclick: () => bukaRaport(kelas, q.period, [m]) }) : null);
      } },
    ], d.murid, { empty: "Belum ada murid di kelas ini." }));
  return [nav, el("section", { class: "card" }, cardHead("Status raport per kelas", d.period_label), ringkas), detail];
}

// --- tab Raport semester (K76+) -------------------------------------------------------------

function semesterForm(s) {
  const nama = input({ value: s?.nama || "", maxlength: "80", placeholder: "mis. Semester Ganjil 2026/2027", required: true });
  const dari = input({ type: "date", value: s?.dari || "", required: true });
  const sampai = input({ type: "date", value: s?.sampai || "", required: true });
  const aktif = el("input", { type: "checkbox", checked: s ? s.active : true });
  return modal({
    title: s ? `Ubah ${s.nama}` : "Tambah semester", okText: "Simpan",
    build: (b) => b.append(field("Nama semester", nama),
      el("div", { class: "inline" }, field("Mulai", dari), field("Selesai", sampai)),
      s ? el("label", { class: "check" }, aktif, " Aktif (tampil di aplikasi guru)") : null,
      el("p", { class: "muted small" }, "Raport semester merangkum raport bulanan per bulan penuh: semua bulan yang tersentuh "
        + "rentang tanggal ini ikut. Satu bulan hanya boleh masuk satu semester aktif.")),
    collect: () => {
      if (!nama.value.trim() || !dari.value || !sampai.value) throw new Error("Nama, tanggal mulai, dan tanggal selesai wajib diisi.");
      if (sampai.value < dari.value) throw new Error("Tanggal selesai harus sesudah tanggal mulai.");
      return { nama: nama.value.trim(), dari: dari.value, sampai: sampai.value, active: aktif.checked };
    },
  });
}

async function simpanSemester(s) {
  const body = await semesterForm(s);
  if (!body) return;
  try {
    await api(s ? `/api/admin/semester/${encodeURIComponent(s.semester_id)}` : "/api/admin/semester",
      { method: s ? "PUT" : "POST", body });
    toast("Semester disimpan.");
    refresh();
  } catch (err) { toastErr(err); }
}

async function bukaSemester(kelas, sem, list) {
  const reason = await askReason(list.length === 1 ? `Buka kembali raport semester ${list[0].nama}?` : `Buka kembali ${list.length} raport semester ${kelas}?`,
    "Raport semester kembali menjadi draft; raport bulanannya bisa dibuka kembali lagi. Guru kelas perlu memfinalisasi ulang. Tercatat di log.",
    "Buka kembali");
  if (!reason) return;
  try {
    const r = await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/semester/${encodeURIComponent(sem.semester_id)}/reopen`,
      { method: "POST", body: { reason, murid_ids: list.map((m) => m.murid_id) } });
    toast(`${r.draft.length} raport semester dibuka kembali.`);
    refresh();
  } catch (err) { toastErr(err); }
}

async function semesterTab(q) {
  const [{ semester: sems }, st] = await Promise.all([api("/api/admin/semester"),
    api(`/api/admin/raport?period=${q.period}`, { cache: true })]);
  const atur = el("section", { class: "card" },
    cardHead("Semester", "Rentang semester untuk raport semester. Guru kelas memfinalisasi setelah semua raport bulanannya final.",
      act("plus", "Tambah semester", { size: "sm", variant: "primary", onclick: () => simpanSemester(null) })),
    table([
      { label: "Nama", render: (s) => s.nama },
      { label: "Tanggal", class: "nowrap", render: (s) => `${tanggal(s.dari)} – ${tanggal(s.sampai)}` },
      { label: "Bulan raport", render: (s) => s.bulan_label },
      { label: "Status", render: (s) => el("span", { class: `pill ${s.active ? (s.berjalan ? "pill-info" : "pill-ok") : "pill-idle"}` },
        s.active ? (s.berjalan ? "Berjalan" : "Aktif") : "Nonaktif") },
      { label: "Aksi", class: "actions", render: (s) => el("div", { class: "btns row-actions" },
        act("edit", "Ubah", { size: "sm", onclick: () => simpanSemester(s) }),
        s.active ? act("users", "Raport", { size: "sm", variant: s.semester_id === q.sem ? "primary" : undefined,
          onclick: () => to({ sem: s.semester_id }) }) : null) },
    ], sems, { empty: "Belum ada semester. Tambahkan dulu, mis. Juli–Desember." }));
  const aktif = sems.filter((s) => s.active);
  if (!aktif.length || !st.kelas.length) return [atur];
  const sem = aktif.find((s) => s.semester_id === q.sem) || aktif.find((s) => s.berjalan) || aktif[aktif.length - 1];
  const kelas = st.kelas.some((k) => k.kelas === q.kelas) ? q.kelas : st.kelas[0].kelas;
  const kelasSel = select(st.kelas.map((k) => [k.kelas, k.kelas]), kelas, { "aria-label": "Pilih kelas" });
  kelasSel.addEventListener("change", () => to({ kelas: kelasSel.value, sem: sem.semester_id }));
  const semSel = select(aktif.map((s) => [s.semester_id, s.nama]), sem.semester_id, { "aria-label": "Pilih semester" });
  semSel.addEventListener("change", () => to({ kelas, sem: semSel.value }));
  let d;
  try {
    d = await api(`/api/admin/kelas/${encodeURIComponent(kelas)}/semester/${encodeURIComponent(sem.semester_id)}`);
  } catch (err) {
    return [atur, alertBox("err", err.message || "Gagal memuat raport semester.")];
  }
  const base = `/api/admin/kelas/${encodeURIComponent(kelas)}/semester/${encodeURIComponent(sem.semester_id)}`;
  const finals = d.murid.filter((m) => m.status === "final");
  const pdfBtn = act("download", "PDF semua murid", { size: "sm",
    onclick: () => unduh(`${base}/pdf`, `raport-semester-${safeName(sem.nama)}-${safeName(kelas)}-semua.pdf`, pdfBtn) });
  pdfBtn.disabled = !d.murid.length;
  const detail = el("section", { class: "card" },
    cardHead(`Raport semester ${kelas} — ${sem.nama}`,
      `${sem.bulan_label} · Guru kelas: ${d.guru || "–"} · Final ${d.counts.final}/${d.counts.total} · Siap final ${d.counts.siap}`,
      pdfBtn,
      finals.length > 1 ? act("unlock", `Buka kembali semua (${finals.length})`, { size: "sm", variant: "danger",
        onclick: () => bukaSemester(kelas, sem, finals) }) : null),
    el("div", { class: "toolbar" }, field("Kelas", kelasSel), field("Semester", semSel)),
    table([
      { label: "Murid", render: (m) => el("div", {}, m.nama, m.aktif ? null : el("div", { class: "muted small" }, "Sudah pindah/nonaktif")) },
      { label: "Nilai semester", render: (m) => m.data.jenis === "tahfidz" ? el("dl", { class: "rp-nilai3" },
        el("dt", {}, "Ujian"), el("dd", {}, nilaiCell(m.data.ujian)),
        el("dt", {}, "Ziyadah"), el("dd", {}, nilaiCell(m.data.ziyadah)),
        el("dt", {}, "Murajaah"), el("dd", {}, nilaiCell(m.data.murajaah)))
        : m.data.umum ? umumNilai({ nilai: m.data.umum.nilai, kehadiran: m.data.umum.kehadiran }) : "–" },
      { label: "Peringkat", class: "center", render: (m) => m.data.peringkat?.overall ?? "–" },
      { label: "Bulan final", class: "center", render: (m) => `${m.data.bulan.length - m.bulan_kurang.length}/${m.data.bulan.length}` },
      { label: "Status", render: (m) => el("div", {},
        el("span", { class: `pill ${m.status === "final" ? "pill-ok" : "pill-idle"}` }, m.status === "final" ? "Final" : "Draft"),
        m.status === "final" && m.finalized_by ? el("div", { class: "muted small" }, `oleh ${m.finalized_by}`) : null) },
      { label: "Aksi", class: "actions", render: (m) => {
        const pdf = act("download", "PDF", { size: "sm",
          onclick: () => unduh(`${base}/${encodeURIComponent(m.murid_id)}/pdf`, `raport-semester-${safeName(sem.nama)}-${safeName(m.nama)}.pdf`, pdf) });
        return el("div", { class: "btns row-actions" }, pdf,
          m.status === "final" ? act("unlock", "Buka kembali", { size: "sm", variant: "danger", onclick: () => bukaSemester(kelas, sem, [m]) }) : null);
      } },
    ], d.murid, { empty: "Belum ada murid di kelas ini." }));
  return [atur, detail];
}

// --- tab Murid -------------------------------------------------------------------------------

async function muridTab(q) {
  const [ov, list] = await Promise.all([
    api(`/api/admin/kelas/overview?period=${q.period}`, { cache: true }),
    api(`/api/admin/murid${q.kelas ? `?kelas=${encodeURIComponent(q.kelas)}` : ""}`, { cache: true })]);
  const kelasSel = select([["", "Semua kelas"], ...ov.kelas.map((k) => [k.name, k.name])], q.kelas, { "aria-label": "Filter kelas" });
  kelasSel.addEventListener("change", () => to({ kelas: kelasSel.value }));
  const all = el("input", { type: "checkbox", id: "murid-all", checked: q.all });
  all.addEventListener("change", () => to({ all: all.checked }));
  const rows = list.filter((m) => q.all || m.active);
  return [
    el("div", { class: "toolbar" },
      field("Kelas", kelasSel),
      el("label", { class: "check", for: "murid-all" }, all, "Tampilkan yang nonaktif"),
      el("div", { class: "grow" }),
      act("plus", "Tambah murid", { variant: "primary", onclick: () => addMurid(ov.kelas, q.kelas) })),
    table([
      { label: "Nama", render: (m) => m.nama },
      { label: "NIS", render: (m) => m.nis || "–" },
      { label: "Kelas", render: (m) => m.kelas },
      { label: "Level", class: "center", render: (m) => m.level },
      { label: "Status", render: (m) => el("span", { class: "pill " + (m.active ? "pill-ok" : "pill-idle") }, m.active ? "Aktif" : "Nonaktif") },
      { label: "Aksi", class: "actions", render: (m) => el("div", { class: "btns row-actions" },
        act("edit", "Ubah", { size: "sm", onclick: () => editMurid(m, ov.kelas) }),
        act("shield", "Level", { size: "sm", variant: "primary", onclick: () => setLevel(m) }),
        act("power", m.active ? "Nonaktifkan" : "Aktifkan", { size: "sm", variant: m.active ? "danger" : "ok",
          onclick: () => toggleMurid(m) })) },
    ], rows, { empty: "Belum ada murid." }),
  ];
}

// --- tab Guru & jadwal ----------------------------------------------------------------------

async function guruTab(q) {
  const [ov, users, defs] = await Promise.all([
    api(`/api/admin/kelas/overview?period=${q.period}`, { cache: true }),
    api("/api/admin/users", { cache: true }),
    api("/api/admin/session-defs", { cache: true })]);
  const gurus = users.filter((u) => u.role === "guru" && u.active).sort((a, b) => a.name.localeCompare(b.name));
  return [
    el("p", { class: "muted" }, "Tiap kelas punya satu guru kelas dan modul untuk setiap sesi. Kelas yang belum lengkap tidak bisa diisi guru."),
    table([
      { label: "Kelas", render: (k) => k.name },
      { label: "Guru kelas", render: (k) => (k.guru ? k.guru.name : el("span", { class: "pill pill-late" }, "Belum ada")) },
      { label: "Murid", class: "center", render: (k) => k.murid_count },
      { label: "Jadwal modul", render: (k) => {
        const act_ = k.jadwal.filter((j) => j.active);
        return act_.length
          ? el("div", { class: "btns" }, act_.map((j) => el("span", { class: "pill pill-info" }, `${j.name}: ${MODUL[j.modul] || j.modul}`)))
          : el("span", { class: "pill pill-late" }, "Belum diatur");
      } },
      { label: "Aksi", class: "actions", render: (k) => el("div", { class: "btns row-actions" },
        act("users", "Guru kelas", { size: "sm", variant: "primary", onclick: () => setGuru(k, gurus) }),
        act("book", "Jadwal", { size: "sm", onclick: () => setJadwal(k, defs) })) },
    ], ov.kelas, { empty: "Belum ada kelas aktif." }),
  ];
}

export async function pageKelas() {
  const q = query();
  mount(el("h1", {}, "Kelas"), loading());
  const body = q.tab === "murid" ? await muridTab(q) : q.tab === "guru" ? await guruTab(q) : q.tab === "template" ? await templateTab()
    : q.tab === "dashboard" ? await dashboardTab(q) : q.tab === "raport" ? await raportTab(q) : q.tab === "semester" ? await semesterTab(q) : await ringkasan(q);
  mount(
    el("div", { class: "page-head" },
      el("div", {}, el("h1", {}, "Kelas"),
        el("p", { class: "muted" }, "Murid, guru kelas, jadwal modul, absensi murid per sesi, dan raport bulanan."))),
    tabs(q.tab), ...body);
}
