// Statusrad 1–5 på alla sidor: grön/gul/röd lampa per del. Klick visar detaljer. Uppdateras var 60:e sekund.
(function () {
  if (window.__psStatus || window.top !== window) return; window.__psStatus = 1;
  const C = { green: "#3ecf8e", yellow: "#e8b33d", red: "#ef5b5b", grey: "#6b7a90" };
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const css = document.createElement("style");
  css.textContent = `#psStat{position:fixed;left:10px;bottom:10px;z-index:9000;display:flex;gap:4px;align-items:center;background:rgba(15,20,30,.92);border:1px solid rgba(255,255,255,.12);border-radius:99px;padding:4px 6px;font:600 11px system-ui,sans-serif;cursor:pointer;box-shadow:0 2px 10px rgba(0,0,0,.35)}
#psStat i{display:inline-flex;width:18px;height:18px;border-radius:50%;align-items:center;justify-content:center;color:#0d1117;font-style:normal}
#psStat.hidden,#psStatP.hidden{display:none}
#psStatP{position:fixed;left:10px;bottom:42px;z-index:9001;background:#161d29;color:#e6edf3;border:1px solid rgba(255,255,255,.14);border-radius:12px;padding:10px 12px;font:13px system-ui,sans-serif;max-width:360px;box-shadow:0 6px 24px rgba(0,0,0,.5)}
#psStatP div{display:flex;gap:8px;margin:5px 0;align-items:flex-start}#psStatP b{min-width:128px;white-space:nowrap}#psStatP i{flex:0 0 12px;height:12px;border-radius:50%;margin-top:3px}
#psStatP a{color:#7cb7ff}
@media print{#psStat,#psStatP{display:none}}`;
  document.head.appendChild(css);
  const bar = document.createElement("div"); bar.id = "psStat"; bar.className = "hidden"; bar.title = "Systemstatus – klicka för detaljer";
  const pop = document.createElement("div"); pop.id = "psStatP"; pop.className = "hidden";
  let D = null;
  async function tick() {
    try {
      const r = await fetch("/api/systemstatus", { headers: { "X-Requested-With": "lagerapp" }, credentials: "same-origin" });
      D = r.ok ? await r.json() : null;
    } catch (e) { D = null; }
    if (!document.body.contains(bar)) { document.body.appendChild(bar); document.body.appendChild(pop); }
    bar.classList.toggle("hidden", !D);
    if (D) {
      bar.innerHTML = D.lights.map(l => `<i style="background:${C[l.color]}" title="${l.n} ${esc(l.name)}: ${esc(l.text)}">${l.n}</i>`).join("");
      bar.setAttribute("aria-label", "Systemstatus: " + D.lights.map(l => `${l.n} ${l.name} ${l.color}`).join(", "));
      if (!pop.classList.contains("hidden")) fill();
    }
    setTimeout(tick, 60000);
  }
  function fill() {
    pop.innerHTML = D.lights.map(l => `<div><i style="background:${C[l.color]}"></i><b>${l.n} ${esc(l.name)}</b><span>${esc(l.text)}</span></div>`).join("") +
      ((D.alarms || []).length ? `<div style="display:block;margin:8px 0 0;border-top:1px solid rgba(255,255,255,.12);padding-top:6px"><b>Larmen (5):</b>${D.alarms.map(a => `<div style="margin:4px 0 0 4px">${a.critical ? "🔴" : "🟡"} ${a.link ? `<a href="${esc(a.link)}">${esc(a.title)}</a>` : esc(a.title)}</div>`).join("")}<div style="margin:4px 0 0 4px;color:#9aa7b8;font-size:12px">Alla notiser finns under klockan 🔔 i appen.</div></div>` : "") +
      (D.link ? `<div style="margin-top:8px"><a href="${D.link}">Öppna Fortnox-inställningarna →</a></div>` : "");
  }
  document.addEventListener("click", e => {
    if (e.target.closest("#psStat")) { if (D) fill(); pop.classList.toggle("hidden"); return; }
    if (!e.target.closest("#psStatP")) pop.classList.add("hidden");
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", tick); else tick();
})();
