// Sälj → Kunder: digital kundfördelning mellan säljare + kundklassificering (Petterssons 4.0, Fas 1)
(function () {
  const C = { d: null, sel: new Set(), f: { q: "", seller: "", county: "", type: "", chain: "", city: "", active: "1" }, limit: 300, imp: null };
  const kr0 = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const kr = v => kr0.format(v || 0) + " kr";
  const edit = () => C.d && C.d.can_edit;

  window.openCustomers = async function () {
    $("#cuList").innerHTML = `<div class="empty">Laddar kunder…</div>`;
    try { C.d = await api("/api/crm/kunder"); } catch (e) { $("#cuList").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    $$("#view-customers [data-crm-edit]").forEach(b => b.classList.toggle("hidden", !edit()));
    fillFilters(); fromLink(); render();
  };

  // Länk från Budget (återkoppling [8]): /?kundfilter=county_unknown|county_other|chain_none#customers
  let linkUsed = false;
  function fromLink() {
    if (linkUsed) return; linkUsed = true;
    const k = new URLSearchParams(location.search).get("kundfilter");
    const set = { county_unknown: ["county", "#crCounty", "__none"], county_other: ["county", "#crCounty", "Övriga Sverige"], chain_none: ["chain", "#crChain", "__none"] }[k];
    if (!set) return;
    C.f[set[0]] = set[2]; C.f.active = ""; const el = $(set[1]); if (el) el.value = set[2]; const ac = $("#crActive"); if (ac) ac.checked = false;
  }

  function fillFilters() {
    const d = C.d, opt = (vals, first) => `<option value="">${first}</option>` + vals.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    const keep = (id, html) => { const v = $(id).value; $(id).innerHTML = html; $(id).value = v; };
    keep("#crSeller", `<option value="">Alla säljare</option><option value="__none">⚠ Saknar ansvarig säljare</option>` + d.sellers.filter(s => s.active).map(s => `<option value="${esc(s.name)}">${esc(s.name)}</option>`).join(""));
    keep("#crCounty", opt([...new Set(d.customers.map(c => c.county).filter(Boolean))].sort(), "Alla län") + `<option value="__none">⚠ Okänt län</option>`);
    keep("#crType", opt([...new Set(d.customers.map(c => c.store_type).filter(Boolean))].sort(), "Alla butikstyper"));
    keep("#crChain", opt([...new Set(d.customers.map(c => c.chain).filter(Boolean))].sort(), "Alla kedjor") + `<option value="__none">⚠ Saknar kedja och butikstyp</option>`);
  }

  function filtered() {
    const f = C.f, q = f.q.trim().toLowerCase();
    return C.d.customers.filter(c => (!q || (c.name + " " + c.customer_number + " " + c.city + " " + c.org).toLowerCase().includes(q))
      && (!f.seller || (f.seller === "__none" ? !c.primary : c.primary === f.seller))
      && (!f.county || (f.county === "__none" ? !c.county : c.county === f.county)) && (!f.type || c.store_type === f.type)
      && (!f.chain || (f.chain === "__none" ? !(c.chain || c.store_type) : c.chain === f.chain))
      && (!f.city || (c.city || "").toLowerCase().includes(f.city.toLowerCase()))
      && (f.active !== "1" || c.year > 0 || !c.primary));
  }

  function chg(a, b) { if (!b) return a ? `<span class="sub" style="color:var(--ok,#2f9e5b)">ny</span>` : ""; const p = Math.round((a - b) / b * 100); return `<span class="sub" style="color:${p >= 0 ? "var(--ok,#2f9e5b)" : "var(--out)"}">${p >= 0 ? "+" : ""}${p} % mot 90 d innan</span>`; }

  // alla aktiva säljare + nuvarande (även om den är inaktiv) – fritt val, förslaget styr inget
  const pickOpts = cur => `<option value="">– välj säljare –</option>` + C.d.sellers.filter(s => s.active || s.id === cur)
    .map(s => `<option value="${s.id}" ${s.id === cur ? "selected" : ""}>${esc(s.name)}${s.active ? "" : " (inaktiv)"}</option>`).join("") + `<option value="__new">+ Ny säljare…</option>`;
  async function newSeller() {
    const name = (prompt("Namn på ny säljare:") || "").trim(); if (!name) return null;
    const refs = (prompt(`Fortnox Vår referens för ${name} (t.ex. initialer, valfritt):`) || "").trim();
    try { const s = await api("/api/crm/saljare", { method: "POST", body: { name, refs } }); C.d.sellers.push(s); toast(`Säljaren ${name} är skapad`); return s; }
    catch (e) { toast(e.message, true); return null; }
  }
  function render() {
    const d = C.d, list = filtered(), none = d.customers.filter(c => !c.primary && c.year > 0);
    // portföljer
    $("#crPorts").innerHTML = d.portfolios.map(p => {
      const miss = p.seller === "(saknar säljare)";
      return `<button type="button" class="crport ${miss ? "miss" : ""} ${(C.f.seller === (miss ? "__none" : p.seller)) ? "on" : ""}" data-port="${esc(miss ? "__none" : p.seller)}">
        <span class="n">${esc(p.seller)}</span><b>${kr(p.year)}</b><span class="m">${p.customers} kunder · ${p.active} aktiva</span>${chg(p.recent, p.prev)}</button>`;
    }).join("");
    $("#crWarn").classList.toggle("hidden", !none.length);
    $("#crWarn").innerHTML = none.length ? `<b>${none.length} kunder med försäljning saknar ansvarig säljare.</b> ${edit() ? `Filtrera fram dem, markera och tilldela – eller använd <b>Godkänn förslag</b> (förslaget kommer från Vår referens på kundens ordrar).` : ""}` : "";
    const rows = list.slice(0, C.limit), allOn = rows.length && rows.every(c => C.sel.has(c.customer_number));
    $("#cuList").innerHTML = `<div class="small muted" style="margin:6px 0">${list.length} kunder${list.length > rows.length ? `, visar ${rows.length}` : ""} · ${kr(list.reduce((a, c) => a + c.year, 0))} senaste 12 mån (orderbaserat)</div>
      <div class="tablewrap"><table class="crtbl"><thead><tr>${edit() ? `<th style="width:28px"><input type="checkbox" id="crAll" ${allOn ? "checked" : ""}></th>` : ""}<th>Kund</th><th>Ort / län</th><th>Typ</th><th>Ansvarig säljare</th><th>Sekundär / ersättare</th><th class="num">12 mån</th><th>Senaste order</th></tr></thead><tbody>
      ${rows.map(c => `<tr data-cn="${esc(c.customer_number)}" class="${C.sel.has(c.customer_number) ? "sel" : ""}">
        ${edit() ? `<td><input type="checkbox" data-sel="${esc(c.customer_number)}" ${C.sel.has(c.customer_number) ? "checked" : ""}></td>` : ""}
        <td><button type="button" class="cl" data-open="${esc(c.customer_number)}"><b>${esc(c.name)}</b></button><span class="sub">${esc(c.customer_number)}${c.price_list ? " · prislista " + esc(c.price_list) : ""}${c.only_orders ? " · finns bara på ordrar" : ""}</span></td>
        <td>${esc(c.city || "–")}<span class="sub">${esc(c.county || "")}</span></td>
        <td>${esc(c.store_type || "–")}<span class="sub">${esc([c.chain, c.segment].filter(Boolean).join(" · "))}${c.manual.length ? " · manuell" : c.store_type ? " · förslag" : ""}</span></td>
        <td>${edit() ? `<select class="crpick ${c.primary ? "" : "none"}" data-pick="${esc(c.customer_number)}">${pickOpts(c.primary_id)}</select>` : c.primary ? `<b>${esc(c.primary)}</b>` : `<span class="muted">–</span>`}
          <span class="sub">${c.primary ? `sedan ${esc(c.since || "–")}${c.district ? " · " + esc(c.district) : ""}` : ""}${!c.primary && c.suggest ? `förslag: ${esc(c.suggest)}${edit() && C.d.sellers.some(s => s.name === c.suggest && s.active) ? ` <button type="button" class="linkbtn" data-accept="${esc(c.customer_number)}">använd</button>` : ""}` : ""}</span></td>
        <td class="small">${esc(c.secondary || "")}${c.substitute ? `<span class="sub">ersättare ${esc(c.substitute)}${c.substitute_until ? " t.o.m. " + esc(c.substitute_until) : ""}</span>` : ""}</td>
        <td class="num">${kr(c.year)}${chg(c.recent, c.prev)}</td><td class="small">${esc(c.last || "–")}</td></tr>`).join("")}
      </tbody></table></div>${list.length > rows.length ? `<button type="button" class="btn" id="crMore" style="margin-top:10px">Visa fler</button>` : ""}`;
    bulkBar();
  }

  function bulkBar() {
    const n = C.sel.size, b = $("#crBulk");
    b.classList.toggle("hidden", !n || !edit());
    if (!n || !edit()) return;
    const so = C.d.sellers.filter(s => s.active).map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join("") + `<option value="">– Ingen (ta bort) –</option><option value="__new">+ Ny säljare…</option>`;
    b.innerHTML = `<b>${n} markerade</b>
      <select id="crRole"><option value="primary">Ansvarig säljare</option><option value="secondary">Sekundär säljare</option><option value="substitute">Tillfällig ersättare</option><option value="district">Distrikt</option><option value="team">Team</option><option value="class">Klassificering</option></select>
      <span id="crRoleVal"><select id="crSid">${so}</select></span>
      <button type="button" class="btn primary sm" id="crApply">Förhandsgranska</button>
      <button type="button" class="btn sm" id="crAcceptSel" title="Ansvarig = föreslagen säljare (från Vår referens) för markerade kunder utan ansvarig">Godkänn förslag</button>
      <button type="button" class="linkbtn" id="crClear">Avmarkera</button>`;
    $("#crRole").onchange = () => {
      const r = $("#crRole").value, box = $("#crRoleVal");
      box.innerHTML = r === "district" || r === "team" ? `<input type="text" id="crVal" placeholder="${r === "district" ? "t.ex. Luleå/Boden" : "t.ex. Team Norr"}" style="width:170px">`
        : r === "class" ? `<select id="crCls"><option value="store_type">Butikstyp</option><option value="chain">Kedja</option><option value="segment">Segment</option><option value="county">Län</option><option value="strategic">Strategisk kund</option><option value="reset">Återgå till förslag</option></select> <span id="crClsVal"></span>`
        : `<select id="crSid">${so}</select>${r === "substitute" ? ` t.o.m. <input type="date" id="crUntil">` : ""}`;
      if (r === "class") { const f = () => { const k = $("#crCls").value, L = { store_type: C.d.store_types, segment: C.d.segments, county: C.d.counties }[k];
        $("#crClsVal").innerHTML = k === "reset" ? "" : k === "strategic" ? `<select id="crV2"><option value="1">Ja</option><option value="0">Nej</option></select>` : L ? `<select id="crV2"><option value="">(tom)</option>${L.map(x => `<option>${esc(x)}</option>`).join("")}</select>` : `<input type="text" id="crV2" placeholder="t.ex. ICA" style="width:140px">`; };
        $("#crCls").onchange = f; f(); }
    };
  }

  async function preview(body) {
    let r; try { r = await api("/api/crm/fordela", { method: "POST", body: { ...body, preview: true } }); } catch (e) { toast(e.message, true); return; }
    const sv = { primary: "Ansvarig säljare", secondary: "Sekundär säljare", substitute: "Ersättare", district: "Distrikt", team: "Team" }[body.role];
    $("#crPvBody").innerHTML = r.changes.length ? `<p class="small muted" style="margin-top:0">${sv} ändras för ${r.changes.length} kunder. Ändringen sparas i historiken.</p>
      <div class="tablewrap" style="max-height:50vh"><table class="crtbl"><thead><tr><th>Kund</th><th>Från</th><th>Till</th></tr></thead><tbody>
      ${r.changes.map(x => `<tr><td>${esc(x.customer)}<span class="sub">${esc(x.customer_number)}</span></td><td>${esc(x.from || "–")}</td><td><b>${esc(x.to || "–")}</b></td></tr>`).join("")}</tbody></table></div>`
      : `<p>Inget ändras – kunderna har redan det värdet.</p>`;
    $("#crPvOk").disabled = !r.changes.length;
    $("#crPvOk").onclick = async () => {
      try { const x = await api("/api/crm/fordela", { method: "POST", body }); toast(`${x.changed} kunder uppdaterade`); $("#dlgCrPv").close(); C.sel.clear(); await window.openCustomers(); }
      catch (e) { toast(e.message, true); }
    };
    $("#dlgCrPv").showModal();
  }

  $("#view-customers").addEventListener("click", async e => {
    const t = e.target;
    const p = t.closest("[data-port]"); if (p) { C.f.seller = C.f.seller === p.dataset.port ? "" : p.dataset.port; $("#crSeller").value = C.f.seller; C.limit = 300; render(); return; }
    const o = t.closest("[data-open]"); if (o) { openCard(o.dataset.open); return; }
    const a = t.closest("[data-accept]"); if (a) { const c = C.d.customers.find(x => x.customer_number === a.dataset.accept), s = C.d.sellers.find(x => x.name === c.suggest);
      if (!s) { toast(`Säljaren ${c.suggest} finns inte i säljarregistret – lägg upp den under Säljare (eller Skapa från Vår referens)`, true); return; }
      preview({ customers: [c.customer_number], role: "primary", seller_id: s.id }); return; }
    if (t.id === "crMore") { C.limit += 500; render(); return; }
    if (t.id === "crAll") { const rows = filtered().slice(0, C.limit); rows.forEach(c => t.checked ? C.sel.add(c.customer_number) : C.sel.delete(c.customer_number)); render(); return; }
    const s = t.closest("[data-sel]"); if (s) { s.checked ? C.sel.add(s.dataset.sel) : C.sel.delete(s.dataset.sel); s.closest("tr").classList.toggle("sel", s.checked); bulkBar(); return; }
    if (t.id === "crClear") { C.sel.clear(); render(); return; }
    if (t.id === "crAcceptSel") {
      const by = {}; let miss = 0;
      [...C.sel].map(cn => C.d.customers.find(c => c.customer_number === cn)).filter(c => c && !c.primary && c.suggest).forEach(c => { const s = C.d.sellers.find(x => x.name === c.suggest); if (s) (by[s.id] = by[s.id] || []).push(c.customer_number); else miss++; });
      const ids = Object.keys(by); if (!ids.length) { toast(miss ? "Föreslagna säljare finns inte i säljarregistret än – skapa dem under Säljare" : "Inga markerade kunder har ett förslag", true); return; }
      if (!confirm(`Godkänna förslaget för ${ids.reduce((a, k) => a + by[k].length, 0)} kunder (${ids.length} säljare)?${miss ? `\n${miss} kunder hoppas över (säljaren finns inte i registret).` : ""}`)) return;
      let n = 0; for (const sid of ids) { try { n += (await api("/api/crm/fordela", { method: "POST", body: { customers: by[sid], role: "primary", seller_id: +sid, note: "förslag från Vår referens" } })).changed; } catch (err) { toast(err.message, true); } }
      toast(`${n} kunder fick ansvarig säljare`); C.sel.clear(); window.openCustomers(); return;
    }
    if (t.id === "crApply") {
      const role = $("#crRole").value, cns = [...C.sel];
      if (role === "class") {
        const k = $("#crCls").value, body = { customers: cns };
        if (k === "reset") body.reset = true; else body[k] = k === "strategic" ? $("#crV2").value === "1" : $("#crV2").value;
        if (!confirm(`Ändra klassificering för ${cns.length} kunder?`)) return;
        try { await api("/api/crm/klass", { method: "POST", body }); toast("Klassificeringen sparad"); C.sel.clear(); window.openCustomers(); } catch (err) { toast(err.message, true); }
        return;
      }
      if (role === "district" || role === "team") { preview({ customers: cns, role, value: $("#crVal").value }); return; }
      preview({ customers: cns, role, seller_id: $("#crSid").value || null, until: $("#crUntil") ? $("#crUntil").value : null });
    }
  });
  $("#view-customers").addEventListener("input", e => {
    const id = e.target.id, map = { crQ: "q", crCity: "city" };
    if (map[id]) { C.f[map[id]] = e.target.value; C.limit = 300; clearTimeout(C.t); C.t = setTimeout(render, 200); }
  });
  $("#view-customers").addEventListener("change", async e => {
    const pk = e.target.closest("[data-pick]");
    if (pk) {
      const cn = pk.dataset.pick, c = C.d.customers.find(x => x.customer_number === cn);
      let sid = pk.value;
      if (sid === "__new") { const s = await newSeller(); if (!s) { pk.value = c.primary_id || ""; return; } sid = String(s.id); }
      const to = C.d.sellers.find(s => String(s.id) === sid);
      try { await api("/api/crm/fordela", { method: "POST", body: { customers: [cn], role: "primary", seller_id: sid || null } });
        toast(to ? `${c.name} → ${to.name}` : `${c.name} saknar nu ansvarig säljare`); window.openCustomers(); }
      catch (err) { toast(err.message, true); pk.value = c.primary_id || ""; }
      return;
    }
    if (e.target.id === "crSid" && e.target.value === "__new") { const s = await newSeller(); if (s) { bulkBar(); $("#crSid").value = s.id; } else e.target.value = ""; return; }
    const map = { crSeller: "seller", crCounty: "county", crType: "type", crChain: "chain", crActive: "active" };
    if (map[e.target.id]) { C.f[map[e.target.id]] = e.target.id === "crActive" ? (e.target.checked ? "1" : "") : e.target.value; C.limit = 300; render(); }
  });

  // kundkort i kundfördelningen: historik + snabbändring
  async function openCard(cn) {
    const c = C.d.customers.find(x => x.customer_number === cn); if (!c) return;
    $("#crCardTitle").textContent = c.name; $("#crCardSub").textContent = [c.customer_number, c.org, c.city, c.county, c.price_list && "prislista " + c.price_list].filter(Boolean).join(" · ");
    let h = { history: [] }; try { h = await api("/api/crm/historik/" + encodeURIComponent(cn)); } catch {}
    $("#crCardBody").innerHTML = `<div class="kv" style="max-width:560px"><span>Ansvarig säljare</span><span><b>${esc(c.primary || "–")}</b>${c.since ? ` sedan ${esc(c.since)}` : ""}${!c.primary && c.suggest ? ` <span class="crsug">förslag: ${esc(c.suggest)}</span>` : ""}</span>
        <span>Sekundär</span><span>${esc(c.secondary || "–")}</span><span>Ersättare</span><span>${esc(c.substitute || "–")}${c.substitute_until ? " t.o.m. " + esc(c.substitute_until) : ""}</span>
        <span>Distrikt / team</span><span>${esc([c.district, c.team].filter(Boolean).join(" · ") || "–")}</span>
        <span>Butikstyp / kedja</span><span>${esc([c.store_type, c.chain].filter(Boolean).join(" · ") || "–")} <span class="muted small">${c.manual.length ? "manuell" : "förslag"}</span></span>
        <span>Segment</span><span>${esc(c.segment || "–")}${c.strategic ? " · strategisk" : ""}</span>
        <span>Senaste 12 mån</span><span><b>${kr(c.year)}</b> (orderbaserat)</span><span>Senaste order</span><span>${esc(c.last || "–")}</span></div>
      <h4 style="margin:16px 0 6px">Historik över kundansvar</h4>
      ${h.history.length ? `<table class="crtbl"><thead><tr><th>Roll</th><th>Säljare</th><th>Från</th><th>Till</th><th>Ändrad av</th></tr></thead><tbody>${h.history.map(x => `<tr><td>${esc(x.role_sv)}</td><td><b>${esc(x.seller || "–")}</b>${x.note ? `<span class="sub">${esc(x.note)}</span>` : ""}</td><td>${esc(x.from_date)}</td><td>${esc(x.to_date || "nu")}</td><td class="small">${esc(x.changed_by || "")}</td></tr>`).join("")}</tbody></table>` : `<div class="small muted">Ingen historik än.</div>`}
      <div style="margin-top:14px;display:flex;gap:8px;flex-wrap:wrap">${edit() ? `<button type="button" class="btn" id="crCardSel">Markera för ändring</button>` : ""}<button type="button" class="btn" id="crCardIns">Öppna säljinsikter för kunden</button></div>`;
    if ($("#crCardSel")) $("#crCardSel").onclick = () => { C.sel.add(cn); $("#dlgCrCard").close(); render(); $("#crBulk").scrollIntoView({ block: "nearest" }); };
    $("#crCardIns").onclick = () => { $("#dlgCrCard").close(); window.openCustInsight && window.openCustInsight(cn); };
    $("#dlgCrCard").showModal();
  }

  // säljare
  function drawSellers() {
    $("#crSlBody").innerHTML = `<table class="crtbl"><thead><tr><th>Namn</th><th>Fortnox Vår referens (alias, komma)</th><th>Distrikt</th><th>Team</th><th>Aktiv</th><th></th></tr></thead><tbody>
      ${C.d.sellers.map(s => `<tr data-sid="${s.id}"><td><input type="text" data-k="name" value="${esc(s.name)}"></td><td><input type="text" data-k="refs" value="${esc(s.refs)}" placeholder="t.ex. AE, Anna E"></td>
        <td><input type="text" data-k="district" value="${esc(s.district)}"></td><td><input type="text" data-k="team" value="${esc(s.team)}"></td>
        <td><input type="checkbox" data-k="active" ${s.active ? "checked" : ""}></td><td><button type="button" class="btn sm" data-save="${s.id}">Spara</button></td></tr>`).join("")}
      <tr data-sid="new"><td><input type="text" data-k="name" placeholder="Ny säljare"></td><td><input type="text" data-k="refs" placeholder="alias i Fortnox"></td><td><input type="text" data-k="district"></td><td><input type="text" data-k="team"></td><td><input type="checkbox" data-k="active" checked></td><td><button type="button" class="btn primary sm" data-save="new">Lägg till</button></td></tr></tbody></table>
      <p class="small muted">Alias kopplar Fortnox <i>Vår referens</i> (t.ex. initialer) till rätt säljare i alla analyser.</p>`;
  }
  $("#crSlBtn").onclick = () => { drawSellers(); $("#dlgCrSl").showModal(); };
  $("#crSlBody").addEventListener("click", async e => {
    const b = e.target.closest("[data-save]"); if (!b) return;
    const tr = b.closest("tr"), g = k => tr.querySelector(`[data-k="${k}"]`), body = { name: g("name").value, refs: g("refs").value, district: g("district").value, team: g("team").value, active: g("active").checked };
    try { if (b.dataset.save === "new") await api("/api/crm/saljare", { method: "POST", body }); else await api("/api/crm/saljare/" + b.dataset.save, { method: "PUT", body });
      toast("Säljaren sparad"); C.d = await api("/api/crm/kunder"); drawSellers(); fillFilters(); render(); } catch (err) { toast(err.message, true); }
  });
  $("#crSlFromRef").onclick = async () => {
    try { const r = await api("/api/crm/saljare/fran-referens", { method: "POST" }); toast(r.created.length ? `Skapade ${r.created.length} säljare: ${r.created.join(", ")}` : "Alla Vår referens finns redan som säljare eller alias");
      C.d = await api("/api/crm/kunder"); drawSellers(); fillFilters(); render(); } catch (err) { toast(err.message, true); }
  };

  // import
  $("#crImpBtn").onclick = () => { C.xlsx = null; $("#crImpText").value = ""; $("#crImpRes").innerHTML = ""; $("#crImpSave").disabled = true; $("#dlgCrImp").showModal(); };
  $("#crImpFile").onchange = async e => { const f = e.target.files[0]; if (!f) return; const buf = await f.arrayBuffer();
    if (/\.xlsx$/i.test(f.name)) { let b = ""; new Uint8Array(buf).forEach(x => b += String.fromCharCode(x)); C.xlsx = btoa(b); $("#crImpText").value = `(Excel-fil: ${f.name} – tryck Granska matchning)`; e.target.value = ""; return; }
    C.xlsx = null; let t = new TextDecoder("utf-8").decode(buf); if (t.includes("�")) t = new TextDecoder("windows-1252").decode(buf); $("#crImpText").value = t; e.target.value = ""; };
  $("#crImpText").addEventListener("input", () => { C.xlsx = null; });
  $("#crImpCheck").onclick = async () => {
    let r; try { r = await api("/api/crm/import", { method: "POST", body: C.xlsx ? { xlsx_b64: C.xlsx } : { csv: $("#crImpText").value } }); } catch (e) { $("#crImpRes").innerHTML = `<div class="warnbox">${esc(e.message)}</div>`; return; }
    C.imp = r.rows;
    const cnt = k => r.rows.filter(x => x.how === k).length;
    $("#crImpRes").innerHTML = `<div class="small" style="margin:8px 0"><b>${r.rows.length} rader:</b> ${cnt("kundnr")} på kundnummer · ${cnt("orgnr")} på org.nr · ${cnt("namn")} på namn · <span style="color:var(--warn)">${cnt("osäker")} osäkra – välj kund</span> · <span style="color:var(--out)">${cnt("none")} utan träff</span></div>
      <div class="tablewrap" style="max-height:48vh"><table class="crtbl"><thead><tr><th style="width:28px"></th><th>Rad i filen</th><th>Matchad kund</th><th>Säljare</th></tr></thead><tbody>
      ${r.rows.map((x, i) => `<tr><td><input type="checkbox" data-imp="${i}" ${x.match && x.how !== "osäker" && !x.duplicate ? "checked" : ""} ${!x.match && !x.candidates.length ? "disabled" : ""}></td>
        <td class="small">${esc([x.input.cn, x.input.name, x.input.org, x.input.city].filter(Boolean).join(" · "))}<span class="sub">rad ${x.line}</span></td>
        <td>${x.match ? `<b>${esc(x.match_name)}</b><span class="sub">${esc(x.match)} · ${esc(x.match_city)} · matchad på ${esc(x.how)}${x.duplicate ? " · <b style='color:var(--warn)'>dubblett i filen</b>" : ""}</span>`
          : x.candidates.length ? `<select data-cand="${i}"><option value="">Välj kund…</option>${x.candidates.map(c => `<option value="${esc(c.customer_number)}">${esc(c.name)} (${esc(c.customer_number)}, ${esc(c.city || "–")})</option>`).join("")}</select>`
          : `<span style="color:var(--out)">Ingen kund hittades</span>`}</td>
        <td>${esc(x.seller || "–")}${x.new_seller ? ` <span class="pill">ny säljare</span>` : ""}${x.secondary ? `<span class="sub">sekundär ${esc(x.secondary)}</span>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
    $("#crImpSave").disabled = false;
  };
  $("#crImpRes").addEventListener("change", e => { const s = e.target.closest("[data-cand]"); if (s) { const i = +s.dataset.cand; C.imp[i].match = s.value || null; const cb = $(`[data-imp="${i}"]`); cb.checked = !!s.value; } });
  $("#crImpSave").onclick = async () => {
    const apply = $$("#crImpRes [data-imp]").filter(x => x.checked).map(x => C.imp[+x.dataset.imp]).filter(x => x.match)
      .map(x => ({ customer_number: x.match, seller: x.seller, secondary: x.secondary, district: x.district, team: x.team }));
    if (!apply.length) { toast("Inga rader valda", true); return; }
    if (!confirm(`Spara kundansvar för ${apply.length} kunder?`)) return;
    try { const r = await api("/api/crm/import", { method: "POST", body: { apply } }); toast(`${r.changed} ändringar sparade${r.new_sellers.length ? `, nya säljare: ${r.new_sellers.join(", ")}` : ""}`); $("#dlgCrImp").close(); window.openCustomers(); }
    catch (err) { toast(err.message, true); }
  };
  $("#crExpBtn").onclick = () => { location.href = "/api/crm/export?format=xlsx"; };
})();
