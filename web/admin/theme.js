// Tema admin: Otomatis / Terang / Gelap. Dimuat sinkron di <head> agar tidak ada kedip warna saat halaman dibuka.
// Pilihan disimpan di localStorage; "auto" mengikuti tema perangkat dan ikut berubah bila tema perangkat berganti.
(() => {
  const KEY = "admin-theme";
  const root = document.documentElement;
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  const META_COLOR = { light: "#0b4d5b", dark: "#0c1a1e" };

  const read = () => {
    try { const v = localStorage.getItem(KEY); return v === "light" || v === "dark" ? v : "auto"; } catch { return "auto"; }
  };
  const apply = (pref) => {
    const mode = pref === "auto" ? (media.matches ? "dark" : "light") : pref;
    root.dataset.theme = mode;
    root.dataset.themePref = pref;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", META_COLOR[mode]);
    document.querySelectorAll(".theme-switch button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.pref === pref)));
  };

  apply(read());
  media.addEventListener("change", () => { if (read() === "auto") apply("auto"); });

  const SVG = "http://www.w3.org/2000/svg";
  const ICONS = {
    auto: ["M4 5h16v11H4z", "M9 20h6M12 16v4"],
    light: ["M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", "M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"],
    dark: ["M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"],
  };
  const LABEL = { auto: "Tema otomatis (ikuti perangkat)", light: "Tema terang", dark: "Tema gelap" };

  const build = () => {
    const foot = document.querySelector(".nav-foot");
    if (!foot || foot.querySelector(".theme-switch")) return;
    const group = document.createElement("div");
    group.className = "theme-switch";
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", "Tema tampilan");
    for (const pref of ["auto", "light", "dark"]) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.dataset.pref = pref;
      btn.title = LABEL[pref];
      btn.setAttribute("aria-label", LABEL[pref]);
      const svg = document.createElementNS(SVG, "svg");
      svg.setAttribute("viewBox", "0 0 24 24");
      svg.setAttribute("aria-hidden", "true");
      for (const d of ICONS[pref]) {
        const path = document.createElementNS(SVG, "path");
        path.setAttribute("d", d);
        svg.append(path);
      }
      btn.append(svg);
      btn.addEventListener("click", () => {
        try { if (pref === "auto") localStorage.removeItem(KEY); else localStorage.setItem(KEY, pref); } catch { /* mode privat */ }
        apply(pref);
      });
      group.append(btn);
    }
    foot.insertBefore(group, foot.querySelector("#logout"));
    apply(read());
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
  else build();
})();
