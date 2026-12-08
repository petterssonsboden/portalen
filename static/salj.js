// Sälj: erbjudanden (t.ex. överskott) som mejlas till kunder med en Beställ-knapp
(function () {
  const S = { offers: [], cur: null, cust: [], sel: new Set(), smtp: false, pub: false };
  const n2 = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const nq = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 2 });
  const ts = t => (t || "").slice(0, 16).replace("T", " ");
  const ST = { ny: ["Ny", "pill bad"], fortnox: ["I Fortnox", "pill okb"], hanterad: ["Hanterad", "pill"], "avböjd": ["Avböjd", "pill"] };

  window.openOffers = async function (keep) {
    try { const d = await api("/api/salj/offers"); S.offers = d.offers; S.smtp = d.smtp; S.pub = d.public; }
    catch (e) { toast(e.message, true); return; }
    const w = $("#slWarn"), msgs = [];
    const adm = can("manage_users");
    if (!S.smtp) msgs.push(adm ? `E-post är inte inställd ännu – <button type="button" class="linkbtn" data-ms>fyll i e-postinställningarna</button> innan du skickar.` : "E-post är inte inställd ännu – be en administratör fylla i e-postinställningarna.");
    else if (!S.pub && adm) msgs.push(`Ingen publik adress för beställningssidan: Beställ-knappen i mejlet öppnar ett färdigskrivet beställningsmejl till er. <button type="button" class="linkbtn" data-ms>Ändra</button>`);
    w.classList.toggle("hidden", !msgs.length); w.innerHTML = msgs.join("<br>");
    const nb = S.offers.reduce((a, o) => a + o.new_orders, 0), b = $("#offerBadge"); b.classList.toggle("hidden", !nb); b.textContent = nb;
    renderList();
    if (keep && S.cur) openOffer(S.cur.id); else if (!S.cur && S.offers.length) openOffer(S.offers[0].id);
    if (window.fxArticlesForPicker && !S.arts) window.fxArticlesForPicker().then(a => { S.arts = a || []; });
  };
  function renderList() {
    $("#slList").innerHTML = S.offers.length ? S.offers.map(o => {
      const sold = o.qty_total - o.qty_left, pct = o.qty_total ? sold / o.qty_total * 100 : 0;
      return `<button type="button" class="offcard ${S.cur && S.cur.id === o.id ? "on" : ""} ${o.status === "closed" ? "closed" : ""}" data-o="${o.id}">
        <b>${esc(o.name)}${o.new_orders ? ` <span class="pill bad">${o.new_orders} ny${o.new_orders > 1 ? "a" : ""}</span>` : ""}${o.status === "closed" ? ` <span class="pill">avslutat</span>` : ""}</b>
        <span class="sub">${o.article_number ? esc(o.article_number) + " · " : ""}${o.best_before ? "bäst före " + esc(o.best_before) + " · " : ""}skickat till ${o.sent} · ${o.orders} beställn.</span>
        <span class="sub">${nq.format(sold)} av ${nq.format(o.qty_total)} ${esc(o.unit)} sålt</span><div class="offbar"><i style="width:${pct}%"></i></div></button>`;
    }).join("") : `<div class="empty">Inga erbjudanden än</div>`;
  }
  $("#slList").addEventListener("click", e => { const b = e.target.closest("[data-o]"); if (b) openOffer(+b.dataset.o); });
  $("#slWarn").addEventListener("click", e => { if (e.target.closest("[data-ms]")) openMailSet(); });

  async function openOffer(id) {
    try { S.cur = await api("/api/salj/offers/" + id); } catch (e) { return toast(e.message, true); }
    renderList(); renderDet();
  }
  function renderDet() {
    const o = S.cur, open = o.status === "open";
    const sold = o.qty_total - o.qty_left;
    $("#slDet").innerHTML = `<div style="display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap">
        <div style="flex:1;min-width:200px"><h3>${esc(o.name)}</h3><div class="small muted">${[o.article_number && "Art.nr " + o.article_number, o.best_before && "Bäst före " + o.best_before,
          o.price != null ? n2.format(o.price) + " kr/" + o.unit + (o.show_price ? "" : " (visas inte)") : "kundens vanliga pris", o.valid_until && "beställ senast " + o.valid_until].filter(Boolean).map(esc).join(" · ")}</div></div>
        ${open ? `<button type="button" class="btn primary" id="odSend">Skicka till kunder…</button>` : ""}
        <button type="button" class="btn" id="odEdit">Ändra</button>
        <button type="button" class="btn" id="odClose">${open ? "Avsluta" : "Öppna igen"}</button></div>
      ${o.sending ? `<div class="hint" style="margin-top:10px">📨 Skickar… ${o.sending.done} av ${o.sending.total} (ett mejl varannan sekund för att inte hamna i skräpposten)</div>` : ""}
      <div class="kv" style="margin:12px 0;max-width:420px"><span>Kvar</span><span class="num"><b>${nq.format(o.qty_left)} ${esc(o.unit)}</b> av ${nq.format(o.qty_total)}</span>
        <span>Beställt</span><span class="num">${nq.format(sold)} ${esc(o.unit)}</span>
        <span>Skickat till</span><span class="num">${o.recipients.filter(r => r.sent_at).length} kunder · ${o.recipients.filter(r => r.opened_at).length} har öppnat sidan</span></div>
      <h4 style="margin:16px 0 0">Beställningar</h4>
      ${o.orders.length ? `<table><thead><tr><th>Kund</th><th class="num">Antal</th><th>Leverans / ref</th><th>Status</th><th></th></tr></thead><tbody>
        ${o.orders.map(s => `<tr><td><b>${esc(s.customer_name || s.email)}</b><span class="sub small muted" style="display:block">${esc(s.customer_number ? "Kundnr " + s.customer_number + " · " : "")}${esc(ts(s.created_at))}${s.comment ? " · " + esc(s.comment) : ""}</span>
            ${s.fortnox_error && s.status !== "fortnox" ? `<span class="small" style="color:var(--out);display:block">Fortnox: ${esc(s.fortnox_error)}</span>` : ""}</td>
          <td class="num"><b>${nq.format(s.qty)}</b> ${esc(o.unit)}</td><td class="small">${esc(s.delivery_date || "–")}${s.reference ? "<br>" + esc(s.reference) : ""}</td>
          <td><span class="${ST[s.status][1]}">${ST[s.status][0]}${s.fortnox_doc ? " " + esc(s.fortnox_doc) : ""}</span></td>
          <td class="nowrap">${s.status === "ny" ? `${o.fortnox_write ? `<button type="button" class="btn sm primary" data-fx="${s.id}" ${s.customer_number ? "" : 'disabled title="Saknar kundnummer"'}>Skapa order i Fortnox</button>` : ""}
              <button type="button" class="btn sm" data-st="hanterad" data-s="${s.id}" title="Ordern är lagd på annat sätt">Hanterad</button><button type="button" class="btn sm" data-st="avböjd" data-s="${s.id}">Avböj</button>`
            : s.status === "avböjd" || s.status === "hanterad" ? `<button type="button" class="btn sm" data-st="ny" data-s="${s.id}">Ångra</button>` : ""}</td></tr>`).join("")}</tbody></table>`
        : `<div class="small muted" style="margin-top:6px">Inga beställningar än.</div>`}
      <h4 style="margin:18px 0 0">Mottagare</h4>
      ${o.recipients.length ? `<table><thead><tr><th>Kund</th><th>E-post</th><th>Skickat</th><th>Öppnat</th></tr></thead><tbody>
        ${o.recipients.map(r => `<tr><td>${esc(r.name || "–")}</td><td class="small">${esc(r.email)}</td><td class="small">${r.sent_at ? esc(ts(r.sent_at)) : r.send_error ? `<span style="color:var(--out)" title="${esc(r.send_error)}">Fel</span>` : "–"}</td><td class="small">${r.opened_at ? esc(ts(r.opened_at)) : "–"}</td></tr>`).join("")}</tbody></table>`
        : `<div class="small muted" style="margin-top:6px">Inte skickat än.</div>`}`;
    if ($("#odSend")) $("#odSend").onclick = openSend;
    $("#odEdit").onclick = () => openOfferDlg(S.cur);
    $("#odClose").onclick = async () => {
      try { S.cur = await api("/api/salj/offers/" + o.id, { method: "PUT", body: { status: open ? "closed" : "open" } }); toast(open ? "Erbjudandet är avslutat – länkarna visar att det är slut" : "Erbjudandet är öppet igen"); window.openOffers(true); }
      catch (e) { toast(e.message, true); }
    };
    $$("#slDet [data-fx]").forEach(b => b.onclick = async () => {
      if (!confirm("Skapa ordern i Fortnox?")) return;
      b.disabled = true;
      try { S.cur = await api(`/api/salj/orders/${b.dataset.fx}/fortnox`, { method: "POST" }); toast("Ordern är skapad i Fortnox"); window.openOffers(true); }
      catch (e) { toast(e.message, true); b.disabled = false; window.openOffers(true); }
    });
    $$("#slDet [data-st]").forEach(b => b.onclick = async () => {
      const st = b.dataset.st;
      if (st === "avböjd" && !confirm("Avböja beställningen? Antalet läggs tillbaka i erbjudandet. Meddela kunden själv.")) return;
      try { S.cur = await api(`/api/salj/orders/${b.dataset.s}`, { method: "PUT", body: { status: st } }); window.openOffers(true); }
      catch (e) { toast(e.message, true); }
    });
  }

  // ---- nytt / ändra erbjudande
  let ofEdit = null;
  function openOfferDlg(o) {
    ofEdit = o || null; const f = $("#ofForm"); f.reset(); $("#ofErr").textContent = ""; $("#ofArtInfo").textContent = "";
    $("#ofTitle").textContent = o ? "Ändra erbjudande" : "Nytt erbjudande";
    $("#ofDel").classList.toggle("hidden", !o || o.orders.length > 0);
    if (o) {
      const a = (S.arts || []).find(x => x.article_number === o.article_number);
      f.art.value = a ? `${a.article_number} – ${a.description}` : o.article_number; f.name.value = o.name; f.unit.value = o.unit;
      f.qty_total.value = nq.format(o.qty_total); f.best_before.value = o.best_before; f.price.value = o.price != null ? String(o.price).replace(".", ",") : "";
      f.min_qty.value = nq.format(o.min_qty || 1); f.valid_until.value = o.valid_until; f.show_price.checked = !!o.show_price; f.message.value = o.message;
    } else { const d = new Date(); d.setDate(d.getDate() + 3); f.valid_until.value = d.toISOString().slice(0, 10); }
    $("#dlgOffer").showModal(); (o ? f.qty_total : f.art).focus();
  }
  $("#slNewBtn").onclick = () => { S.preselect = null; openOfferDlg(null); };
  // från Säljinsikter: nytt erbjudande med artikeln ifylld och kunden förvald när du skickar
  window.saljNewOffer = async function (art, cn) {
    showView("offers");
    if (window.fxArticlesForPicker && !(S.arts && S.arts.length)) S.arts = await window.fxArticlesForPicker();
    S.preselect = cn || null; openOfferDlg(null);
    const a = (S.arts || []).find(x => x.article_number === art), f = $("#ofForm");
    f.art.value = a ? `${a.article_number} – ${a.description}` : art; f.art.dispatchEvent(new Event("change"));
    f.message.value = "Vi tror att den här produkten kan passa er och vill gärna erbjuda den.";
    f.qty_total.focus();
  };
  $("#ofForm").art.addEventListener("change", e => {
    const nr = e.target.value.split(" – ")[0].trim(), a = (S.arts || []).find(x => x.article_number === nr), f = $("#ofForm");
    if (!a) { $("#ofArtInfo").textContent = nr ? "Artikeln finns inte bland Fortnox-artiklarna – kontrollera numret." : ""; return; }
    if (!f.name.value) f.name.value = a.description;
    if (!f.unit.value) f.unit.value = a.unit || "st";
    $("#ofArtInfo").textContent = `Fortnox: ${a.description} · ${a.unit || ""}${a.sales_price ? " · försäljningspris " + n2.format(a.sales_price) + " kr" : ""}`;
    if (!f.price.value && a.sales_price) f.price.placeholder = `Tomt = kundens vanliga pris (${n2.format(a.sales_price)} kr)`;
  });
  $("#ofForm").addEventListener("submit", async e => {
    e.preventDefault(); const f = e.target;
    const body = { article_number: f.art.value.split(" – ")[0].trim(), name: f.name.value.trim(), unit: f.unit.value.trim() || "st", qty_total: f.qty_total.value,
      best_before: f.best_before.value, price: f.price.value.trim(), show_price: f.show_price.checked, min_qty: f.min_qty.value || 1, valid_until: f.valid_until.value, message: f.message.value.trim() };
    try {
      S.cur = await api(ofEdit ? `/api/salj/offers/${ofEdit.id}` : "/api/salj/offers", { method: ofEdit ? "PUT" : "POST", body });
      $("#dlgOffer").close(); toast(ofEdit ? "Erbjudandet sparades" : "Erbjudandet är skapat – välj nu vilka kunder som ska få det"); await window.openOffers(true);
      if (!ofEdit) openSend();
    } catch (err) { $("#ofErr").textContent = err.message; }
  });
  $("#ofDel").onclick = async () => {
    if (!confirm("Ta bort erbjudandet?")) return;
    try { await api(`/api/salj/offers/${ofEdit.id}`, { method: "DELETE" }); $("#dlgOffer").close(); S.cur = null; toast("Erbjudandet togs bort"); $("#slDet").innerHTML = `<div class="empty">Välj ett erbjudande</div>`; window.openOffers(); }
    catch (err) { $("#ofErr").textContent = err.message; }
  };

  // ---- skicka till kunder
  async function openSend() {
    if (!S.smtp) { toast("E-post är inte inställd ännu" + (can("manage_users") ? "" : " – be en administratör"), true); if (can("manage_users")) openMailSet(); return; }
    const o = S.cur; $("#sdErr").textContent = ""; $("#sdExtra").value = ""; $("#sdQ").value = ""; $("#sdOnlyBought").checked = false;
    $("#sdSub").textContent = `${o.name} – ${nq.format(o.qty_left)} ${o.unit} kvar`;
    try { S.cust = await api("/api/salj/customers?article=" + encodeURIComponent(o.article_number || "")); } catch (e) { S.cust = []; }
    const already = new Set(o.recipients.filter(r => r.sent_at).map(r => r.customer_number));
    S.sel = S.preselect ? new Set([S.preselect]) : new Set(S.cust.filter(c => c.bought && c.email && c.active && !c.optout && !c.blocked && !already.has(c.customer_number)).map(c => c.customer_number));
    S.preselect = null;
    S.cust.sort((a, b) => (b.bought ? 1 : 0) - (a.bought ? 1 : 0) || (b.bought?.last || "").localeCompare(a.bought?.last || "") || a.name.localeCompare(b.name, "sv"));
    S.already = already;
    drawCust(); $("#dlgSend").showModal();
    api(`/api/salj/offers/${o.id}/preview`).then(p => { $("#sdPrev").srcdoc = p.html; }).catch(() => {});
  }
  function drawCust() {
    const q = $("#sdQ").value.trim().toLowerCase(), only = $("#sdOnlyBought").checked;
    const list = S.cust.filter(c => c.active && !c.blocked && (!only || c.bought) && (!q || `${c.name} ${c.customer_number} ${c.city} ${c.email}`.toLowerCase().includes(q)));
    const nb = S.cust.filter(c => c.blocked).length;
    $("#sdList").innerHTML = list.length ? list.map(c => `<label class="sdrow"><input type="checkbox" data-c="${esc(c.customer_number)}" ${S.sel.has(c.customer_number) && !c.optout ? "checked" : ""} ${c.email && !c.optout ? "" : "disabled"}>
        <span><b>${esc(c.name)}</b>${S.already.has(c.customer_number) ? ` <span class="pill">redan skickat</span>` : ""}${c.email ? ` <button type="button" class="linkbtn small" data-opt="${esc(c.email)}" data-on="${c.optout ? "" : "1"}" data-cn="${esc(c.customer_number)}">${c.optout ? "avregistrerad – ångra" : "avregistrera"}</button>` : ""}<span class="sub">${esc(c.email || "ingen e-post i Fortnox")}${c.city ? " · " + esc(c.city) : ""}</span></span>
        <span class="small muted" style="text-align:right">${c.bought ? `köpt ${esc(c.bought.last || "")}<br>${nq.format(c.bought.qty || 0)} st totalt` : ""}</span></label>`).join("")
      : `<div class="empty small">Inga kunder${S.cust.length ? " matchar" : " – hämta kunder från Fortnox först (Fortnox → Kunder)"}</div>`;
    $("#sdCount").textContent = `${S.sel.size} kunder valda` + (nb ? ` · ${nb} kunder får inte köpa artikeln (sortimentsregler)` : "");
  }
  $("#sdList").addEventListener("change", e => { const c = e.target.dataset.c; if (c == null) return; e.target.checked ? S.sel.add(c) : S.sel.delete(c); $("#sdCount").textContent = `${S.sel.size} kunder valda`; });
  $("#sdList").addEventListener("click", async e => {
    const b = e.target.closest("[data-opt]"); if (!b) return; e.preventDefault();
    const on = !!b.dataset.on;
    if (on && !confirm(`Avregistrera ${b.dataset.opt}? Kunden får då inga fler erbjudanden.`)) return;
    try { await api("/api/salj/optout", { method: "PUT", body: { email: b.dataset.opt, on, customer_number: b.dataset.cn } });
      const c = S.cust.find(x => x.email === b.dataset.opt); if (c) { c.optout = on; if (on) S.sel.delete(c.customer_number); } drawCust(); }
    catch (err) { toast(err.message, true); }
  });
  $("#sdQ").addEventListener("input", drawCust); $("#sdOnlyBought").addEventListener("change", drawCust);
  $("#sdBought").onclick = () => { S.cust.filter(c => c.bought && c.email && c.active && !c.blocked && !c.optout).forEach(c => S.sel.add(c.customer_number)); drawCust(); };
  $("#sdNone").onclick = () => { S.sel.clear(); drawCust(); };
  $("#sdForm").addEventListener("submit", async e => {
    e.preventDefault();
    const emails = $("#sdExtra").value.split(/[\s,;]+/).map(x => x.trim()).filter(Boolean);
    const n = S.sel.size + emails.length;
    if (!n) { $("#sdErr").textContent = "Välj minst en kund"; return; }
    if (!confirm(`Skicka erbjudandet till ${n} mottagare? Varje kund får ett eget mejl.`)) return;
    $("#sdGo").disabled = true; $("#sdGo").textContent = "Skickar…";
    try {
      const r = await api(`/api/salj/offers/${S.cur.id}/send`, { method: "POST", body: { customers: [...S.sel], emails } });
      S.cur = r; $("#dlgSend").close();
      toast(`Skickar till ${r.result.queued} kunder${r.result.minutes >= 1 ? ` – tar ca ${Math.ceil(r.result.minutes)} min` : ""}${r.result.skipped ? ` (${r.result.skipped} avregistrerade hoppas över)` : ""}`);
      window.openOffers(true); pollSending(r.id);
    } catch (err) { $("#sdErr").textContent = err.message; }
    finally { $("#sdGo").disabled = false; $("#sdGo").textContent = "Skicka"; }
  });

  // under utskick: uppdatera mottagarlistan tills alla är skickade
  function pollSending(id) {
    clearTimeout(S.poll);
    S.poll = setTimeout(async () => {
      if (!S.cur || S.cur.id !== id || $("#view-offers").classList.contains("hidden")) return;
      try { S.cur = await api("/api/salj/offers/" + id); renderDet(); if (S.cur.sending) pollSending(id); else window.openOffers(true); } catch { }
    }, 3000);
  }

  // ---- e-postinställningar
  async function openMailSet() {
    let d; try { d = await api("/api/salj/settings"); } catch (e) { return toast(e.message, true); }
    const f = $("#msForm"); $("#msErr").textContent = "";
    ["smtp_host", "smtp_port", "smtp_security", "smtp_user", "from_email", "from_name", "reply_to", "notify_email", "public_url"].forEach(k => f[k].value = d[k] || "");
    f.smtp_password.value = ""; f.auto_fortnox.checked = d.auto_fortnox === "1" && d.fortnox_write; f.auto_fortnox.disabled = !d.fortnox_write; f.auto_fortnox.title = d.fortnox_write ? "" : "Avstängt tills orderskrivning till Fortnox är i drift"; $("#msHasPw").textContent = d.has_password ? "(sparat)" : "";
    if (!$("#msTestTo").value) $("#msTestTo").value = state.me.email || "";
    $("#dlgMailSet").showModal();
  }
  window.openMailSet = openMailSet;
  $("#slSettingsBtn").onclick = openMailSet;
  const msBody = () => { const f = $("#msForm"), b = {}; ["smtp_host", "smtp_port", "smtp_security", "smtp_user", "from_email", "from_name", "reply_to", "notify_email", "public_url"].forEach(k => b[k] = f[k].value.trim());
    if (f.smtp_password.value) b.smtp_password = f.smtp_password.value; b.auto_fortnox = f.auto_fortnox.checked; return b; };
  $("#msForm").addEventListener("submit", async e => {
    e.preventDefault();
    try { await api("/api/salj/settings", { method: "PUT", body: msBody() }); $("#dlgMailSet").close(); toast("E-postinställningarna sparades"); window.openOffers(true); }
    catch (err) { $("#msErr").textContent = err.message; }
  });
  $("#msTest").onclick = async () => {
    $("#msErr").textContent = "";
    try { await api("/api/salj/settings", { method: "PUT", body: msBody() }); await api("/api/salj/test-mail", { method: "POST", body: { to: $("#msTestTo").value.trim() } }); toast("Testmejlet skickades – kolla inkorgen"); $("#msForm").smtp_password.value = ""; }
    catch (err) { $("#msErr").textContent = err.message; }
  };
  $("#msClearPw").onclick = async () => { if (!confirm("Ta bort det sparade lösenordet?")) return; try { await api("/api/salj/settings", { method: "PUT", body: { clear_password: true } }); $("#msHasPw").textContent = ""; toast("Lösenordet togs bort"); } catch (e) { toast(e.message, true); } };
})();
