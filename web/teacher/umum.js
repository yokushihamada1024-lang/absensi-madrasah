// Isian modul umum (tahap 6): form otomatis dari template. Kolom per murid = sel di tabel pertemuan (desktop) / kartu
// (HP); kolom per kelas = kartu di atas tabel. Server (core/template.py) yang memutuskan valid/tidaknya isian —
// di sini hanya input, pemeriksaan ringan (wajib & angka) agar guru langsung tahu, dan tampilan.
import { clear, el } from "./shared/format.js";
import { busy, icon } from "./shared/fx.js";

export const PREDIKAT = [["mumtaz", "Mumtaz"], ["jayyid", "Jayyid"], ["maqbul", "Maqbul"], ["rasib", "Rasib"]];
let uid = 0;

const isBlank = (v) => v === null || v === undefined || String(v).trim() === "";

/** Satu kotak isian untuk satu kolom. Mengembalikan {node, read()→nilai mentah ("" bila kosong), set(v)}. */
export function fieldInput(f, value, { disabled, label, onInput }) {
  const id = `uf${++uid}`;
  let inp;
  if (f.tipe === "pilihan" || f.tipe === "predikat") {
    const opts = f.tipe === "pilihan" ? f.opsi.map((o) => [o, o]) : PREDIKAT;
    inp = el("select", { id, disabled, "aria-label": label, "aria-required": String(f.wajib) },
      el("option", { value: "" }, f.tipe === "predikat" ? "— nilai —" : "— pilih —"),
      opts.map(([k, l]) => el("option", { value: k, selected: value === k }, l)));
    inp.addEventListener("change", onInput);
  } else if (f.tipe === "angka") {
    inp = el("input", { type: "number", id, inputmode: "decimal", step: "any", disabled, "aria-label": label,
      "aria-required": String(f.wajib), value: isBlank(value) ? "" : String(value),
      min: f.min ?? null, max: f.max ?? null, placeholder: f.min !== null && f.max !== null ? `${f.min}–${f.max}` : "" });
    inp.addEventListener("input", onInput);
  } else {
    inp = el("input", { type: "text", id, maxlength: "1000", disabled, "aria-label": label,
      "aria-required": String(f.wajib), value: value ?? "" });
    inp.addEventListener("input", onInput);
  }
  return { node: inp, read: () => inp.value.trim(), set: (v) => { inp.value = isBlank(v) ? "" : String(v); } };
}

/** Cek ringan di klien: kolom wajib & angka. null = lolos. Server tetap yang memutuskan. */
function check(fields, raw, requireAll) {
  const missing = fields.filter((f) => f.wajib && isBlank(raw[f.key])).map((f) => f.label);
  if (requireAll && missing.length) return `Kolom wajib belum diisi: ${missing.join(", ")}.`;
  for (const f of fields) {
    const v = raw[f.key];
    if (f.tipe === "angka" && !isBlank(v)) {
      const n = Number(String(v).replace(",", "."));
      if (!Number.isFinite(n)) return `${f.label}: isi dengan angka.`;
      if (f.min !== null && n < f.min) return `${f.label}: minimal ${f.min}.`;
      if (f.max !== null && n > f.max) return `${f.label}: maksimal ${f.max}.`;
    }
  }
  return null;
}

/** Ada isian di baris ini (untuk konfirmasi sebelum mengubah kehadiran dari Hadir). */
export function hasIsian(isian) {
  return Boolean(isian && Object.keys(isian).length);
}

const td = (cls, label, ...children) => el("td", { class: cls, role: "cell", "data-label": label }, ...children);

/**
 * Sel isian kolom-per-murid untuk satu baris. row.isian = {key: nilai} dari server (atau null).
 * ctx: {fields (scope murid), editable, onChange(row)}. Antarmuka sama dengan setoranCells:
 * {targetNode, cells, note: null, collect() → {body, error}, update()}.
 */
export function umumCells(row, ctx) {
  const hadir = row.status === "H";
  const disabled = !ctx.editable;
  const hint = el("div", { class: "row-hint", role: "alert" });
  const targetNode = el("div", {}, hint,
    !hadir && !row.status ? el("div", { class: "target-line" }, "Isi kehadiran dulu") : null);
  if (!hadir) {
    return {
      targetNode, note: null, update() {}, collect: () => ({ body: null }),
      cells: ctx.fields.map((f) => td("c-uf na", f.label, el("span", { class: "muted" }, "—"))),
    };
  }
  const cur = row.isian || {};
  const inputs = ctx.fields.map((f) => {
    const i = fieldInput(f, cur[f.key], { disabled, label: `${f.label} ${row.nama}`, onInput: () => { refresh(); ctx.onChange(row); } });
    return { f, i };
  });
  const raw = () => Object.fromEntries(inputs.map(({ f, i }) => [f.key, i.read()]));
  function refresh() {
    const r = raw();
    const filled = Object.values(r).some((v) => !isBlank(v));
    hint.textContent = check(ctx.fields, r, filled) || "";
  }
  refresh();
  return {
    targetNode, note: null, update() {},
    cells: inputs.map(({ f, i }) => td(`c-uf t-${f.tipe}`, f.wajib ? `${f.label} *` : f.label, i.node)),
    collect() {
      const r = raw();
      const filled = Object.values(r).some((v) => !isBlank(v));
      const error = check(ctx.fields, r, filled);
      if (error) return { error };
      const values = {};
      for (const [k, v] of Object.entries(r)) if (!isBlank(v)) values[k] = v;
      return { body: { murid_id: row.murid_id, values } };
    },
  };
}

/** Kartu kolom per kelas (mis. materi hari ini). ctx: {fields (scope kelas), values, editable, onSave(values) → Promise<bool>} */
export function kelasCard(ctx) {
  const msg = el("div", { "aria-live": "polite" });
  const inputs = ctx.fields.map((f) => ({ f, i: fieldInput(f, ctx.values[f.key], { disabled: !ctx.editable, label: f.label,
    onInput: () => clear(msg) }) }));
  const save = el("button", { class: "btn btn-sm", type: "button", disabled: !ctx.editable }, icon("check"), "Simpan");
  save.addEventListener("click", async () => {
    const r = Object.fromEntries(inputs.map(({ f, i }) => [f.key, i.read()]));
    const filled = Object.values(r).some((v) => !isBlank(v));
    const error = check(ctx.fields, r, filled);
    clear(msg);
    if (error) { msg.append(el("span", { class: "save-state err" }, error)); return; }
    const values = {};
    for (const [k, v] of Object.entries(r)) if (!isBlank(v)) values[k] = v;
    busy(save, true);
    const ok = await ctx.onSave(values);
    busy(save, false);
    if (ok) msg.append(el("span", { class: "save-state ok" }, "Tersimpan"));
  });
  return el("section", { class: "card umum-kelas" },
    el("div", { class: "card-title" }, "Isian kelas", el("span", { class: "sub" }, "Sama untuk sekelas")),
    el("div", { class: "umum-kelas-grid" }, inputs.map(({ f, i }) => el("div", {},
      el("label", { for: i.node.id }, f.wajib ? `${f.label} *` : f.label), i.node))),
    el("div", { class: "row-end" }, msg, save));
}
