// Template modul umum (tahap 6): admin menyusun kolom isian untuk kelas non-tahfidz. Perubahan kolom = versi baru;
// isian lama tetap memakai versi saat diisi. Template tidak dihapus, hanya dinonaktifkan. Aturan lengkap di server
// (core/template.py) — di sini hanya pembentuk form dan pesan galat dari server.
import { api } from "../shared/api.js";
import { refresh } from "../app.js";
import { act, alertBox, cardHead, el, field, input, modal, select, table, toast, toastErr, confirmDialog }
  from "../ui.js";

const TIPE = [["teks", "Teks"], ["angka", "Angka"], ["pilihan", "Pilihan"], ["predikat", "Predikat (Mumtaz–Rasib)"]];
const TIPE_LABEL = Object.fromEntries(TIPE);
const SCOPE = [["murid", "Per murid"], ["kelas", "Per kelas"]];
const SCOPE_LABEL = Object.fromEntries(SCOPE);

const num = (v) => {
  const s = String(v ?? "").trim().replace(",", ".");
  if (s === "") return null;
  const n = Number(s);
  if (!Number.isFinite(n)) throw new Error("Batas angka harus berupa bilangan.");
  return n;
};

function ringkasKolom(f) {
  const bits = [TIPE_LABEL[f.tipe] || f.tipe, SCOPE_LABEL[f.scope] || f.scope];
  if (f.wajib) bits.push("wajib");
  if (f.tipe === "pilihan") bits.push(f.opsi.join(" / "));
  if (f.tipe === "angka" && (f.min !== null || f.max !== null)) bits.push(`${f.min ?? "…"}–${f.max ?? "…"}`);
  return bits.join(" · ");
}

/** Satu baris pembentuk kolom. `existing` = kolom yang sudah punya kunci: tipe & cakupan terkunci. */
function fieldRow(f, { move, remove }) {
  const locked = Boolean(f.key);
  const label = input({ maxlength: "60", value: f.label || "", placeholder: "Nama kolom, mis. Hafalan doa", "aria-label": "Nama kolom" });
  const tipe = select(TIPE, f.tipe || "teks", { disabled: locked, "aria-label": "Tipe kolom" });
  const scope = select(SCOPE, f.scope || "murid", { disabled: locked, "aria-label": "Cakupan kolom" });
  const wajib = el("input", { type: "checkbox", checked: Boolean(f.wajib), "aria-label": "Wajib diisi" });
  const opsi = input({ value: (f.opsi || []).join(", "), placeholder: "Pisahkan dengan koma: Baik, Cukup, Kurang", "aria-label": "Pilihan" });
  const min = input({ type: "number", step: "any", value: f.min ?? "", placeholder: "Min (opsional)", "aria-label": "Nilai minimum" });
  const max = input({ type: "number", step: "any", value: f.max ?? "", placeholder: "Maks (opsional)", "aria-label": "Nilai maksimum" });
  const opsiBox = el("div", { class: "tpl-extra" }, opsi);
  const angkaBox = el("div", { class: "tpl-extra tpl-two" }, min, max);
  const sync = () => { opsiBox.hidden = tipe.value !== "pilihan"; angkaBox.hidden = tipe.value !== "angka"; };
  tipe.addEventListener("change", sync);
  sync();
  const up = el("button", { class: "btn-icon", type: "button", "aria-label": "Naikkan", title: "Naikkan", onclick: () => move(-1) }, "↑");
  const down = el("button", { class: "btn-icon", type: "button", "aria-label": "Turunkan", title: "Turunkan", onclick: () => move(1) }, "↓");
  const del = el("button", { class: "btn-icon", type: "button", "aria-label": "Hapus kolom", title: "Hapus kolom", onclick: remove }, "✕");
  const node = el("div", { class: "tpl-row" },
    el("div", { class: "tpl-main" }, label, tipe, scope),
    opsiBox, angkaBox,
    el("div", { class: "tpl-foot" },
      el("label", { class: "check" }, wajib, " Wajib diisi"),
      locked ? el("span", { class: "muted small" }, "Tipe & cakupan kolom lama tidak bisa diubah") : null,
      el("span", { class: "grow" }), up, down, del));
  return {
    node,
    read() {
      const t = tipe.value;
      return {
        ...(f.key ? { key: f.key } : {}),
        label: label.value.trim(), tipe: t, scope: scope.value, wajib: wajib.checked,
        opsi: t === "pilihan" ? opsi.value.split(",").map((s) => s.trim()).filter(Boolean) : [],
        min: t === "angka" ? num(min.value) : null, max: t === "angka" ? num(max.value) : null,
      };
    },
  };
}

