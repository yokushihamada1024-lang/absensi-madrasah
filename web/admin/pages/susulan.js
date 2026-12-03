// Absen susulan: pengajuan guru yang lupa absen → admin setujui (jadi absensi manual) atau tolak (dengan alasan).
import { api } from "../shared/api.js";
import { BULAN, hhmm, tanggal, wibParts } from "../shared/format.js";
import { mount, refresh, setRequestBadge } from "../app.js";
import { act, alertBox, askReason, el, field, loading, modal, table, toast, toastErr } from "../ui.js";

const TABS = [["pending", "Menunggu"], ["approved", "Disetujui"], ["rejected", "Ditolak"], ["all", "Semua"]];
const STATUS = {
  pending: ["pill-info", "Menunggu"],
  approved: ["pill-ok", "Disetujui"],
  rejected: ["pill-err", "Ditolak"],
};

function when(iso) {
  const p = wibParts(iso);
  return `${p.d} ${BULAN[p.m - 1].slice(0, 3)} · ${hhmm(iso)}`;
}

function detail(r) {
  return `${r.teacher_name} · ${tanggal(r.date, true)} · ${r.session_name} · ${r.kelas}/${r.mapel}`
    + ` · jam ${r.time_hhmm || "mulai sesi"}`;
}

async function approve(r) {
  const note = el("textarea", { maxlength: "500" });
  const ok = await modal({
    title: "Setujui absen susulan?",
    okText: "Setujui",
    build: (b) => b.append(
      el("p", {}, detail(r)),
      el("p", { class: "muted small" }, `Alasan guru: ${r.reason}`),
      el("p", { class: "muted small" }, "Absensi dicatat sebagai “Manual” dengan tarif yang berlaku pada tanggal itu."
        + " Jika jam kosong, dianggap tepat waktu (jam mulai sesi)."),
      field("Catatan (opsional)", note)),
    collect: () => ({ note: note.value.trim() }),
  });
  if (!ok) return;
  try {
    await api(`/api/admin/requests/${r.request_id}/approve`, { method: "POST", body: ok });
    toast("Disetujui — absensi tercatat.");
  } catch (err) { toastErr(err); }
  refresh();
}

async function reject(r) {
  const reason = await askReason("Tolak absen susulan?", `${detail(r)}. Alasan penolakan akan terlihat oleh guru.`, "Tolak");
  if (!reason) return;
  try {
    await api(`/api/admin/requests/${r.request_id}/reject`, { method: "POST", body: { reason } });
    toast("Pengajuan ditolak.");
  } catch (err) { toastErr(err); }
  refresh();
}

export async function pageSusulan() {
  mount(el("h1", {}, "Absen susulan"), loading());
  const p = new URLSearchParams(location.hash.split("?")[1] || "");
  const tab = TABS.some(([k]) => k === p.get("s")) ? p.get("s") : "pending";
  const rows = await api(`/api/admin/requests?status=${tab}`, { cache: true });
  if (tab === "pending") setRequestBadge(rows.length);
  const tabs = el("div", { class: "tabs", role: "tablist" }, TABS.map(([k, label]) =>
    el("button", { class: "btn", role: "tab", "aria-selected": String(tab === k),
      onclick: () => { location.hash = `#/susulan?s=${k}`; } }, label)));
  mount(
    el("h1", {}, "Absen susulan"),
    el("p", { class: "muted" }, "Guru yang lupa absen mengajukan dari aplikasi. Setujui untuk mencatat kehadirannya, "
      + "atau tolak dengan alasan."),
    tabs,
    tab === "pending" && rows.length ? alertBox("warn", `${rows.length} pengajuan menunggu keputusan Anda.`) : null,
    table([
      { label: "Diajukan", class: "nowrap", render: (r) => when(r.created_at) },
      { label: "Guru", render: (r) => r.teacher_name },
      { label: "Jadwal", render: (r) => el("div", {},
        el("div", { class: "nowrap" }, tanggal(r.date)),
        el("div", { class: "muted small" }, `${r.session_name} · ${r.time_hhmm || "jam mulai sesi"}`)) },
      { label: "Kelas / Mapel", render: (r) => `${r.kelas} / ${r.mapel}` },
      { label: "Alasan guru", render: (r) => r.reason },
      { label: "Status", render: (r) => {
        const [cls, label] = STATUS[r.status];
        return el("span", { class: `pill ${cls}` }, label);
      } },
      { label: "Aksi", class: "actions", render: (r) => (r.status === "pending"
        ? el("div", { class: "btns nowrap" },
          act("check", "Setujui", { size: "sm", variant: "primary", onclick: () => approve(r) }),
          act("ban", "Tolak", { size: "sm", variant: "danger", onclick: () => reject(r) }))
        : el("span", { class: "muted small" },
          `${r.decided_by_name || ""}${r.decision_note ? ` — ${r.decision_note}` : ""}`)) },
    ], rows, { empty: tab === "pending" ? "Tidak ada pengajuan yang menunggu." : "Tidak ada data." }),
  );
}
