// Dashboard pemantauan kelas Tahfidz (tahap 4, blueprint §5.2): ringkasan bulan, papan peringkat, tabel murid.
// Angka datang dari server (core/dashboard.py); tampilan bersama dengan admin ada di shared/dashboard.js.
import { api } from "./shared/api.js";
import { el, periode, periodNow, shiftPeriod } from "./shared/format.js";
import { icon } from "./shared/fx.js";
import { renderDashboard } from "./shared/dashboard.js";

/** ui = dependensi dari kelas.js (view, SAME, go, errorBox, loading, emptyState, top, params). */
export function createDashboardPage(ui) {
  const { view, SAME, go, errorBox, loading, emptyState, top, params } = ui;
  const link = (k, p) => `/dashboard?k=${encodeURIComponent(k)}&p=${p}`;

  return async function pageDashboard() {
    const q = params();
    const period = /^\d{4}-\d{2}$/.test(q.get("p") || "") ? q.get("p") : periodNow();
    view(top("Kelas Saya", "/kelas"), loading("Memuat dashboard…"));
    let mine;
    try {
      mine = (await api("/api/kelas/mine", { cache: true })).kelas.filter((k) => k.sessions.some((s) => s.modul === "tahfidz" || s.modul === "template"));
    } catch (err) {
      view(SAME, top("Kelas Saya", "/kelas"), errorBox(err));
      return;
    }
    if (!mine.length) {
      view(SAME, top("Kelas Saya", "/kelas"), el("div", { class: "page-head" }, el("h1", {}, "Dashboard")),
        emptyState("Dashboard tersedia untuk kelas Tahfidz atau modul umum (dengan template) yang Anda pegang."));
      return;
    }
    const kelas = mine.some((k) => k.name === q.get("k")) ? q.get("k") : mine[0].name;

    const kelasSel = el("select", { id: "db-kelas", "aria-label": "Kelas" },
      mine.map((k) => el("option", { value: k.name, selected: k.name === kelas }, k.name)));
    kelasSel.addEventListener("change", () => go(link(kelasSel.value, period)));
    const month = el("input", { type: "month", id: "db-bulan", value: period, max: periodNow(), "aria-label": "Bulan" });
    month.addEventListener("change", () => { if (month.value) go(link(kelas, month.value)); });
    const nav = el("div", { class: "period-nav only-narrow" },
      el("button", { class: "btn btn-sm btn-ghost", type: "button", "aria-label": "Bulan sebelumnya",
        onclick: () => go(link(kelas, shiftPeriod(period, -1))) }, icon("back"), "Sebelumnya"),
      el("strong", {}, periode(period)),
      el("button", { class: "btn btn-sm btn-ghost", type: "button", disabled: period >= periodNow(),
        onclick: () => go(link(kelas, shiftPeriod(period, 1))) }, "Berikutnya"));
    const isTahfidz = mine.find((k) => k.name === kelas).sessions.some((s) => s.modul === "tahfidz");
    const bar = el("section", { class: "card pm-controls" },
      el("div", { class: "pm-selects" },
        mine.length > 1 ? el("div", {}, el("label", { for: "db-kelas" }, "Kelas"), kelasSel) : null,
        el("div", { class: "only-wide" }, el("label", { for: "db-bulan" }, "Bulan"), month)),
      isTahfidz ? el("div", { class: "pm-mode" },
        el("button", { class: "btn btn-sm", type: "button", onclick: () => go(`/ujian?k=${encodeURIComponent(kelas)}`) },
          icon("exam"), "Mode Ujian")) : null);
    const head = el("div", { class: "page-head" }, el("h1", {}, `Dashboard ${kelas}`),
      el("p", {}, isTahfidz ? `${periode(period)} · ringkasan nilai, kehadiran, dan peringkat murid.`
        : `${periode(period)} · rata-rata nilai per kolom dan kehadiran murid.`));
    view(SAME, top("Kelas Saya", "/kelas"), head, bar, nav, loading("Memuat dashboard…"));

    let d;
    try {
      d = await api(`/api/kelas/${encodeURIComponent(kelas)}/dashboard?period=${period}`);
    } catch (err) {
      view(SAME, top("Kelas Saya", "/kelas"), head, bar, nav, errorBox(err),
        el("button", { class: "btn", onclick: () => go(link(kelas, period)) }, "Coba lagi"));
      return;
    }
    const open = (id) => go(`/murid?k=${encodeURIComponent(kelas)}&m=${encodeURIComponent(id)}&p=${period}`);
    view(SAME, top("Kelas Saya", "/kelas"), head, bar, nav, renderDashboard(d, { onMurid: open }));
  };
}