/** Dialog buat/ubah template. Mengembalikan {nama, fields} atau null. */
function editor(t) {
  const nama = input({ maxlength: "80", value: t?.nama || "", placeholder: "mis. Fiqih kelas 3", required: true });
  const list = el("div", { class: "tpl-list" });
  let rows = [];
  const draw = () => list.replaceChildren(...rows.map((r) => r.node));
  const add = (f) => {
    const r = fieldRow(f, {
      move(d) {
        const i = rows.indexOf(r), j = i + d;
        if (j < 0 || j >= rows.length) return;
        [rows[i], rows[j]] = [rows[j], rows[i]];
        draw();
      },
      remove() { rows = rows.filter((x) => x !== r); draw(); },
    });
    rows.push(r);
    draw();
    return r;
  };
  return modal({
    title: t ? `Ubah template — ${t.nama}` : "Template baru",
    okText: t ? "Simpan" : "Buat template",
    build: (b) => {
      (t?.fields || []).forEach((f) => add(f));
      if (!t) add({ tipe: "teks", scope: "murid" });
      b.append(
        t ? alertBox("info", "Mengubah nama kolom, urutan, atau menambah/menghapus kolom membuat versi baru. "
          + "Isian yang sudah tersimpan tetap memakai versi lamanya.") : null,
        field("Nama template", nama),
        el("h3", { class: "tpl-h" }, "Kolom isian"),
        el("p", { class: "muted small" }, "Kolom per kelas diisi sekali per pertemuan (mis. materi hari ini); kolom per murid diisi untuk tiap "
          + "murid yang hadir. Kolom bertipe predikat dirata-rata (Mumtaz 90, Jayyid 80, Maqbul 70, Rasib 50) untuk dashboard dan raport."),
        list,
        act("plus", "Tambah kolom", { size: "sm", onclick: () => add({ tipe: "teks", scope: "murid" }).node.querySelector("input")?.focus() }));
    },
    collect: () => {
      if (!nama.value.trim()) throw new Error("Nama template wajib diisi.");
      if (!rows.length) throw new Error("Tambahkan minimal satu kolom.");
      const fields = rows.map((r, i) => {
        const f = r.read();
        if (!f.label) throw new Error(`Kolom ${i + 1}: nama kolom wajib diisi.`);
        if (f.tipe === "pilihan" && f.opsi.length < 2) throw new Error(`${f.label}: isi minimal dua pilihan, dipisah koma.`);
        return f;
      });
      return { nama: nama.value.trim(), fields };
    },
  });
}

/** Lihat kolom suatu versi (hanya baca). */
async function lihat(t) {
  let cur = t;
  const box = el("div");
  const paint = () => box.replaceChildren(
    el("p", { class: "muted small" }, `Versi ${cur.version}${cur.version === t.version ? " (terbaru)" : ""}.`),
    el("ul", { class: "tpl-view" }, cur.fields.map((f) => el("li", {}, el("b", {}, f.label), el("span", { class: "muted small" }, ` — ${ringkasKolom(f)}`)))));
  const sel = select(t.versions.map((v) => [v, `Versi ${v}`]), t.version, { "aria-label": "Versi" });
  sel.addEventListener("change", async () => {
    try {
      cur = await api(`/api/admin/template/${encodeURIComponent(t.template_id)}?version=${sel.value}`);
      paint();
    } catch (err) { toastErr(err); }
  });
  await modal({
    title: `Kolom — ${t.nama}`, okText: "Tutup",
    build: (b) => { paint(); b.append(t.versions.length > 1 ? field("Versi", sel) : null, box); },
  });
}

