// Gemensam meny på alla sidor: knappen "☰ Meny" öppnar en panel med allt du har behörighet till, grupperat och sökbart.
// Mattias 2026-12-07: "sidan är lite svår navigerad". Menyn ersätter inget – flikar och knappar finns kvar – men ger en
// och samma väg till allt, oavsett vilken sida man står på. Kortkommando: Ctrl+K (eller / när man inte skriver i ett fält).
(function () {
  if (window.__psNav || window.top !== window) return; window.__psNav = 1;
  const A = "/?app=1#";
  const MENU = [
    ["Start", [
      ["Min arbetsyta", "/admin/my-workspace", "manage_users", "Beslut som väntar på dig, senaste ändringar och status"],
      ["Kontrollcenter", "/admin/kontrollcenter", "calls calls_admin sale manage_users", "Det som behöver ses över idag: ordrar som avviker, ringlistan, uppföljningar"]]],
    ["Lager", [
      ["Lager", A + "stock", "stock_view manage_stock", "Artiklar och saldon, ta ut och lägg in"],
      ["Priser", A + "prices", "manage_stock", "Inköpspriser per artikel"],
      ["Inventering", A + "report", "inventory_admin", "Inventeringsrapport och avstämning"],
      ["Ändringslogg", A + "log", "view_log", "Vem ändrade vad och när"],
      ["Kategorier", A + "cats", "manage_stock", "Kategorier och säkerhetskopia"],
      ["Plocklista", "/plocklista", "calls calls_admin sale manage_stock manage_users", "Vad som ska plockas per avgångsdag – ur Portalens kopia, fungerar även när Fortnox är nere"],
      ["Produktionsprognos", "/admin/prognos", "forecast mgmt_view manage_stock calls_admin manage_users", "Förväntad utleverans per artikel och dag"],
      ["Produktionsbesked", "/prodbesked", "prod_commit forecast sale calls calls_admin mgmt_view manage_stock manage_users", "Hur mycket som får säljas per artikel och leveransvecka – produktionens besked mot bokat och prognos"]]],
    ["Recept", [
      ["Recept", A + "recipes", "rec_view rec_edit rec_ingredients", "Recept och kalkyler"],
      ["Ingredienser", A + "ingredients", "rec_ingredients", "Ingredienser och priser"],
      ["Att komplettera", A + "ingmissing", "rec_ingredients", "Ingredienser som saknar uppgifter"]]],
    ["Sälj", [
      ["Idag", A + "today", "sale", "Dagens försäljning och läge"],
      ["Ringlista", "/ringlista", "calls calls_admin sale", "Dagens kunder att ringa, leveransformer och statistik"],
      ["Säljmöte", "/saljmote", "sale calls calls_admin mgmt_view manage_users", "Veckans säljmöte på en sida: förra veckans försäljning, kampanjer, produktionsbesked, listningar, ärenden, marknadsplan, överskott – och beslut med ansvarig"],
      ["Säljaraktivitet", "/ringlista#aktivitet", "calls calls_admin sale", "Öppnade kunder, ordrar och ordervärde per säljare"],
      ["Kampanjer", "/kampanj", "calls calls_admin sale mgmt_view manage_users", "Lägg upp kampanjer och följ upp kampanjförsäljningen per vecka, kedja, kund och säljare"],
      ["Kampanjkalkyl", "/kampanjkalkyl", "profit", "Lönar sig kampanjen? Kampanjpris och volymer mot produktkostnad: bruttovinst, bidrag, nollpunkt och extra kg"],
      ["Beställ kampanjer", "/bestallning", "calls calls_admin sale mgmt_view manage_users", "Lägg kampanjorder åt en kund: alla kommande kampanjer, varor per leveransdag, mejlas till orderkontoret"],
      ["Direktorder", "/direktorder", "calls calls_admin sale mgmt_view manage_users", "Skriv in en order på en kund – sparas i Portalen och mejlas till orderkontoret"],
      ["Shoppen", "/shoppen", "calls calls_admin sale mgmt_view manage_users", "Hela sortimentet för en kund – favoriter, kundvagn och förslag på merförsäljning"],
      ["Överskott", "/overskott", "calls calls_admin sale mgmt_view manage_users", "Begränsat antal till lägsta pris – kunderna ser det på Beställ kampanjer och beställer som direktorder"],
      ["Prislista", "/prislista", "calls calls_admin sale mgmt_view manage_users", "Aktuella priser per prislista (ICA, Coop …): PDF, Excel och mejl till kund"],
      ["Ordermejl", "/ordermejl", "calls calls_admin sale manage_users", "Klistra in en kunds mejl och få ett orderförslag"],
      ["Marknadsplan", "/marknad", "mkt_plan sale calls calls_admin mgmt_view manage_users", "Kampanjer, demos, lanseringar och utskick per vecka – med uppföljning mot försäljningen"],
      ["Ärenden", "/arenden", "calls calls_admin sale quality_admin mgmt_view manage_users", "Reklamationer och leveransavvikelser: ägare, uppföljning, vad kunden väntar på"],
      ["Listningar", "/listningar", "calls calls_admin sale mgmt_view manage_users", "Bekräftade listningar per butik och artikel: första order, återköp och butiker som är sena"],
      ["Säljinsikter", A + "insights", "sale", "Mönster, tapp och möjligheter per kund"],
      ["Kunder", A + "customers", "sale", "Kundregister, kedjor och kundansvar"],
      ["Säljare", A + "sellers", "sale", "Säljare och referenser"],
      ["Rabatter", A + "discounts", "sale", "Rabatter per kund och säljare"],
      ["Erbjudanden", A + "offers", "sale", "Aktuella erbjudanden"],
      ["Dölj skärmarna", "/dolj#status", "display_admin mgmt_view manage_users", "Visa bara loggan på alla skärmar när besökare kommer"]]],
    ["Ekonomi och ledning", [
      ["Ledning", "/admin/ledning", "mgmt_view", "Nyckeltal, orderingång och fakturerat"],
      ["Budget och prognos", "/admin/budget", "mgmt_view budget_admin", "Budget, utfall och prognos"],
      ["Lönsamhet", "/admin/lonsamhet", "profit", "Bruttovinst, möjligheter, toppprodukter, bokföring"],
      ["Fakturerad försäljning", "/admin/forsaljning", "mgmt_view fx_invoices profit", "Avstämning per månad, faktura för faktura"],
      ["El och frakt", "/admin/lonsamhet#elfrakt", "profit", "Peka ut leverantörer, kostnad per månad"],
      ["Datapaket för AI", "/admin/lonsamhet#datapaket", "profit", "En fil med siffror att ladda upp i t.ex. Grok"]]],
    ["Kvalitet", [
      ["HACCP-planer", "/admin/kvalitet/planer", "quality_admin manage_users", "Granska planerna punkt för punkt och fastställ utgåvor"],
      ["HACCP-pärmen", "/admin/kvalitet", "quality_admin manage_users", "Inventering, granskningspunkter och dokumentregister"]]],
    ["Systemadministration", [
      ["Systemadministration", "/admin/system", "manage_users", "Alla inställningar på ett ställe, sökbart"],
      ["E-postinställningar", "/?app=1&open=epost#offers", "manage_users", "Konto som order, erbjudanden och prislistor mejlas från"],
      ["AI-inställningar", "/?app=1&open=ai#insights", "manage_users", "Claude, Grok eller OpenAI: nycklar, modell, dygnsgräns och avstängning"],
      ["MCP-anslutningar", "/admin/mcp", "manage_users", "ChatGPT, Grok och Claude läser Portalen: anslutningar, nycklar, behörigheter, logg"],
      ["Skärmar och mål", A + "screens", "display_admin budget_admin", "Informationsskärmar, temperaturskylt och budget"],
      ["Fortnox", A + "fortnox", "manage_users manage_stock rec_ingredients rec_edit calls_admin fx_invoices fx_customers", "Anslutning, hämtning och register"],
      ["Användare och behörigheter", A + "users", "manage_users", "Användare, grupper och behörighetsöversikt"],
      ["Kundinloggningar", "/admin/kundinloggningar", "calls_admin mgmt_view manage_users", "Kundernas inloggningar till beställningssidan: skapa, nytt lösenord, stäng av, e-post för utskick"],
      ["Systemöversikt", "/admin/systemoversikt", "manage_users", "Hela systemet på en sida: funktioner, dataflöden, Fortnox, behörigheter, säkerhet och moduler"],
      ["Utvecklingscenter", "/admin/development", "manage_users", "Vad som är byggt, testat och på gång"],
      ["Drift och omstart", "/admin/development#drift", "manage_users", "Säkerhetskopior, programfiler och Starta om nu"]]]];
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const css = document.createElement("style");
  css.textContent = `#psNavB{display:inline-flex;align-items:center;gap:6px;font:600 14px system-ui,sans-serif;padding:8px 12px;border-radius:10px;border:1px solid rgba(128,140,160,.45);background:rgba(128,140,160,.12);color:inherit;cursor:pointer;white-space:nowrap}
#psNavB:hover{background:rgba(128,140,160,.25)}#psNavB.fix{position:fixed;left:10px;top:10px;z-index:8999;background:#161d29;color:#e6edf3}
#psNavO{position:fixed;top:0;right:0;bottom:0;left:0;z-index:9500;background:rgba(5,9,15,.55)}#psNavO.hidden{display:none}
#psNavP{position:absolute;left:0;top:0;bottom:0;width:min(430px,94vw);background:#131a26;color:#e6edf3;font:14px system-ui,sans-serif;display:flex;flex-direction:column;box-shadow:6px 0 30px rgba(0,0,0,.45)}
#psNavP header{all:unset;display:flex;gap:8px;align-items:center;padding:14px 14px 10px}#psNavP header b{font-size:17px;flex:1}
#psNavP input{width:100%;box-sizing:border-box;padding:10px 12px;border-radius:10px;border:1px solid rgba(255,255,255,.18);background:#0d131d;color:#e6edf3;font:15px system-ui,sans-serif}
#psNavP .q{padding:0 14px 10px}#psNavL{overflow:auto;padding:0 8px 16px;flex:1}
#psNavL h4{margin:14px 8px 4px;font:700 11px system-ui,sans-serif;letter-spacing:.08em;text-transform:uppercase;color:#8ea0b8}
#psNavL a{display:block;padding:8px 10px;border-radius:9px;color:#e6edf3;text-decoration:none}#psNavL a:hover,#psNavL a.sel{background:rgba(124,183,255,.16)}
#psNavL a.cur{border-left:3px solid #7cb7ff;background:rgba(124,183,255,.08)}#psNavL a span{display:block;font-size:12px;color:#8ea0b8;margin-top:1px}
#psNavP .th{all:unset;cursor:pointer;padding:6px 11px;border-radius:99px;font-size:13px;border:1px solid rgba(255,255,255,.18);color:#e6edf3}#psNavP .th:hover{background:rgba(255,255,255,.08)}
#psNavP .x{all:unset;cursor:pointer;padding:4px 10px;border-radius:8px;font-size:20px;color:#8ea0b8}#psNavP .x:hover{background:rgba(255,255,255,.08)}
#psNavP .k{text-transform:none;letter-spacing:0;font-size:11px;color:#8ea0b8;padding:8px 16px;border-top:1px solid rgba(255,255,255,.08)}
@media print{#psNavB,#psNavO{display:none!important}}`;
  document.head.appendChild(css);
  const btn = document.createElement("button"); btn.id = "psNavB"; btn.type = "button"; btn.innerHTML = "☰ Meny"; btn.title = "Öppna menyn (Ctrl+K)"; btn.setAttribute("aria-haspopup", "dialog");
  const ov = document.createElement("div"); ov.id = "psNavO"; ov.className = "hidden";
  ov.innerHTML = `<div id="psNavP" role="dialog" aria-label="Meny"><header><b>Meny</b><button class="th" type="button" id="psNavT" title="Byt mellan ljust och mörkt utseende"></button><button class="x" type="button" aria-label="Stäng">×</button></header><div class="q"><input type="search" id="psNavQ" placeholder="Sök sida, t.ex. priser, ringlista, haccp…" autocomplete="off"></div><div id="psNavL"></div><div class="k">Ctrl+K öppnar menyn · pilarna och Enter väljer · Esc stänger</div></div>`;
  // Ljust eller mörkt utseende: sparas per webbläsare (ps_theme). Sidorna sätter data-theme redan i <head> så att det inte blinkar.
  const theme = () => document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  const tBtn = ov.querySelector("#psNavT"), tDraw = () => { tBtn.textContent = theme() === "dark" ? "☀ Ljust läge" : "☾ Mörkt läge"; };
  tBtn.onclick = () => { const t = theme() === "dark" ? "light" : "dark"; document.documentElement.dataset.theme = t; try { localStorage.setItem("ps_theme", t); } catch (e) {} tDraw(); };
  tDraw();
  let perms = null, sel = 0, shown = [];
  const here = () => location.pathname + (location.pathname === "/" ? "?app=1" : "") + location.hash;
  const recent = () => { try { return JSON.parse(localStorage.getItem("psNavRecent") || "[]"); } catch (e) { return []; } };
  const remember = href => { try { localStorage.setItem("psNavRecent", JSON.stringify([href, ...recent().filter(x => x !== href)].slice(0, 5))); } catch (e) {} };
  const can = p => perms && p.split(" ").some(x => perms.includes(x));
  function draw() {
    const q = ov.querySelector("#psNavQ").value.trim().toLowerCase(), cur = here();
    const groups = MENU.map(([g, items]) => [g, items.filter(i => can(i[2]) && (!q || (i[0] + " " + i[3] + " " + g).toLowerCase().includes(q)))]).filter(g => g[1].length);
    const all = groups.flatMap(g => g[1]), rec = q ? [] : recent().map(h => MENU.flatMap(g => g[1]).find(i => i[1] === h)).filter(i => i && can(i[2]));
    shown = [...rec, ...all]; sel = Math.min(sel, Math.max(0, shown.length - 1));
    const row = (i, n) => `<a href="${esc(i[1])}" data-n="${n}" class="${n === sel && q ? "sel" : ""} ${cur === i[1] || (i[1].startsWith(A) && location.pathname === "/" && location.hash === "#" + i[1].slice(A.length)) ? "cur" : ""}">${esc(i[0])}<span>${esc(i[3])}</span></a>`;
    let n = 0;
    ov.querySelector("#psNavL").innerHTML = (rec.length ? `<h4>Senast använda</h4>` + rec.map(i => row(i, n++)).join("") : "") + groups.map(([g, items]) => `<h4>${esc(g)}</h4>` + items.map(i => row(i, n++)).join("")).join("") || `<div style="padding:16px;color:#8ea0b8">Ingen sida matchar sökningen.</div>`;
  }
  function open() { ov.classList.remove("hidden"); const q = ov.querySelector("#psNavQ"); q.value = ""; sel = 0; draw(); setTimeout(() => q.focus(), 30); }
  function close() { ov.classList.add("hidden"); btn.focus(); }
  function go(i) { if (!i) return; remember(i[1]); close(); const same = i[1].startsWith(A) && location.pathname === "/" && new URLSearchParams(location.search).has("app"); if (same) location.hash = i[1].slice(A.length); else location.href = i[1]; }
  btn.onclick = open;
  ov.addEventListener("click", e => { if (e.target === ov || e.target.closest(".x")) return close(); const a = e.target.closest("a[data-n]"); if (a) { e.preventDefault(); go(shown[+a.dataset.n]); } });
  ov.addEventListener("input", () => { sel = 0; draw(); });
  document.addEventListener("keydown", e => {
    const typing = /^(input|textarea|select)$/i.test((e.target.tagName || "")) || e.target.isContentEditable;
    if (ov.classList.contains("hidden")) { if (perms && ((e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing))) { e.preventDefault(); open(); } return; }
    if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); sel = (sel + (e.key === "ArrowDown" ? 1 : shown.length - 1)) % Math.max(1, shown.length); ov.querySelectorAll("a[data-n]").forEach(a => a.classList.toggle("sel", +a.dataset.n === sel)); const s = ov.querySelector("a.sel"); if (s) s.scrollIntoView({ block: "nearest" }); }
    else if (e.key === "Enter" && shown.length) { e.preventDefault(); go(shown[sel]); }
  });
  function place() {
    if (document.body.contains(btn)) return;
    const head = document.querySelector(".ps-head") || document.querySelector("#app header .hbar") || document.querySelector(".wrap > header");
    if (head) head.insertBefore(btn, head.firstChild); else { btn.classList.add("fix"); document.body.appendChild(btn); }
    document.body.appendChild(ov);
  }
  // "Till toppen" på alla sidor med menyn (Mattias 2026-12-08: slippa rulla upp på långa sidor som Drift och omstart)
  function topBtn() {
    if (document.getElementById("psTop")) return;
    const t = document.createElement("button"); t.id = "psTop"; t.type = "button"; t.textContent = "↑ Till toppen"; t.title = "Till toppen av sidan";
    t.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:900;display:none;font:600 14px/1 inherit;padding:11px 15px;border-radius:999px;border:1px solid rgba(0,0,0,.18);background:#1d1d1b;color:#fff;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.28)";
    t.onclick = () => { try { window.scrollTo({ top: 0, behavior: "smooth" }); } catch (e) { window.scrollTo(0, 0); } };
    document.body.appendChild(t);
    const upd = () => { t.style.display = (window.pageYOffset || document.documentElement.scrollTop || 0) > 500 ? "block" : "none"; };
    window.addEventListener("scroll", upd, { passive: true }); upd();
    const st = document.createElement("style"); st.textContent = "@media print{#psTop{display:none!important}}"; document.head.appendChild(st);
  }
  async function init() {
    try { const r = await fetch("/api/me", { headers: { "X-Requested-With": "lagerapp" }, credentials: "same-origin" }); if (r.ok) { const d = await r.json(); perms = d.perms || (d.user && d.user.perms) || []; } } catch (e) {}
    if (perms) place(); else setTimeout(init, 4000);   // inte inloggad än – försök igen
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => { topBtn(); init(); }); else { topBtn(); init(); }
})();
