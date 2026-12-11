/* Fortnox-vyn: anslutning, artiklar, koppling till lagret, leverantörsfakturor och kunder (bara läsning). */
(function () {
  "use strict";
  const F = { st: {}, tab: null, arts: [], items: [], inv: null, cust: [], poll: null, linkFilter: "all", sel: new Set(), src: "register", target: "stock" };
  const myPrice = i => F.target === "recipe" ? (i.recipe_price != null ? i.recipe_price : i.price) : i.price;
  const n2 = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const n0 = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 2 });
  const money = v => v == null ? "–" : n2.format(v);
  const tabsFor = () => {
    const t = [];
    if (canAny("manage_users manage_stock rec_ingredients")) t.push("articles");
    if (can("manage_stock")) t.push("link", "sales");
    if (canAny("rec_edit manage_users")) t.push("reclink");
    if (canAny("manage_users manage_stock calls_admin")) t.push("artkind");
    if (can("fx_invoices")) t.push("invoices");
    if (can("fx_customers")) t.push("customers");
    if (can("manage_users")) t.push("conn");
    return t;
  };

  window.openFortnox = async function () {
    F.allItems = null;
    if (!state.cats.length && canAny("stock_view manage_stock")) { try { await loadCats(); } catch {} }
    await loadStatus();
    const tabs = tabsFor();
    $$("#fxTabs button").forEach(b => b.classList.toggle("hidden", !tabs.includes(b.dataset.fx)));
    if (!F.tab || !tabs.includes(F.tab)) F.tab = (!F.st.connected || F.st.scope_fail) && tabs.includes("conn") ? "conn" : tabs[0];
    $("#fxSyncBtn").classList.toggle("hidden", !F.st.connected || !canAny("manage_users manage_stock rec_ingredients"));
    showTab(F.tab);
  };
  async function loadStatus() {
    F.st = await api("/api/fortnox/status");
    renderBar();
    if (F.st.running && !F.poll) F.poll = setInterval(pollSync, 2500);
  }
  function renderBar() {
    const s = F.st, bar = $("#fxBar");
    bar.classList.remove("hidden");
    if (s.running) { bar.className = "invbar open"; bar.innerHTML = `<span class="spinner" style="width:18px;height:18px;margin:0;border-width:2px"></span><span><b>Hämtar från Fortnox…</b> ${esc(s.progress || "")}</span>`; return; }
    if (!s.connected) { bar.className = "invbar"; bar.innerHTML = `<span><b>Inte kopplad till Fortnox.</b> ${s.can_admin ? "Gå till <i>Anslutning</i> för att koppla." : "En administratör behöver koppla appen till Fortnox."}</span>`; return; }
    bar.className = s.last_error ? "invbar" : "invbar open";
    bar.innerHTML = `<span><b>Kopplad${s.company ? " till " + esc(s.company) : ""}</b> · senast hämtat ${s.last_sync ? esc(s.last_sync.slice(0, 16)) : "aldrig"} · ${s.articles} artiklar · ${s.customers} kunder · ${s.invoices} leverantörsfakturor${s.orders ? ` · ${s.orders} ordrar` : ""}${s.files ? ` · ${s.files} fakturabilder` : ""}${s.sales_on ? " · <b>försäljning dras av</b>" : ""}</span>
      ${s.last_error ? `<span class="badline" style="flex-basis:100%">⚠ ${esc(s.last_error)}</span>` : ""}
      ${s.scope_fail ? `<span class="badline" style="flex-basis:100%">⚠ Fortnox nekade senaste försöket att koppla om (invalid_scope) – se rutan under <i>Anslutning</i>. Den nuvarande kopplingen fungerar som förut.</span>` : ""}`;
  }
  async function pollSync() {
    if (!state.me) { clearInterval(F.poll); F.poll = null; return; }   // utloggad: sluta fråga servern
    try { await loadStatus(); } catch { return; }
    if (!F.st.running) { clearInterval(F.poll); F.poll = null; toast(F.st.last_error ? "Hämtningen klar, med fel – se ovan" : "Hämtningen från Fortnox är klar", !!F.st.last_error); F.arts = []; showTab(F.tab); }
  }
  $("#fxSyncBtn").onclick = async () => {
    try { await api("/api/fortnox/sync", { method: "POST" }); await loadStatus(); if (!F.poll) F.poll = setInterval(pollSync, 2500); }
    catch (err) { toast(err.message, true); }
  };
  $("#fxTabs").onclick = e => { const b = e.target.closest("[data-fx]"); if (b) showTab(b.dataset.fx); };

  async function showTab(t) {
    F.tab = t;
    $$("#fxTabs button").forEach(b => b.classList.toggle("on", b.dataset.fx === t));
    const body = $("#fxBody");
    body.innerHTML = `<div class="empty">Laddar…</div>`;
    try {
      if (t === "conn") renderConn();
      else if (t === "articles") { await loadArts(); renderArticles(); }
      else if (t === "link") { await loadArts(); F.items = await api("/api/items"); renderLink(); }
      else if (t === "reclink") { F.rl = await api("/api/rec/fx-links"); renderRecLink(); }
      else if (t === "artkind") { F.ak = await api("/api/artikeltyp"); renderArtKind(); }
      else if (t === "invoices") await loadInvoices();
      else if (t === "customers") { F.cust = await api("/api/fortnox/customers"); renderCustomers(); }
      else if (t === "sales") {
        [F.sales, F.saleLinks] = await Promise.all([api("/api/fortnox/sales"), api("/api/fortnox/sale-links")]);
        if (!F.allItems) F.allItems = await api("/api/items");
        await loadArts(); renderSales();
      }
    } catch (err) { body.innerHTML = `<div class="card pad badline">${esc(err.message)}</div>`; }
  }
  async function loadArts() { if (!F.arts.length) F.arts = await api("/api/fortnox/articles"); }
  const artByNr = nr => F.arts.find(a => a.article_number === nr);
  const artLabel = a => `${a.article_number} – ${a.description}`;
  const parseArt = v => { v = (v || "").trim(); if (!v) return ""; const nr = v.split(" – ")[0].trim(); return artByNr(nr) ? nr : null; };

  // ======================================================================= anslutning
  document.addEventListener("click", async e => {
    if (!e.target.closest("#fxScopeTest")) return;
    const box = $("#fxScopeRes"); box.innerHTML = `<div class="small muted">Provar varje behörighet mot Fortnox…</div>`;
    try { const r = await api("/api/fortnox/behorigheter", { method: "POST" });
      box.innerHTML = `<table class="crtbl" style="margin-top:8px">${r.results.map(x => `<tr><td>${x.ok ? "✅" : "❌"} <b>${esc(x.name)}</b>${x.selected ? "" : ` <span class="muted small">(ej ikryssad här)</span>`}</td><td class="small">${esc(x.detail || (x.ok ? "OK" : ""))}</td></tr>`).join("")}</table><div class="small" style="margin-top:6px">${esc(r.advice)}</div>`; }
    catch (err) { box.innerHTML = `<div class="small" style="color:var(--out)">${esc(err.message)}</div>`; }
  });
  // Fortnox nekade senaste kopplingen (invalid_scope): visa varför och hur man kommer vidare tills det är löst
  const SCOPE_SV = { article: "Artikel", customer: "Kund", supplierinvoice: "Leverantörsfaktura", connectfile: "Filkoppling", archive: "Arkivplats", bookkeeping: "Bokföring",
    order: "Order", invoice: "Faktura", price: "Pris", settings: "Inställningar", companyinformation: "Företagsinformation" };
  function scopeWarn(s) {
    if (!s.scope_fail) return "";
    const nw = (s.scopes_new || []).map(k => SCOPE_SV[k] || k), ok = s.scopes_ok || [];
    const canRestore = ok.length && ((s.scopes || []).length !== ok.length || (s.scopes || []).some(k => !ok.includes(k)));
    return `<div class="card pad" style="margin-top:10px;border:2px solid var(--danger)">
      <b style="color:var(--danger)">Fortnox nekade kopplingen ${esc((s.scope_fail || "").slice(0, 16).replace("T", " "))}</b> <span class="small muted">(felkod invalid_scope)</span>
      <div class="small" style="margin-top:6px">Någon av de ikryssade behörigheterna finns inte på integrationen i Fortnox. ${nw.length ? `Sedan senaste lyckade kopplingen har du kryssat i: <b>${nw.map(esc).join(", ")}</b>.` : "Vilken det är vet appen inte (senaste lyckade kopplingen gjordes före 2026-12-04) – bocka ur den du lade till senast."}
        ${s.connected ? "<br>Den nuvarande kopplingen fungerar som förut – hämtningen fortsätter med de behörigheter som godkändes senast." : ""}</div>
      <div class="small" style="margin-top:6px"><b>Två sätt att komma vidare:</b><br>
        1) Lägg till ${nw.length ? nw.map(esc).join(" och ") : "behörigheten"} på integrationen i <i>Fortnox Developer Portal</i> (Mina appar → appen → Behörigheter), spara där och tryck sedan <i>Koppla om</i> här.<br>
        2) Eller gå tillbaka till behörigheterna som fungerade${ok.length ? ` (${ok.map(k => esc(SCOPE_SV[k] || k)).join(", ")})` : ""}.</div>
      ${canRestore ? `<button type="button" class="btn sm" id="fxScopeRestore" style="margin-top:8px;max-width:100%;white-space:normal;text-align:left">Återställ till senast godkända behörigheter</button>` : ""}
      <div class="small muted" style="margin-top:6px">Att trycka Koppla om igen utan att ändra något ger samma fel.</div></div>`;
  }
  function bindScopeWarn() {
    const box = $("#fxScopeWarn"); if (!box) return;
    box.innerHTML = scopeWarn(F.st);
    $$(".fxNewScope").forEach(x => x.remove());
    if (F.st.scope_fail) (F.st.scopes_new || []).forEach(k => { const m = $(`[data-scope="${k}"]`)?.parentNode.querySelector(".muted"); if (m) m.insertAdjacentHTML("beforeend", ` <span class="fxNewScope" style="color:var(--danger);font-weight:600;white-space:nowrap">· ej godkänd av Fortnox</span>`); });
    const b = $("#fxScopeRestore");
    if (b) b.onclick = async () => {
      try { F.st = await api("/api/fortnox/settings", { method: "PUT", body: { scopes: F.st.scopes_ok } }); toast("Behörigheterna är återställda till de som Fortnox godkände senast"); renderConn(); }
      catch (err) { toast(err.message, true); }
    };
  }
  function renderConn() {
    const s = F.st, auto = location.origin + "/api/fortnox/callback", manual = !!s.redirect, redirect = s.redirect || auto;
    $("#fxBody").innerHTML = `<div class="repgrid"><div class="card pad">
      <h3>Anslutning till Fortnox</h3>
      ${s.test_company ? `<div class="small" style="margin:6px 0 10px;padding:8px 10px;border-left:4px solid #e8a400;background:rgba(232,164,0,.08)">
        <b>Testkopian:</b> kopplas bara till övningsföretaget. Petterssons riktiga Fortnox stoppas alltid.
        ${s.test_company.approved_db ? `<div>Godkänt övningsföretag: databas <b>${esc(s.test_company.approved_db)}</b></div>` : ""}
        ${s.test_company.candidate_db ? `<div style="margin-top:6px">Senast nekat: <b>${esc(s.test_company.candidate_name || "")}</b> (databas ${esc(s.test_company.candidate_db)}).
          Är det ditt övningsföretag? <button type="button" class="btn sm" id="fxApproveTest">Godkänn som övningsföretag</button></div>` : ""}</div>` : ""}
      <p class="lead">${s.connected ? `<span class="okline">✓ Kopplad${s.company ? " till " + esc(s.company) : ""}</span> sedan ${esc((s.connected_at || "").slice(0, 16))}` : "Görs en gång. Du behöver vara systemadministratör i Fortnox."}</p>
      <ol class="steps">
        <li><b>Välj vad appen ska läsa.</b> Exakt samma behörigheter måste vara ikryssade i integrationen i Fortnox utvecklarportal, annars svarar Fortnox <i>unexpected scope</i>.
          <div style="display:grid;gap:4px;margin-top:8px">${[["article", "Artikel", "artiklar och priser"], ["customer", "Kund", "kundregistret"], ["supplierinvoice", "Leverantörsfaktura", "leverantörsfakturor (kräver licensen Bokföring)"], ["connectfile", "Filkoppling", "vilka bilder som hör till leverantörsfakturorna"], ["archive", "Arkivplats", "själva fakturabilderna (behövs ihop med Filkoppling)"], ["bookkeeping", "Bokföring", "kontoplanen, så att kontonas namn visas på fakturaraderna"], ["order", "Order", "kundordrar, för att dra av försäljning från lagret (kräver licensen Order)"], ["invoice", "Faktura", "kundfakturor och kreditfakturor – fakturerad nettoförsäljning, budget och prognos"], ["price", "Pris", "kundernas prislistor, för att räkna rabatt mot kundens ordinarie pris"], ["settings", "Inställningar", "leveranssätten – ringlistans leveransformer hämtas därifrån"], ["companyinformation", "Företagsinformation", "företagsnamnet, valfritt"]]
            .map(([k, n, d]) => `<label class="chk" style="color:var(--ink)"><input type="checkbox" data-scope="${k}" ${(s.scopes || []).includes(k) ? "checked" : ""}> <b>${n}</b> <span class="muted">– ${d}</span></label>`).join("")}</div>
          <div id="fxScopeWarn">${scopeWarn(s)}</div>
          <div class="small muted" style="margin-top:6px">I utvecklarportalen: välj också att integrationen bara får aktiveras av <i>administratör</i> (servicekonto).</div></li>
        <li><b>Returadress</b> (Redirect URI på fliken Oauth i integrationen).
          <div style="display:grid;gap:6px;margin-top:8px">
            <label class="chk" style="color:var(--ink)"><input type="radio" name="fxMode" value="https" ${manual ? "checked" : ""}> <span><b>En https-adress ni har</b>, till exempel er hemsida <span class="muted">(rekommenderas, fungerar alltid)</span></span></label>
            <label class="chk" style="color:var(--ink)"><input type="radio" name="fxMode" value="auto" ${manual ? "" : "checked"}> <span>Appens egen adress <span class="muted">(fungerar bara om Fortnox godtar den)</span></span></label>
          </div>
          <div id="fxHttpsBox" class="${manual ? "" : "hidden"}" style="margin-top:8px">
            <input type="text" id="fxRedirIn" placeholder="https://www.ditt-foretag.se/" value="${esc(s.redirect || "")}">
            <div class="small muted" style="margin-top:4px">Skriv in exakt samma adress i fältet <i>Redirect URI</i> i Fortnox. Vad som visas på sidan spelar ingen roll.</div>
          </div>
          <div id="fxAutoBox" class="${manual ? "hidden" : ""}">${/^http:\/\/localhost[:/]/.test(location.origin + "/") ? "" : `<div class="small" style="margin:6px 0;color:var(--danger)">Fortnox godtar bara http för <b>localhost</b>. Öppna appen på servern via <b>http://localhost:${location.port || 80}</b> och koppla därifrån, eller välj https-alternativet ovan.</div>`}<div class="copybox"><span style="flex:1" id="fxRedirect">${esc(auto)}</span><button type="button" class="btn sm" id="fxCopy">Kopiera</button></div></div></li>
        <li><b>Klistra in nycklarna</b> från integrationen:
          <label class="f" style="margin-top:8px">Client ID<input type="text" id="fxCid" value="${esc(s.client_id || "")}" autocomplete="off"></label>
          <label class="f">Client Secret<input type="password" id="fxSec" placeholder="${s.has_secret ? "•••••••• (sparad – lämna tomt för att behålla)" : ""}" autocomplete="new-password"></label>
          <button type="button" class="btn" id="fxSave">Spara</button></li>
        <li><b>Koppla</b>: ${manual ? "Fortnox öppnas i en ny flik. Logga in och godkänn. Du hamnar sedan på er https-sida. <b>Kopiera hela adressen</b> i adressfältet och klistra in den här nedanför." : "du skickas till Fortnox, loggar in och godkänner. Sedan kommer du tillbaka hit och hämtningen startar."}
          <div class="rowbtns" style="margin-top:8px"><button type="button" class="btn primary" id="fxConnect" ${s.has_client ? "" : "disabled"}>${s.connected ? "Koppla om" : "Koppla till Fortnox"}</button>
          ${s.connected ? `<button type="button" class="btn danger" id="fxDisc">Koppla från</button>` : ""}</div>
          <div id="fxFinishBox" class="hidden" style="margin-top:12px">
            <label class="f">Klistra in adressen från webbläsaren efter godkännandet<input type="text" id="fxPaste" placeholder="https://www.ditt-foretag.se/?code=…&state=…"></label>
            <button type="button" class="btn primary" id="fxFinish">Slutför kopplingen</button>
            <div class="small muted" style="margin-top:4px">Koden gäller i 10 minuter.</div>
          </div></li>
      </ol>
      ${s.connected && can("manage_users") ? `<div style="margin-top:12px"><button type="button" class="btn" id="fxScopeTest">Testa behörigheterna</button><div id="fxScopeRes"></div></div>` : ""}
    </div>
    <div class="card pad"><h3>Hämtning</h3>
      <p class="lead">Appen hämtar artiklar, kunder och leverantörsfakturor från Fortnox. Inget skrivs tillbaka till Fortnox.</p>
      <label class="chk"><input type="checkbox" id="fxAuto" ${s.auto ? "checked" : ""}> Hämta automatiskt varje natt</label>
      <div class="sp">Första gången hämtas leverantörsfakturor ett år bakåt, och sedan bara nya och ändrade. Lagrets priser ändras aldrig automatiskt. Det gör du under <i>Koppla lagret</i>.</div>
    </div></div>`;
    $$("[name=fxMode]").forEach(r => r.onchange = async () => {
      const m = $("[name=fxMode]:checked").value;
      $("#fxHttpsBox").classList.toggle("hidden", m !== "https"); $("#fxAutoBox").classList.toggle("hidden", m !== "auto");
      if (m === "auto") { F.st = await api("/api/fortnox/settings", { method: "PUT", body: { redirect: "" } }); renderConn(); }
    });
    $("#fxRedirIn").onchange = async e => {
      try { F.st = await api("/api/fortnox/settings", { method: "PUT", body: { redirect: e.target.value } }); toast("Returadressen sparades"); renderConn(); }
      catch (err) { toast(err.message, true); }
    };
    $("#fxCopy").onclick = () => { navigator.clipboard?.writeText(auto).then(() => toast("Kopierat")).catch(() => { getSelection().selectAllChildren($("#fxRedirect")); }); };
    $("#fxApproveTest") && ($("#fxApproveTest").onclick = async () => {
      try { await api("/api/fortnox/testforetag", { method: "POST", body: {} }); toast("Godkänt – tryck Koppla om"); F.st = await api("/api/fortnox/status"); renderConn(); }
      catch (e) { toast(e.message, true); } });
    $("#fxSave").onclick = async () => {
      const sc = $$("[data-scope]").filter(c => c.checked).map(c => c.dataset.scope);
      try { F.st = await api("/api/fortnox/settings", { method: "PUT", body: { client_id: $("#fxCid").value, client_secret: $("#fxSec").value, scopes: sc } }); toast("Sparat"); renderConn(); }
      catch (err) { toast(err.message, true); }
    };
    $$("[data-scope]").forEach(c => c.onchange = async () => {
      const sc = $$("[data-scope]").filter(x => x.checked).map(x => x.dataset.scope);
      try { F.st = await api("/api/fortnox/settings", { method: "PUT", body: { scopes: sc } }); toast("Sparat – koppla igen för att ändringen ska gälla"); bindScopeWarn(); }
      catch (err) { toast(err.message, true); c.checked = !c.checked; }
    });
    bindScopeWarn();
    $("#fxConnect").onclick = async () => {
      try {
        const r = await api("/api/fortnox/connect", { method: "POST", body: { redirect_uri: auto } });
        if (r.manual) { window.open(r.url, "_blank"); $("#fxFinishBox").classList.remove("hidden"); $("#fxPaste").focus(); }
        else location.href = r.url;
      } catch (err) { toast(err.message, true); }
    };
    $("#fxFinish").onclick = async () => {
      try {
        const r = await api("/api/fortnox/finish", { method: "POST", body: { url: $("#fxPaste").value } });
        toast(r.message); await loadStatus(); if (!F.poll) F.poll = setInterval(pollSync, 2500); renderConn();
      } catch (err) { toast(err.message, true); }
    };
    if ($("#fxDisc")) $("#fxDisc").onclick = async () => {
      if (!confirm("Koppla från Fortnox? Hämtad data och kopplingar till lagret och recepten finns kvar.")) return;
      F.st = await api("/api/fortnox/disconnect", { method: "POST" }); toast("Frånkopplad"); renderBar(); renderConn();
    };
    $("#fxAuto").onchange = async e => { await api("/api/fortnox/settings", { method: "PUT", body: { auto: e.target.checked } }); toast("Sparat"); };
  }

  // ======================================================================= artiklar
  function renderArticles() {
    const prices = F.arts.length && "purchase_price" in F.arts[0];
    $("#fxBody").innerHTML = `<div class="toolbar"><div class="search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg><input type="search" id="faQ" placeholder="Sök artikelnummer eller benämning…"></div>
      <select id="faF" style="width:auto"><option value="">Alla aktiva</option><option value="linked">Kopplade</option><option value="unlinked">Ej kopplade</option><option value="inactive">Inaktiva i Fortnox</option></select></div>
      <div class="card"><table class="resp"><thead><tr><th>Artikel</th><th class="hide-m">Enhet</th>${prices ? `<th class="num">Inköpspris</th><th class="num hide-m">Senaste faktura</th><th class="num hide-m">Försäljningspris</th>` : ""}<th class="hide-m">Kopplad till</th></tr></thead><tbody id="faBody"></tbody></table></div>`;
    const draw = () => {
      const q = $("#faQ").value.trim().toLowerCase().split(/\s+/).filter(Boolean), f = $("#faF").value;
      const rows = F.arts.filter(a => (f === "inactive" ? !a.active : a.active) && q.every(t => (a.article_number + " " + a.description).toLowerCase().includes(t))
        && (f !== "linked" || a.items.length || a.ingredients.length) && (f !== "unlinked" || (!a.items.length && !a.ingredients.length)));
      $("#faBody").innerHTML = rows.slice(0, 500).map(a => `<tr><td class="c-main"><b>${esc(a.description)}</b><span class="sub">Art.nr ${esc(a.article_number)}</span></td>
        <td class="hide-m small">${esc(a.unit)}</td>
        ${prices ? `<td class="num m-right">${money(a.purchase_price)}</td><td class="num hide-m small">${a.last_invoice ? `${money(a.last_invoice.price)}<span class="sub">${esc(a.last_invoice.date)} · ${esc(a.last_invoice.supplier)}</span>` : "–"}</td><td class="num hide-m small">${money(a.sales_price)}</td>` : ""}

        <td class="small hide-m">${[...a.items.map(i => "Lager: " + esc(i.name)), ...a.ingredients.map(i => "Recept: " + esc(i.name))].join("<br>") || `<span class="muted">–</span>`}</td></tr>`).join("")
        || `<tr><td colspan="7" class="empty">${F.st.articles ? "Inga artiklar matchar" : "Inga artiklar hämtade ännu"}</td></tr>`;
    };
    $("#faQ").oninput = draw; $("#faF").onchange = draw; draw();
  }

  // ======================================================================= lösvikt eller paketerat
  // Valet sparas i Portalen nu och förs över till artikelns anteckning i Fortnox (TYP=LÖSVIKT / TYP=PAKETERAT) när ni är i drift (Mattias 2026-12-09).
  function renderArtKind() {
    const D = F.ak, K = D.kinds;
    $("#fxBody").innerHTML = `
      <div class="bulk" style="flex-wrap:wrap">
        <select id="akF" style="width:auto"><option value="all">Alla</option><option value="lv">Lösvikt</option><option value="kp">Paketerat</option><option value="own">Satta för hand</option><option value="note">Ska föras över till Fortnox</option></select>
        <div class="search" style="flex:1;min-width:180px;position:relative"><input type="search" id="akQ" placeholder="Sök artikel…"></div>
      </div>
      <div class="small muted" style="margin:0 0 8px" id="akSum"></div>
      <div class="card"><table class="resp"><thead><tr><th>Fortnox-artikel</th><th class="num hide-m">Fakturerat 12 mån</th><th>Lösvikt eller paketerat</th><th class="hide-m">Anteckning i Fortnox</th></tr></thead><tbody id="akBody"></tbody></table></div>`;
    const sum = () => { $("#akSum").textContent = `${D.rows.filter(r => r.kind === "lv").length} lösvikt · ${D.rows.filter(r => r.kind === "kp").length} paketerat · ${D.rows.filter(r => r.own).length} satta för hand. Utan val gäller regeln: LÖSVIKT/LV i benämningen → lösvikt; KP, PLB, "x 8 ST", PACK → paketerat; annars vikten (under 1,5 kg paketerat). Valet sparas i Portalen och förs över till anteckningen i Fortnox (TYP=…) när ni är i drift – inget skrivs till Fortnox nu.`; };
    const draw = () => {
      sum();
      const f = $("#akF").value, q = $("#akQ").value.trim().toLowerCase();
      const rows = D.rows.filter(r => (!q || (r.article + " " + r.description).toLowerCase().includes(q)) && (f === "all" || (f === "own" ? r.own : f === "note" ? r.own && r.note_missing : r.kind === f)));
      $("#akBody").innerHTML = rows.slice(0, 500).map(r => `<tr data-a="${esc(r.article)}"><td class="c-main"><b>${esc(r.description)}</b><span class="sub">Art.nr ${esc(r.article)} · ${esc(r.unit)}</span></td>
        <td class="num hide-m">${r.sales_kr ? n0.format(r.sales_kr) + " kr" : "–"}</td>
        <td><select data-k style="width:auto"><option value="">Automatiskt: ${esc(K[r.fortnox || r.rule])}${r.fortnox ? " (Fortnox)" : ""}</option>${Object.entries(K).map(([k, v]) => `<option value="${k}" ${r.own === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>
          ${r.own ? `<span class="small muted"> satt av ${esc(r.by || "")} ${esc((r.at || "").slice(0, 10))}</span>` : ""}</td>
        <td class="hide-m small"><code>${esc(r.note)}</code>${r.note_missing ? ` <span class="muted">– ${r.own ? "förs över vid drift" : "regeln"}</span>` : ` <span class="muted">– finns i Fortnox</span>`}</td></tr>`).join("")
        || `<tr><td colspan="4" class="empty">Inga artiklar</td></tr>`;
    };
    $("#akBody").addEventListener("change", async e => {
      const sel = e.target.closest("[data-k]"); if (!sel) return; const art = sel.closest("tr").dataset.a;
      try { await api("/api/artikeltyp", { method: "PUT", body: { items: [{ article: art, kind: sel.value || null }] } }); F.ak = await api("/api/artikeltyp"); Object.assign(D, F.ak); toast("Sparat"); draw(); }
      catch (err) { toast(err.message, true); }
    });
    $("#akF").onchange = draw; $("#akQ").oninput = draw; draw();
  }

  // ======================================================================= koppla recepten
  // Samma arbetssätt som Koppla lagret, men åt andra hållet: varje Fortnox-artikel som säljs får sitt recept (Mattias 2026-12-09).
  const recLabel = r => `${r.name} (#${r.id})`;
  const parseRec = v => { v = (v || "").trim(); if (!v) return 0; const m = v.match(/\(#(\d+)\)\s*$/); return m ? +m[1] : null; };
  function renderRecLink() {
    const D = F.rl;
    $("#fxBody").innerHTML = `
      <div class="bulk" style="flex-wrap:wrap">
        <select id="rlF" style="width:auto"><option value="unlinked">Ej kopplade</option><option value="sure">Har säkert förslag</option><option value="sugg">Har förslag</option><option value="linked">Kopplade</option><option value="all">Alla</option></select>
        <div class="search" style="flex:1;min-width:180px;position:relative"><input type="search" id="rlQ" placeholder="Sök artikel eller recept…"></div>
        <button type="button" class="btn sm primary" id="rlSure"></button>
      </div>
      <div class="small muted" style="margin:0 0 8px" id="rlSum"></div>
      <div class="card"><table class="resp"><thead><tr><th>Fortnox-artikel</th><th class="num hide-m">Fakturerat 12 mån</th><th>Recept</th><th class="num hide-m">Kg per såld enhet</th></tr></thead><tbody id="rlBody"></tbody></table></div>
      <datalist id="rlRecList">${D.recipes.map(r => `<option value="${esc(recLabel(r))}">${r.linked ? r.linked + " artiklar kopplade" : ""}</option>`).join("")}</datalist>`;
    const sumTxt = () => { const L = D.rows.filter(r => r.links.length).length;
      $("#rlSum").textContent = `${L} av ${D.rows.length} artiklar har recept · ${D.rows.filter(r => !r.links.length && r.suggestion && r.suggestion.sure).length} säkra förslag · kopplade artiklar står för ${n0.format(D.coverage_pct)} % av försäljningen (fakturerat sedan ${D.since}). Kopplingen ger kostnad i lönsamheten och kampanjkalkylen och färdigvarornas lagerpris.`; };
    const sure = () => D.rows.filter(r => !r.links.length && r.suggestion && r.suggestion.sure);
    const draw = () => {
      const f = $("#rlF").value, q = $("#rlQ").value.trim().toLowerCase();
      const rows = D.rows.filter(r => {
        if (q && !(r.article + " " + r.description + " " + r.links.map(l => l.name).join(" ") + " " + (r.suggestion ? r.suggestion.name : "")).toLowerCase().includes(q)) return false;
        if (f === "unlinked") return !r.links.length;
        if (f === "linked") return r.links.length;
        if (f === "sure") return !r.links.length && r.suggestion && r.suggestion.sure;
        if (f === "sugg") return !r.links.length && r.suggestion;
        return true;
      });
      const n = sure().length; $("#rlSure").textContent = `Koppla alla säkra förslag (${n})`; $("#rlSure").disabled = !n; sumTxt();
      $("#rlBody").innerHTML = rows.slice(0, 400).map(r => { const l = r.links[0], sg = r.suggestion;
        return `<tr data-a="${esc(r.article)}"><td class="c-main"><b>${esc(r.description)}</b><span class="sub">Art.nr ${esc(r.article)} · ${esc(r.unit)}${r.active ? "" : " · inaktiv i Fortnox"}</span></td>
          <td class="num hide-m">${r.sales_kr ? n0.format(r.sales_kr) + " kr" : "–"}</td>
          <td><input class="fxin" list="rlRecList" data-rec value="${l ? esc(recLabel({ id: l.recipe_id, name: l.name })) : ""}" placeholder="Sök recept…">
            ${r.links.length > 1 ? `<div class="small" style="color:var(--warn)">Kopplad till ${r.links.length} recept – det senast ändrade gäller. Välj ett för att rensa.</div>` : ""}
            ${!l && sg ? `<div><button type="button" class="sugg" data-sg="${sg.recipe_id}" title="${esc(sg.why)}">${sg.sure ? "Säkert: " : "Förslag: "}${esc(sg.name)}</button> <span class="small muted">${esc(sg.why)}</span></div>` : ""}</td>
          <td class="num hide-m">${l ? `<input type="text" inputmode="decimal" data-kg style="width:80px;text-align:right" value="${l.kg_set ? n0.format(l.kg) : ""}" placeholder="${r.kg_fortnox ? n0.format(r.kg_fortnox) : "saknas"}">${!l.kg_set && !r.kg_fortnox ? `<div class="small" style="color:var(--warn)">Vikt saknas – skriv in</div>` : `<span class="sub">${l.kg_set ? "inskriven" : "ur Fortnox"}</span>`}` : (r.kg_fortnox ? `<span class="small muted">${n0.format(r.kg_fortnox)}</span>` : "")}</td></tr>`; }).join("")
        || `<tr><td colspan="4" class="empty">Inga artiklar</td></tr>`;
    };
    const save = async (links, msg) => {
      await api("/api/rec/fx-links", { method: "POST", body: { links } });
      F.rl = await api("/api/rec/fx-links"); Object.assign(D, F.rl); toast(msg); draw();
    };
    $("#rlBody").addEventListener("change", async e => {
      const tr = e.target.closest("tr[data-a]"); if (!tr) return; const art = tr.dataset.a, r = D.rows.find(x => x.article === art);
      try {
        if (e.target.matches("[data-rec]")) {
          const id = parseRec(e.target.value);
          if (id === null) { toast("Välj ett recept från listan", true); return; }
          await save([{ article: art, recipe_id: id || null }], id ? "Kopplad" : "Kopplingen togs bort");
        } else if (e.target.matches("[data-kg]")) {
          const v = e.target.value.trim() ? parseFloat(e.target.value.replace(/\s/g, "").replace(",", ".")) : "";
          if (v !== "" && !(v > 0)) { toast("Skriv ett tal större än 0", true); return; }
          await save([{ article: art, recipe_id: r.links[0].recipe_id, kg: v === "" ? null : v }], "Sparat");
        }
      } catch (err) { toast(err.message, true); }
    });
    $("#rlBody").addEventListener("click", async e => {
      const b = e.target.closest("[data-sg]"); if (!b) return;
      try { await save([{ article: b.closest("tr").dataset.a, recipe_id: +b.dataset.sg }], "Kopplad"); } catch (err) { toast(err.message, true); }
    });
    $("#rlSure").onclick = async () => {
      const s = sure(); if (!s.length) return;
      if (!confirm(`Koppla ${s.length} artiklar till sina säkra förslag?\n\n${s.slice(0, 12).map(r => r.article + " " + r.description + " → " + r.suggestion.name).join("\n")}${s.length > 12 ? "\n…" : ""}\n\nKopplingen går att ändra eller ta bort i listan.`)) return;
      try { await save(s.map(r => ({ article: r.article, recipe_id: r.suggestion.recipe_id })), `${s.length} kopplade`); } catch (err) { toast(err.message, true); }
    };
    $("#rlF").onchange = draw; $("#rlQ").oninput = draw; draw();
  }

  // ======================================================================= koppla lagret
  function suggestFor(it) {
    if (it.article_no) { const ex = artByNr(String(it.article_no).trim()); if (ex) return { a: ex, exact: true }; }
    const words = it.name.toLowerCase().replace(/[^a-zåäö0-9 ]/g, " ").split(/\s+/).filter(w => w.length > 2);
    if (!words.length) return null;
    let best = null, bs = 0;
    for (const a of F.arts) {
      if (!a.active) continue;
      const d = a.description.toLowerCase(), sc = words.filter(w => d.includes(w)).length / words.length;
      if (sc > bs) { bs = sc; best = a; }
    }
    return bs >= .6 ? { a: best, exact: false } : null;
  }
  const fxPrice = a => !a ? null : F.src === "invoice" ? (a.last_invoice ? a.last_invoice.price : null) : a.purchase_price;
  // Källa kan också vara Portalens eget pris: receptpris → lagerpris eller lagerpris → receptpris (Mattias 2026-12-09)
  const internal = () => F.src === "recipe" || F.src === "stock";
  const srcPrice = (i, a) => F.src === "recipe" ? (i.recipe_price != null ? i.recipe_price : null) : F.src === "stock" ? (i.needs_price ? null : i.price) : fxPrice(a);
  const srcName = () => ({ register: "inköpspriset i Fortnox", invoice: "senaste fakturapriset i Fortnox", recipe: "receptpriset", stock: "lagerpriset" })[F.src];
  function renderLink() {
    $("#fxBody").innerHTML = `
      <div class="bulk" style="flex-wrap:wrap">
        <select id="flF" style="width:auto"><option value="all">Alla lagerartiklar</option><option value="unlinked">Ej kopplade</option><option value="sugg">Har förslag</option><option value="linked">Kopplade</option><option value="diff">Prisskillnad</option></select>
        <select id="flC" style="width:auto"><option value="">Alla kategorier</option>${state.cats.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select>
        <div class="search" style="flex:1;min-width:180px;position:relative"><input type="search" id="flQ" placeholder="Sök…"></div>
        <button type="button" class="btn sm" id="flExact"></button>
      </div>
      <div class="bulk" style="flex-wrap:wrap">
        <span class="lbl">Jämför med</span>
        <select id="flSrc" style="width:auto"><option value="register">Inköpspris i artikelregistret</option><option value="invoice" ${F.src === "invoice" ? "selected" : ""}>Senaste leverantörsfaktura</option><option value="recipe" ${F.src === "recipe" ? "selected" : ""}>Receptpris (i Portalen)</option><option value="stock" ${F.src === "stock" ? "selected" : ""}>Lagerpris (i Portalen)</option></select>
        <span class="lbl">mot</span>
        <select id="flTgt" style="width:auto"><option value="stock">Lagerpris</option><option value="recipe" ${F.target === "recipe" ? "selected" : ""}>Receptpris</option></select>
        <span class="lbl" style="margin-left:auto" id="flSelN"></span>
        <button type="button" class="btn sm primary" id="flApply">Uppdatera markerade priser</button>
      </div>
      <div class="card"><table class="resp" id="fxLinkTable"><thead><tr><th class="cb"><input type="checkbox" id="flAll"></th><th>Lagerartikel</th><th class="num hide-m" id="flHP">${F.target === "recipe" ? "Receptpris" : "Lagerpris"}</th><th>Fortnox-artikel</th><th class="num hide-m" id="flSP">${internal() ? (F.src === "recipe" ? "Receptpris" : "Lagerpris") : "Fortnox-pris"}</th><th class="num hide-m">Skillnad</th></tr></thead><tbody id="flBody"></tbody></table></div>
      <datalist id="fxArtList2">${F.arts.filter(a => a.active).map(a => `<option value="${esc(artLabel(a))}">`).join("")}</datalist>`;
    const exacts = () => F.items.filter(i => !i.fx_article && i.article_no && artByNr(String(i.article_no).trim()));
    const updExact = () => { const n = exacts().length; $("#flExact").textContent = `Koppla alla med samma artikelnummer (${n})`; $("#flExact").disabled = !n; };
    const rowsNow = () => {
      const f = $("#flF").value, c = $("#flC").value, q = $("#flQ").value.trim().toLowerCase();
      return F.items.filter(i => {
        const a = i.fx_article ? artByNr(i.fx_article) : null, p = srcPrice(i, a);
        if (c && i.category_id !== +c) return false;
        if (q && !(i.name + " " + i.article_no + " " + (a ? a.description : "")).toLowerCase().includes(q)) return false;
        if (f === "unlinked") return !i.fx_article;
        if (f === "linked") return !!i.fx_article;
        if (f === "sugg") return !i.fx_article && suggestFor(i);
        if (f === "diff") return (a || internal()) && p != null && Math.abs(p - myPrice(i)) > 0.005;
        return true;
      });
    };
    const draw = () => {
      updExact();
      const rows = rowsNow();
      $("#flBody").innerHTML = rows.slice(0, 400).map(i => {
        const a = i.fx_article ? artByNr(i.fx_article) : null, p = srcPrice(i, a), sg = !a ? suggestFor(i) : null;
        const cmp = internal() || a;
        const mp = myPrice(i), diff = cmp && p != null ? p - mp : null, pct = diff != null && mp ? diff / mp * 100 : null;
        return `<tr data-it="${i.id}"><td class="cb">${cmp && p != null && Math.abs(diff) > 0.005 ? `<input type="checkbox" data-sel ${F.sel.has(i.id) ? "checked" : ""}>` : ""}</td>
          <td class="c-main"><b>${esc(i.name)}</b><span class="sub">${esc(catName(i.category_id))}${i.article_no ? " · Art.nr " + esc(i.article_no) : ""} · ${esc(i.unit || "")}</span></td>
          <td class="num hide-m">${i.needs_price && F.target !== "recipe" ? "–" : money(mp)}${F.target === "recipe" && i.recipe_price == null ? `<span class="sub">= lagerpris</span>` : ""}</td>
          <td><input class="fxin" list="fxArtList2" data-link value="${a ? esc(artLabel(a)) : ""}" placeholder="Sök Fortnox-artikel…">
            ${sg ? `<div><button type="button" class="sugg" data-sg="${esc(sg.a.article_number)}">${sg.exact ? "Samma art.nr: " : "Förslag: "}${esc(artLabel(sg.a))}</button></div>` : ""}
            ${a && a.unit && i.unit && a.unit.toLowerCase() !== i.unit.toLowerCase() ? `<div class="small" style="color:var(--warn)">Olika enheter: lagret ${esc(i.unit)}, Fortnox ${esc(a.unit)}</div>` : ""}
            ${a ? `<div class="small muted fxfac">Vid försäljning: 1 ${esc(a.unit || "st")} i Fortnox = <input type="text" inputmode="decimal" data-fac value="${n0.format(i.fx_factor || 1)}"> ${esc(i.unit || "")} i lagret</div>` : ""}</td>
          <td class="num hide-m">${cmp ? money(p) : ""}${a && F.src === "invoice" && a.last_invoice ? `<span class="sub">${esc(a.last_invoice.date)}</span>` : ""}</td>
          <td class="num hide-m ${diff > 0 ? "diffup" : diff < 0 ? "diffdn" : ""}">${pct != null && Math.abs(diff) > 0.005 ? (pct > 0 ? "+" : "") + n0.format(Math.round(pct * 10) / 10) + " %" : cmp && p != null ? "=" : ""}</td></tr>`;
      }).join("") || `<tr><td colspan="6" class="empty">Inga artiklar</td></tr>`;
      $("#flSelN").textContent = F.sel.size ? `${F.sel.size} markerade` : "";
      $("#flApply").disabled = !F.sel.size;
    };
    const saveLink = async (itemId, art) => {
      await api("/api/fortnox/link-items", { method: "POST", body: { links: [{ item_id: itemId, article: art || null }] } });
      const it = F.items.find(i => i.id === itemId); it.fx_article = art || null; F.sel.delete(itemId);
      F.arts = []; await loadArts();
    };
    $("#flBody").addEventListener("change", async e => {
      const tr = e.target.closest("tr[data-it]"); if (!tr) return; const id = +tr.dataset.it;
      if (e.target.matches("[data-sel]")) { e.target.checked ? F.sel.add(id) : F.sel.delete(id); draw(); return; }
      if (e.target.matches("[data-fac]")) {
        const v = parseFloat(e.target.value.replace(/\s/g, "").replace(",", "."));
        if (!(v > 0)) { toast("Skriv ett tal större än 0", true); return; }
        try { await api("/api/fortnox/link-items", { method: "POST", body: { links: [{ item_id: id, factor: v }] } }); F.items.find(i => i.id === id).fx_factor = v; toast("Sparat"); }
        catch (err) { toast(err.message, true); }
        return;
      }
      if (e.target.matches("[data-link]")) {
        const nr = parseArt(e.target.value);
        if (nr === null) { toast("Välj en artikel från listan", true); return; }
        try { await saveLink(id, nr); toast(nr ? "Kopplad" : "Kopplingen togs bort"); draw(); } catch (err) { toast(err.message, true); }
      }
    });
    $("#flBody").addEventListener("click", async e => {
      const b = e.target.closest("[data-sg]"); if (!b) return;
      try { await saveLink(+b.closest("tr").dataset.it, b.dataset.sg); toast("Kopplad"); draw(); } catch (err) { toast(err.message, true); }
    });
    $("#flExact").onclick = async () => {
      const ex = exacts();
      if (!confirm(`Koppla ${ex.length} lagerartiklar till Fortnox-artikeln med samma artikelnummer?`)) return;
      await api("/api/fortnox/link-items", { method: "POST", body: { links: ex.map(i => ({ item_id: i.id, article: String(i.article_no).trim() })) } });
      ex.forEach(i => i.fx_article = String(i.article_no).trim()); F.arts = []; await loadArts(); toast(`${ex.length} kopplade`); draw();
    };
    $("#flAll").onchange = e => { $$("#flBody [data-sel]").forEach(c => { const id = +c.closest("tr").dataset.it; c.checked = e.target.checked; e.target.checked ? F.sel.add(id) : F.sel.delete(id); }); draw(); };
    $("#flApply").onclick = async () => {
      const ch = [...F.sel].map(id => { const i = F.items.find(x => x.id === id), a = i.fx_article ? artByNr(i.fx_article) : null; return { i, p: srcPrice(i, a) }; }).filter(x => x.p != null);
      if (!ch.length) return;
      const units = internal() ? [] : ch.filter(({ i }) => { const a = artByNr(i.fx_article); return a && a.unit && i.unit && a.unit.toLowerCase() !== i.unit.toLowerCase(); });
      if (!confirm(`Uppdatera ${F.target === "recipe" ? "receptpriset" : "lagerpriset"} för ${ch.length} artiklar med ${srcName()}?` +
        (units.length ? `\n\nOBS: ${units.length} av dem har olika enhet i lagret och i Fortnox. Kontrollera dem först.` : "") +
        (F.target === "recipe" ? `\n\nReceptpriset används i receptkalkylen och påverkar inte lagervärdet.` : `\n\nPrisändringarna sparas med datum och syns i rapporterna.`))) return;
      try {
        await api("/api/prices", { method: "POST", body: { field: F.target, items: ch.map(({ i, p }) => ({ id: i.id, price: Math.round(p * 1e4) / 1e4 })) } });
        ch.forEach(({ i, p }) => { if (F.target === "recipe") i.recipe_price = p; else { i.price = p; i.needs_price = false; } }); F.sel.clear();
        toast(`${ch.length} priser uppdaterade`); draw(); loadStatusMain();
      } catch (err) { toast(err.message, true); }
    };
    $("#flF").onchange = draw; $("#flC").onchange = draw; $("#flQ").oninput = draw;
    const fixPair = () => {   // samma pris kan inte jämföras med sig själv: receptpris mot lagerpris och tvärtom
      if (F.src === "recipe" && F.target === "recipe") { F.target = "stock"; $("#flTgt").value = "stock"; }
      if (F.src === "stock" && F.target === "stock") { F.target = "recipe"; $("#flTgt").value = "recipe"; }
      $("#flHP").textContent = F.target === "recipe" ? "Receptpris" : "Lagerpris";
      $("#flSP").textContent = internal() ? (F.src === "recipe" ? "Receptpris" : "Lagerpris") : "Fortnox-pris";
    };
    $("#flSrc").onchange = e => { F.src = e.target.value; fixPair(); F.sel.clear(); draw(); };
    $("#flTgt").onchange = e => { F.target = e.target.value; if (internal() && F.src === F.target) { F.src = F.target === "recipe" ? "stock" : "recipe"; $("#flSrc").value = F.src; } fixPair(); F.sel.clear(); draw(); };
    draw();
  }
  function loadStatusMain() { try { window.loadStatus && window.loadStatus(); } catch {} }

  // ======================================================================= försäljning (kundordrar → lagret)
  function renderSales() {
    const d = F.sales, ed = d.can_edit;
    const ruleOpts = Object.entries(d.rules).map(([k, v]) => `<option value="${k}" ${d.rule === k ? "selected" : ""}>${esc(v)}</option>`).join("");
    $("#fxBody").innerHTML = `<div class="repgrid">
      <div class="card pad"><h3>Dra av försäljning från lagret</h3>
        <p class="lead">När en kundorder i Fortnox är klar minskas saldot på lagerartiklar som är kopplade till Fortnox-artikeln. Ändras eller makuleras ordern efteråt rättas saldot. Allt syns i ändringsloggen som <i>försäljning</i>.</p>
        ${!d.has_scope ? `<div class="notice" style="background:#fbeeea;color:var(--out);margin-bottom:12px"><b>Behörigheten Order saknas.</b> Kryssa i <i>Order</i> under Anslutning och i integrationen i Fortnox utvecklarportal, och koppla sedan om.</div>` : ""}
        <label class="chk" style="color:var(--ink);font-size:15px"><input type="checkbox" id="fsOn" ${d.on ? "checked" : ""} ${ed && d.has_scope ? "" : "disabled"}> <b>Dra av sålda artiklar automatiskt</b></label>
        <div style="margin-top:12px">
          <label class="f">En order räknas som klar när<select id="fsRule" ${ed ? "" : "disabled"}>${ruleOpts}</select></label>
          <label class="f">Från och med leveransdatum<input type="date" id="fsFrom" value="${esc(d.from)}" ${ed ? "" : "disabled"}></label>
        </div>
        <div class="small muted">${d.from_set ? "" : `Förvalt: dagen efter senaste inventeringen. `}Ordrar med tidigare leveransdatum rörs inte. Ordrar hämtas varje minut när avdraget är på.${d.last ? ` Senast kontrollerat ${esc(d.last.slice(0, 16))}.` : ""}</div>
      </div>
      <div class="card pad"><h3>Läget just nu</h3>
        <div class="kpis">
          <div><b>${d.orders}</b><span>ordrar från ${esc(d.from)}</span></div>
          <div><b>${d.done}</b><span>klara</span></div>
          <div><b>${d.pending}</b><span>inte klara än</span></div>
          <div><b>${d.linked_sold}</b><span>sålda artiklar kopplade till lagret</span></div>
        </div>
        ${d.unlinked.length ? `<p class="small" style="margin-top:12px;color:var(--warn)"><b>${d.unlinked.length} sålda Fortnox-artiklar är inte kopplade</b> till någon lagerartikel och dras därför inte av. Koppla dem under <i>Koppla lagret</i> om de ska påverka lagret.</p>` : ""}
        ${d.multi.length ? `<p class="small badline"><b>Kopplade till flera lagerartiklar</b> (dras inte av förrän det är en): ${d.multi.map(m => `${esc(m.article)} → ${m.items.map(esc).join(", ")}`).join("; ")}</p>` : ""}
      </div></div>
      ${d.unlinked.length ? `<h3 class="sec">Sålt men inte kopplat</h3><div class="card"><table class="resp"><thead><tr><th>Fortnox-artikel</th><th class="num">Sålt</th><th class="num hide-m">Ordrar</th>${ed ? "<th></th>" : ""}</tr></thead><tbody>
        ${d.unlinked.map(u => `<tr><td class="c-main"><b>${esc(u.article)}</b> ${esc(u.description)}</td><td class="num">${n0.format(u.qty)} ${esc(u.unit)}</td><td class="num hide-m">${u.orders}</td>${ed ? `<td class="num"><button type="button" class="btn sm" data-addlink="${esc(u.article)}">Koppla</button></td>` : ""}</tr>`).join("")}</tbody></table></div>` : ""}
      <h3 class="sec">Försäljningsartiklar</h3>
      <p class="small muted" style="margin:-4px 0 10px">En lagerartikel kan säljas som flera Fortnox-artiklar, till exempel 10012 till ICA och Coop och 310012 som B-pack till Willys. Ange hur mycket som ska dras från lagret per såld enhet.</p>
      ${ed ? `<div class="card pad" id="slForm" style="margin-bottom:12px">
        <div class="slgrid">
          <label class="f">Fortnox-artikel<input type="text" list="slArtList" id="slArt" placeholder="Sök artikelnummer eller namn…"></label>
          <label class="f">Lagerartikel<input type="text" list="slItemList" id="slItem" placeholder="Sök lagerartikel…"></label>
          <label class="f">1 såld = <span class="muted" id="slUnit">… i lagret</span><input type="text" inputmode="decimal" id="slFac" value="1"></label>
          <button type="button" class="btn primary" id="slSave">Lägg till</button>
        </div>
        <datalist id="slArtList">${F.arts.filter(a => a.active).map(a => `<option value="${esc(artLabel(a))}">`).join("")}</datalist>
        <datalist id="slItemList">${F.allItems.map(i => `<option value="${esc(itemPickLabel(i))}">`).join("")}</datalist>
      </div>` : ""}
      <div class="card"><table class="resp"><thead><tr><th>Fortnox-artikel</th><th>Lagerartikel</th><th class="num">Dras från lagret per såld</th>${ed ? "<th></th>" : ""}</tr></thead><tbody id="slBody"></tbody></table></div>
      <h3 class="sec">Senaste avdragen</h3>
      <div class="card"><table class="resp"><thead><tr><th>Lagerartikel</th><th class="hide-m">Order</th><th class="num">Ändring</th><th class="num hide-m">Saldo efter</th><th class="hide-m">Tid</th></tr></thead><tbody>
        ${d.recent.map(r => { const df = r.new_qty - r.old_qty; return `<tr><td class="c-main"><b>${esc(r.name)}</b><span class="sub hidden-d">${esc(r.comment)} · ${esc(r.ts.slice(0, 16))}</span></td><td class="hide-m small">${esc(r.comment)}</td>
          <td class="num" style="color:${df < 0 ? "var(--out)" : "var(--in)"}">${df > 0 ? "+" : ""}${n0.format(df)} ${esc(r.unit)}</td><td class="num hide-m ${r.new_qty < 0 ? "badline" : ""}">${n0.format(r.new_qty)}</td><td class="hide-m small">${esc(r.ts.slice(0, 16))}</td></tr>`; }).join("") || `<tr><td colspan="5" class="empty">Inga avdrag än</td></tr>`}
      </tbody></table></div>`;
    drawSaleLinks(ed);
    if (!ed) return;
    const itemOf = v => { const m = /#(\d+)\s*$/.exec(v || ""); return m ? F.allItems.find(i => i.id === +m[1]) : null; };
    const updUnit = () => { const a = artByNr(parseArt($("#slArt").value) || ""), it = itemOf($("#slItem").value);
      $("#slUnit").textContent = `${a ? "1 " + (a.unit || "st") : "1"} i Fortnox = antal ${it ? it.unit || "" : ""} i lagret`; };
    $("#slArt").oninput = updUnit; $("#slItem").oninput = updUnit;
    $("#slSave").onclick = async () => {
      const art = parseArt($("#slArt").value), it = itemOf($("#slItem").value), f = parseFloat($("#slFac").value.replace(/\s/g, "").replace(",", "."));
      if (!art) return toast("Välj en Fortnox-artikel från listan", true);
      if (!it) return toast("Välj en lagerartikel från listan", true);
      if (!(f > 0)) return toast("Skriv hur många som dras från lagret", true);
      try {
        const r = await api("/api/fortnox/sale-links", { method: "POST", body: { article: art, item_id: it.id, factor: f } });
        toast(`${art} kopplad till ${it.name}` + (r.applied && r.applied.changes ? ` · ${r.applied.changes} avdrag från klara ordrar` : "")); showTab("sales"); loadStatusMain();
      } catch (err) { toast(err.message, true); }
    };
    $("#fxBody").addEventListener("click", e => {
      const b = e.target.closest("[data-addlink]"); if (!b) return;
      const a = artByNr(b.dataset.addlink);
      $("#slArt").value = a ? artLabel(a) : b.dataset.addlink; $("#slItem").value = ""; $("#slFac").value = "1"; updUnit();
      $("#slForm").scrollIntoView({ behavior: "smooth", block: "center" }); $("#slItem").focus();
    });
    const save = async body => {
      try {
        F.sales = await api("/api/fortnox/sales", { method: "PUT", body });
        const a = F.sales.applied;
        toast(a ? (a.changes ? `${a.changes} avdrag bokförda på ${a.items} artiklar` : "Inget nytt att dra av") : "Sparat");
        renderSales(); loadStatus(); loadStatusMain();
        if (F.st.running && !F.poll) F.poll = setInterval(pollSync, 2500);
      } catch (err) { toast(err.message, true); renderSales(); }
    };
    $("#fsOn").onchange = e => {
      if (e.target.checked && !confirm(`Starta avdraget?\n\nKlara ordrar med leveransdatum från ${d.from} dras av från lagersaldot på kopplade artiklar. Det syns i ändringsloggen och kan inte ångras med en knapp.`)) { e.target.checked = false; return; }
      save({ on: e.target.checked, from: $("#fsFrom").value, rule: $("#fsRule").value });
    };
    $("#fsRule").onchange = e => save({ rule: e.target.value });
    $("#fsFrom").onchange = e => save({ from: e.target.value });
  }

  function drawSaleLinks(ed) {
    // huvudkopplingar (från Koppla lagret) + extra försäljningsartiklar
    const main = (F.allItems || []).filter(i => i.fx_article).map(i => ({ article_number: i.fx_article, item_name: i.name, item_unit: i.unit, factor: i.fx_factor || 1, main: true, a: artByNr(i.fx_article) }));
    const extra = F.saleLinks.map(l => ({ ...l, a: artByNr(l.article_number) }));
    const all = [...extra, ...main].sort((x, y) => (x.item_name || "").localeCompare(y.item_name || "", "sv") || (x.main ? -1 : 1));
    $("#slBody").innerHTML = all.map(l => `<tr data-art="${esc(l.article_number)}" data-main="${l.main ? 1 : ""}">
        <td class="c-main"><b>${esc(l.article_number)}</b> ${esc(l.a ? l.a.description : l.description || "")}<span class="sub">${l.main ? "Huvudkoppling (pris, under Koppla lagret)" : "Extra försäljningsartikel"}</span></td>
        <td>${esc(l.item_name || "?")}</td>
        <td class="num">${ed && !l.main ? `<input type="text" inputmode="decimal" class="slfac" data-fac value="${n0.format(l.factor)}">` : n0.format(l.factor)} ${esc(l.item_unit || "")}<span class="sub">per ${esc((l.a && l.a.unit) || "st")}</span></td>
        ${ed ? `<td class="num">${l.main ? "" : `<button type="button" class="btn sm" data-rm>Ta bort</button>`}</td>` : ""}</tr>`).join("")
      || `<tr><td colspan="4" class="empty">Inga kopplingar än</td></tr>`;
    if (!ed) return;
    $("#slBody").onchange = async e => {
      if (!e.target.matches("[data-fac]")) return;
      const tr = e.target.closest("tr"), l = F.saleLinks.find(x => x.article_number === tr.dataset.art);
      const f = parseFloat(e.target.value.replace(/\s/g, "").replace(",", "."));
      if (!(f > 0)) return toast("Skriv ett tal större än 0", true);
      try { await api("/api/fortnox/sale-links", { method: "POST", body: { article: l.article_number, item_id: l.item_id, factor: f } }); l.factor = f; toast("Sparat. Gäller ordrar som dras av från och med nu."); }
      catch (err) { toast(err.message, true); }
    };
    $("#slBody").onclick = async e => {
      if (!e.target.closest("[data-rm]")) return;
      const art = e.target.closest("tr").dataset.art;
      if (!confirm(`Ta bort kopplingen för ${art}? Redan gjorda avdrag ligger kvar.`)) return;
      try { await api("/api/fortnox/sale-links", { method: "POST", body: { article: art, remove: true } }); showTab("sales"); }
      catch (err) { toast(err.message, true); }
    };
  }

  // ======================================================================= leverantörsfakturor
  async function loadInvoices(params) {
    const p = new URLSearchParams(params || F.invParams || {});
    F.inv = await api("/api/fortnox/invoices?" + p);
    renderInvoices();
  }
  function renderInvoices() {
    const d = F.inv, pr = F.invParams || {};
    $("#fxBody").innerHTML = `<div class="toolbar">
        <div class="search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg><input type="search" id="fiQ" placeholder="Sök leverantör eller fakturanummer…" value="${esc(pr.q || "")}"></div>
        <select id="fiS" style="width:auto"><option value="">Alla leverantörer</option>${d.suppliers.map(x => `<option ${pr.supplier === x ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>
        <input type="date" id="fiFrom" value="${esc(pr.from || "")}" style="width:auto" title="Från"><input type="date" id="fiTo" value="${esc(pr.to || "")}" style="width:auto" title="Till">
      </div>
      <div class="subtitle">${d.invoices.length} fakturor · summa ${kr.format(d.invoices.filter(i => !i.cancelled).reduce((a, i) => a + (i.total || 0), 0))}</div>
      <div class="card"><table class="resp" id="fiTable"><thead><tr><th>Leverantör</th><th class="hide-m">Fakturanr</th><th>Datum</th><th class="hide-m">Förfaller</th><th class="num">Belopp</th><th class="num hide-m">Kvar att betala</th><th class="hide-m">Status</th></tr></thead><tbody>
      ${d.invoices.map(i => `<tr data-gn="${esc(i.given_number)}" class="${i.cancelled ? "off" : ""}"><td class="c-main"><b>${esc(i.supplier_name)}</b><span class="sub">Löpnr ${esc(i.given_number)}</span></td>
        <td class="hide-m">${esc(i.invoice_number)}</td><td class="small m-line">${esc(i.invoice_date)}</td><td class="small hide-m">${esc(i.due_date)}</td>
        <td class="num m-right">${money(i.total)} <span class="muted small">${esc(i.currency)}</span></td><td class="num hide-m">${money(i.balance)}</td>
        <td class="hide-m small">${i.cancelled ? "Makulerad" : i.booked ? "Bokförd" : "Ej bokförd"}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">Inga leverantörsfakturor</td></tr>`}
      </tbody></table></div>
      <dialog id="dlgInv"><form method="dialog"><div class="dlg-h"><div><h3 id="fiTitle"></h3><div class="small muted" id="fiMeta"></div></div><button type="button" class="x" data-close>&times;</button></div>
        <div class="dlg-b" id="fiRows"></div><div class="dlg-f"><button type="button" class="btn" data-close>Stäng</button></div></form></dialog>`;
    const go = () => { F.invParams = { q: $("#fiQ").value, supplier: $("#fiS").value, from: $("#fiFrom").value, to: $("#fiTo").value }; loadInvoices(F.invParams); };
    let t; $("#fiQ").oninput = () => { clearTimeout(t); t = setTimeout(go, 300); };
    $("#fiS").onchange = go; $("#fiFrom").onchange = go; $("#fiTo").onchange = go;
    $("#fiTable tbody").onclick = async e => {
      const tr = e.target.closest("[data-gn]"); if (!tr) return;
      openInvoice(F.inv.invoices.find(i => i.given_number === tr.dataset.gn));
    };
  }

  // fakturadialog: rader till vänster (med prisuppdatering), fakturabild till höger
  async function openInvoice(inv) {
    const edit = can("manage_stock");
    $("#fiTitle").textContent = `${inv.supplier_name} – faktura ${inv.invoice_number}`;
    $("#fiMeta").textContent = `Datum ${inv.invoice_date} · förfaller ${inv.due_date} · ${money(inv.total)} ${inv.currency}`;
    $("#fiRows").innerHTML = `<div class="fiwrap"><div id="fiLeft">Laddar…</div><div id="fiRight"><h4 class="fihead" style="margin-top:0">Fakturabild</h4><div id="fiFiles" class="small muted">Hämtar…</div></div></div>`;
    $("#dlgInv").showModal();
    const [rows] = await Promise.all([api("/api/fortnox/invoices/" + inv.given_number),
      edit && !F.allItems ? api("/api/items").then(x => F.allItems = x) : null]);
    F.invRows = rows;
    drawInvRows(inv);
    loadInvFiles(inv);
  }
  const itemLabel = i => itemPickLabel(i);
  const itemFromLabel = v => { const m = /#(\d+)\s*$/.exec(v || ""); return m ? F.allItems.find(i => i.id === +m[1]) : null; };
  const priceTxt = (v, miss) => miss || v == null ? "–" : n2.format(v);
  function drawInvRows(inv) {
    const rows = F.invRows, edit = can("manage_stock");
    if (!rows.length) { $("#fiLeft").innerHTML = `<div class="muted">${inv.rows_fetched ? "Fakturan har inga rader." : "Raderna är inte hämtade ännu."}</div>`; return; }
    $("#fiLeft").innerHTML = `<table class="firows"><thead><tr><th>Artikel / text</th><th class="num">Antal</th><th class="num">Pris</th><th class="num">Summa</th></tr></thead><tbody>
      ${rows.map((r, k) => {
        const linked = edit && r.article_number ? F.allItems.filter(i => i.fx_article === r.article_number) : [];
        const it = linked[0];
        const info = !edit || r.price == null ? "" : it
          ? `<div class="fiprice">→ <b>${esc(it.name)}</b> · lagerpris ${priceTxt(it.price, it.needs_price)} · receptpris ${it.recipe_price != null ? n2.format(it.recipe_price) : "= lager"} <button type="button" class="linkbtn" data-up="${k}">Uppdatera pris</button></div>`
          : `<div class="fiprice muted">Inte kopplad till lagret · <button type="button" class="linkbtn" data-up="${k}">Uppdatera pris på en lagerartikel</button></div>`;
        return `<tr><td>${esc(r.description || r.article_description || "")}${r.article_number || r.account ? `<span class="sub">${[r.article_number && "Art.nr " + esc(r.article_number), r.account && `Konto ${esc(r.account)}${r.account_name ? " " + esc(r.account_name) : ""}`].filter(Boolean).join(" · ")}</span>` : ""}${info}<div class="fiedit hidden" id="fiEd${k}"></div></td>
          <td class="num">${r.quantity == null ? "" : n0.format(r.quantity)} ${esc(r.unit || "")}</td><td class="num">${money(r.price)}</td><td class="num">${money(r.total || (r.price != null && r.quantity != null ? r.price * r.quantity : null))}</td></tr>`;
      }).join("")}</tbody></table>
      ${edit ? `<datalist id="fiItemList">${F.allItems.map(i => `<option value="${esc(itemLabel(i))}">`).join("")}</datalist>` : ""}`;
    $("#fiLeft").onclick = e => { const b = e.target.closest("[data-up]"); if (b) openPriceEdit(inv, +b.dataset.up); };
  }
  function openPriceEdit(inv, k) {
    const r = F.invRows[k], box = $("#fiEd" + k);
    $$("#fiLeft .fiedit").forEach(x => { if (x !== box) { x.classList.add("hidden"); x.innerHTML = ""; } });
    const linked = r.article_number ? F.allItems.find(i => i.fx_article === r.article_number) : null;
    box.classList.remove("hidden");
    box.innerHTML = `<label class="f">Lagerartikel<input type="text" list="fiItemList" data-f="item" value="${linked ? esc(itemLabel(linked)) : ""}" placeholder="Sök lagerartikel…"></label>
      <div data-f="body"></div>`;
    const inp = box.querySelector("[data-f=item]");
    const draw = () => {
      const it = itemFromLabel(inp.value), body = box.querySelector("[data-f=body]");
      if (!it) { body.innerHTML = `<div class="small muted">Välj vilken lagerartikel fakturapriset gäller.</div>`; return; }
      const fac = it.fx_factor || 1, p = r.price / fac;
      const unitDiff = r.unit && it.unit && r.unit.toLowerCase() !== it.unit.toLowerCase();
      const canLink = r.article_number && it.fx_article !== r.article_number;
      body.innerHTML = `<div class="small" style="margin:2px 0 8px">Fakturapris <b>${n2.format(r.price)} kr/${esc(r.unit || "enhet")}</b>${fac !== 1 ? ` ÷ ${n0.format(fac)} = <b>${n2.format(p)} kr/${esc(it.unit || "enhet")}</b>` : ""}
          ${unitDiff && fac === 1 ? `<div style="color:var(--warn)">Olika enheter: fakturan ${esc(r.unit)}, lagret ${esc(it.unit)}. Kontrollera priset innan du sparar.</div>` : ""}</div>
        <div class="figrid">
          <label class="chk"><input type="checkbox" data-f="doS" checked> Lagerpris</label><span class="muted small">nu ${priceTxt(it.price, it.needs_price)}</span><input type="text" inputmode="decimal" data-f="ps" value="${n2.format(p)}">
          <label class="chk"><input type="checkbox" data-f="doR" checked> Receptpris</label><span class="muted small">nu ${it.recipe_price != null ? n2.format(it.recipe_price) : "= lager"}</span><input type="text" inputmode="decimal" data-f="pr" value="${n2.format(p)}">
        </div>
        <div class="pwarn hidden" data-f="warn" style="margin:8px 0 0"></div>
        ${canLink ? `<label class="chk" style="margin-top:6px"><input type="checkbox" data-f="link" ${it.fx_article ? "" : "checked"}> Koppla Fortnox-artikel ${esc(r.article_number)} till ${esc(it.name)}${it.fx_article ? ` <span class="muted">(är nu kopplad till ${esc(it.fx_article)})</span>` : ""}</label>` : ""}
        <div class="rmact"><button type="button" class="btn sm primary" data-f="save">Spara</button><button type="button" class="btn sm" data-f="cancel">Avbryt</button></div>`;
      body.querySelector("[data-f=cancel]").onclick = () => { box.classList.add("hidden"); box.innerHTML = ""; };
      const warnTxt = () => {
        const num = v => parseFloat(String(v).replace(/\s/g, "").replace(",", "."));
        const doS = body.querySelector("[data-f=doS]").checked, doR = body.querySelector("[data-f=doR]").checked;
        const ps = doS ? num(body.querySelector("[data-f=ps]").value) : (it.needs_price ? null : it.price), pr = doR ? num(body.querySelector("[data-f=pr]").value) : it.recipe_price;
        return ps == null || isNaN(ps) || (pr != null && isNaN(pr)) ? "" : window.recipePriceWarn(ps, pr);
      };
      const syncWarn = () => { const w = warnTxt(), b = body.querySelector("[data-f=warn]"); b.classList.toggle("hidden", !w); b.textContent = w ? "⚠ " + w : ""; };
      body.querySelectorAll("[data-f=ps],[data-f=pr],[data-f=doS],[data-f=doR]").forEach(x => { x.oninput = syncWarn; x.onchange = syncWarn; });
      syncWarn();
      body.querySelector("[data-f=save]").onclick = async () => {
        const num = v => parseFloat(String(v).replace(/\s/g, "").replace(",", "."));
        const doS = body.querySelector("[data-f=doS]").checked, doR = body.querySelector("[data-f=doR]").checked;
        const ps = num(body.querySelector("[data-f=ps]").value), pr = num(body.querySelector("[data-f=pr]").value);
        const lk = body.querySelector("[data-f=link]");
        if ((doS && !(ps >= 0)) || (doR && !(pr >= 0))) return toast("Skriv ett giltigt pris", true);
        if (!doS && !doR && !(lk && lk.checked)) return toast("Välj vad som ska uppdateras", true);
        { const w = warnTxt(); if (w && (doS || doR) && !confirm(w + "\n\nSpara ändå?")) return; }
        if (doS && it.price && !it.needs_price && Math.abs(ps - it.price) / it.price >= 0.5 && !confirm(`Lagerpriset ändras från ${n2.format(it.price)} till ${n2.format(ps)}. Stämmer det?`)) return;
        try {
          if (lk && lk.checked) { await api("/api/fortnox/link-items", { method: "POST", body: { links: [{ item_id: it.id, article: r.article_number }] } }); it.fx_article = r.article_number; }
          if (doS) { await api("/api/prices", { method: "POST", body: { items: [{ id: it.id, price: Math.round(ps * 1e4) / 1e4 }] } }); it.price = Math.round(ps * 1e4) / 1e4; it.needs_price = false; }
          if (doR) { await api("/api/prices", { method: "POST", body: { field: "recipe", items: [{ id: it.id, price: Math.round(pr * 1e4) / 1e4 }] } }); it.recipe_price = Math.round(pr * 1e4) / 1e4; }
          toast([doS && "lagerpris", doR && "receptpris", lk && lk.checked && "koppling"].filter(Boolean).join(" och ") + " sparat för " + it.name);
          F.arts = []; drawInvRows(inv); loadStatusMain();
        } catch (err) { toast(err.message, true); }
      };
    };
    inp.oninput = draw; draw();
    if (!linked) inp.focus();
  }
  async function loadInvFiles(inv) {
    try {
      const f = await api(`/api/fortnox/invoices/${inv.given_number}/files`);
      const box = $("#fiFiles");
      if (!f.files.length) { box.textContent = f.note || "Ingen bild finns kopplad till fakturan i Fortnox."; return; }
      box.className = "fifiles";
      box.innerHTML = (f.note ? `<div class="small muted">${esc(f.note)}</div>` : "") + f.files.map(x => {
        const url = "/api/fortnox/files/" + encodeURIComponent(x.file_id), nm = esc(x.name || "Bilaga");
        const isPdf = /pdf/i.test(x.ctype) || /\.pdf$/i.test(x.name), isImg = /^image\/(jpeg|png|gif)/.test(x.ctype) || /\.(jpe?g|png|gif)$/i.test(x.name);
        return `<div class="fifile">${isImg ? `<a href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="${nm}" loading="lazy"></a>`
          : isPdf ? `<iframe src="${url}" title="${nm}" loading="lazy"></iframe>` : ""}
          <div class="fiact"><span>${nm}</span><a class="btn sm" href="${url}" target="_blank" rel="noopener">Öppna</a><a class="btn sm" href="${url}?dl=1">Ladda ner</a></div></div>`;
      }).join("");
    } catch (err) { $("#fiFiles").textContent = err.message; }
  }

  // ======================================================================= kunder
  function renderCustomers() {
    $("#fxBody").innerHTML = `<div class="toolbar"><div class="search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg><input type="search" id="fcQ" placeholder="Sök kund…"></div></div>
      <div class="card"><table class="resp"><thead><tr><th>Kund</th><th class="hide-m">Kundnr</th><th class="hide-m">Org.nr</th><th>Ort</th><th class="hide-m">Telefon</th><th class="hide-m">E-post</th></tr></thead><tbody id="fcBody"></tbody></table></div>`;
    const draw = () => {
      const q = $("#fcQ").value.trim().toLowerCase();
      $("#fcBody").innerHTML = F.cust.filter(c => !q || `${c.name} ${c.customer_number} ${c.city} ${c.org_number}`.toLowerCase().includes(q)).slice(0, 500).map(c =>
        `<tr class="${c.active ? "" : "off"}"><td class="c-main"><b>${esc(c.name)}</b><span class="sub">${esc([c.address, c.zip].filter(Boolean).join(", "))}</span></td><td class="hide-m">${esc(c.customer_number)}</td>
          <td class="hide-m small">${esc(c.org_number)}</td><td class="m-right small">${esc(c.city)}</td><td class="hide-m small">${esc(c.phone)}</td>
          <td class="hide-m small">${c.email ? `<a href="mailto:${esc(c.email)}">${esc(c.email)}</a>` : ""}</td></tr>`).join("") || `<tr><td colspan="6" class="empty">Inga kunder</td></tr>`;
    };
    $("#fcQ").oninput = draw; draw();
  }

  // ---- hjälp till receptdelen: Fortnox-artiklar i ingrediensdialogen och kundnamn i recept
  window.fxArticlesForPicker = async function () {
    try { await loadArts(); } catch { return []; }
    $("#fxArtList").innerHTML = F.arts.filter(a => a.active).map(a => `<option value="${esc(artLabel(a))}">`).join("");
    return F.arts;
  };
  window.fxCustomerNames = async function () {
    if (F.custNames) return F.custNames;
    try { F.custNames = await api("/api/fortnox/customer-names"); } catch { F.custNames = []; }
    $("#fxCustList").innerHTML = F.custNames.map(n => `<option value="${esc(n)}">`).join("");
    return F.custNames;
  };
})();