async function simpan(t, body) {
  try {
    if (t) {
      const r = await api(`/api/admin/template/${encodeURIComponent(t.template_id)}`, { method: "PUT", body });
      toast(r.version !== t.version ? `Template disimpan sebagai versi ${r.version}.` : "Tidak ada perubahan pada template.");
    } else {
      await api("/api/admin/template", { method: "POST", body });
      toast("Template dibuat.");
    }
    refresh();
  } catch (err) { toastErr(err); }
}

async function ubahAktif(t) {
  const off = t.active;
  const ok = await confirmDialog(off ? `Nonaktifkan "${t.nama}"?` : `Aktifkan "${t.nama}"?`,
    off ? "Pertemuan baru di sesi yang memakai template ini tidak bisa diisi guru sampai template diaktifkan lagi atau diganti. "
      + "Pertemuan yang sudah terisi tetap bisa dikoreksi, dan isian yang tersimpan tetap tampil di dashboard dan raport."
      : "Template bisa dipasang di jadwal kelas dan dipakai guru lagi.",
    off ? "Nonaktifkan" : "Aktifkan", off);
  if (!ok) return;
  try {
    await api(`/api/admin/template/${encodeURIComponent(t.template_id)}/active`, { method: "PUT", body: { active: !off } });
    toast(off ? "Template dinonaktifkan." : "Template diaktifkan.");
    refresh();
  } catch (err) { toastErr(err); }
}

export async function templateTab() {
  const list = await api("/api/admin/template");
  const pakai = (t) => {
    const aktif = t.dipakai.filter((d) => d.active);
    return aktif.length ? el("div", { class: "btns" }, aktif.map((d) => el("span", { class: "pill pill-info" }, `${d.kelas} · ${d.code}`)))
      : el("span", { class: "muted small" }, "Belum dipasang");
  };
  return [
    el("p", { class: "muted" }, "Template menentukan kolom isian guru untuk kelas non-tahfidz. Pasang template di tab Guru & jadwal "
      + "(Jadwal → pilih Modul umum → pilih template)."),
    el("section", { class: "card" },
      cardHead("Template modul umum", `${list.length} template`,
        act("plus", "Template baru", { variant: "primary", size: "sm", onclick: async () => { const b = await editor(null); if (b) simpan(null, b); } })),
      table([
        { label: "Nama", render: (t) => el("div", {}, el("b", {}, t.nama), el("div", { class: "muted small" },
          t.fields.map((f) => f.label).join(", "))) },
        { label: "Versi", class: "center", render: (t) => `v${t.version}` },
        { label: "Dipakai di", render: pakai },
        { label: "Status", render: (t) => el("span", { class: `pill ${t.active ? "pill-ok" : "pill-idle"}` }, t.active ? "Aktif" : "Nonaktif") },
        { label: "Aksi", class: "actions", render: (t) => el("div", { class: "btns row-actions" },
          act("file", "Kolom", { size: "sm", onclick: () => lihat(t) }),
          act("edit", "Ubah", { size: "sm", variant: "primary", onclick: async () => { const b = await editor(t); if (b) simpan(t, b); } }),
          act(t.active ? "ban" : "power", t.active ? "Nonaktifkan" : "Aktifkan", { size: "sm", variant: t.active ? "danger" : undefined,
            onclick: () => ubahAktif(t) })) },
      ], list, { empty: "Belum ada template. Buat template pertama untuk kelas non-tahfidz." })),
  ];
}
