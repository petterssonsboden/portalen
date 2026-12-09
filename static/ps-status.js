// Statusrad 1–5 på alla sidor: grön/gul/röd lampa per del. Klick visar detaljer. Uppdateras var 60:e sekund.
// Dold flik (annan flik vald, fönstret minimerat): frågar inte servern; frågar när fliken visas igen om svaret är äldre än 30 s.
// När Fortnox inte nås visas dessutom en röd remsa överst (fortnox_down från /api/systemstatus).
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
#psFxDown{position:fixed;left:0;right:0;top:0;z-index:9002;background:#b42318;color:#fff;font:600 13px/1.35 system-ui,sans-serif;padding:7px 44px 7px 14px;box-shadow:0 2px 10px rgba(0,0,0,.35)}
#psFxDown small{display:block;font-weight:400;opacity:.9}#psFxDown button{position:absolute;right:8px;top:6px;background:transparent;color:#fff;border:1px solid rgba(255,255,255,.5);border-radius:6px;font:600 12px system-ui;padding:2px 7px;cursor:pointer}
@media print{#psStat,#psStatP,#psFxDown{display:none}}`;
  document.head.appendChild(css);
  const bar = document.createElement("div"); bar.id = "psStat"; bar.className = "hidden"; bar.title = "Systemstatus – klicka för detaljer";
  const pop = document.createElement("div"); pop.id = "psStatP"; pop.className = "hidden";
  let D = null, T = null, out = false, busy = false, paused = false, last = 0;
  async function tick() {
    clearTimeout(T); T = null;
    if (busy) return;                                   // en fråga i taget – aldrig två parallella slingor
    if (document.hidden) { paused = true; return; }     // dold flik: vänta på visibilitychange
    paused = false; busy = true; out = false; last = Date.now();
    try {
      const r = await fetch("/api/systemstatus", { headers: { "X-Requested-With": "lagerapp" }, credentials: "same-origin" });
      out = r.status === 401 || r.status === 403;
      D = r.ok ? await r.json() : null;
    } catch (e) { D = null; }
    busy = false;
    if (!document.body.contains(bar)) { document.body.appendChild(bar); document.body.appendChild(pop); }
    bar.classList.toggle("hidden", !D);
    fxDown(D && D.fortnox_down);
    if (D) {
      bar.innerHTML = D.lights.map(l => `<i style="background:${C[l.color]}" title="${l.n} ${esc(l.name)}: ${esc(l.text)}">${l.n}</i>`).join("");
      bar.setAttribute("aria-label", "Systemstatus: " + D.lights.map(l => `${l.n} ${l.name} ${l.color}`).join(", "));
      if (!pop.classList.contains("hidden")) fill();
    }
    // utloggad (sessionen gick ut): fråga bara var 5:e minut, och direkt när fönstret får fokus igen
    clearTimeout(T); T = setTimeout(tick, out ? 300000 : 60000);
  }
  window.addEventListener("focus", () => { if (out) tick(); });
  // utloggad och sedan inloggad i samma flik (t.ex. appens inloggningsruta): fråga 2 s efter senaste klick eller Enter
  // (klick i följd skjuter upp frågan) – annars syntes statusraden först efter 5 minuter
  let outT = 0;
  const outRetry = () => { if (!out) return; clearTimeout(outT); outT = setTimeout(() => { if (out && !document.hidden) tick(); }, 2000); };
  document.addEventListener("click", outRetry, true);
  document.addEventListener("keydown", e => { if (e.key === "Enter") outRetry(); }, true);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && (paused || Date.now() - last > 30000)) tick();
  });
  // Fortnox nås inte: röd remsa överst på alla sidor – sedan när och hur gamla siffrorna är. "Dölj" gäller fliken tills läget ändras.
  let fxEl = null;
  function fxDown(f) {
    let gone = ""; try { gone = sessionStorage.getItem("psFxDownHidden") || ""; } catch (e) {}
    const key = f ? f.since : "";
    if (!f || gone === key) { if (fxEl) { fxEl.remove(); fxEl = null; } pad(); return; }
    if (!fxEl) { fxEl = document.createElement("div"); fxEl.id = "psFxDown"; fxEl.setAttribute("role", "alert"); document.body.appendChild(fxEl); }
    fxEl.innerHTML = `⚠ ${esc(f.text)}<small>${esc(f.kind || "")}. Det du ser kan vara inaktuellt – kontrollera i Fortnox innan du lovar något.</small><button type="button" title="Dölj tills läget ändras">Dölj</button>`;
    fxEl.querySelector("button").onclick = () => { try { sessionStorage.setItem("psFxDownHidden", key); } catch (e) {} fxEl.remove(); fxEl = null; pad(); };
    pad();
  }
  // sidan flyttas ned lika mycket som remsan är hög, så att sidhuvud och meny inte döljs
  let padOrig = null, padBase = 0;
  function pad() {
    const b = document.body;
    if (padOrig === null) { if (!fxEl) return; padOrig = b.style.paddingTop || ""; padBase = parseFloat(getComputedStyle(b).paddingTop) || 0; }
    b.style.paddingTop = fxEl ? (padBase + fxEl.offsetHeight) + "px" : padOrig;
  }
  window.addEventListener("resize", () => { if (fxEl) pad(); });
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
