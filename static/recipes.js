/* Receptdelen – receptlista, receptredigerare, ingredienser, versioner och utskrifter.
 * Använder hjälpfunktioner från index.html: $, $$, esc, api, toast, can, state, fmt, kr, kr2, nf, parseNum. */
(function () {
  "use strict";
  const R = {
    meta: null, ing: new Map(), grp: new Map(), list: [], cur: null, orig: null, dirty: false,
    batch: { weight: null, mode: "raw" }, viewingVersion: null, sel: -1,
  };
  const n1 = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const n2 = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const n3 = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
  const numStr = v => (v == null || v === "" ? "" : String(+(+v).toFixed(6)).replace(".", ","));
  const canEdit = () => can("rec_edit");
  const canCost = () => can("manage_users");  // priser i recepten: bara admin
  window.recDirty = () => R.dirty;
  // saknar näringsvärde = alla näringsvärden är 0 eller tomma
  const noNutr = i => !!i && RecipeCalc.NUTR.every(n => !(+i[n]));
  // recepten är låsta tills man trycker Redigera – då sparas inget av misstag
  const editable = () => canEdit() && R.cur && R.cur.active !== false && !R.viewingOriginal && (R.editing || !R.cur.id || !!R.viewingVersion);

  async function loadMeta() {
    R.meta = await api("/api/rec/meta");
    R.ing = new Map(R.meta.ingredients.map(i => [i.id, i]));
    R.grp = new Map(R.meta.ingredient_groups.map(g => [g.id, g]));
    try { R.smoke = await api("/api/rec/smoke"); } catch { R.smoke = []; }
    if (!state.cats.length) { try { state.cats = await api("/api/categories"); } catch { } }  // kategorinamn i lagerlistorna
  }

  // ======================================================================= receptlista
  window.openRecipes = async function (fresh) {
    await loadMeta();
    imBadge();
    if (canEdit() && window.fxCustomerNames) window.fxCustomerNames();
    const sel = $("#rGroup"), cur = sel.value;
    const def = R.meta.groups.find(g => /aktuella/i.test(g.name) && !/inaktuella/i.test(g.name));
    sel.innerHTML = `<option value="">Alla recept (${R.meta.total})</option>` +
      R.meta.groups.map(g => `<option value="${g.id}">${esc(g.name)} (${g.count})</option>`).join("") +
      (R.meta.modified ? `<option value="modified">Ändrade mot original (${R.meta.modified})</option>` : "") +
      (R.meta.hidden ? `<option value="hidden">Dolda (${R.meta.hidden})</option>` : "") +
      (R.meta.archived ? `<option value="archived">Gamla original (${R.meta.archived})</option>` : "") +
      (canEdit() && R.meta.deleted ? `<option value="deleted">Borttagna (${R.meta.deleted})</option>` : "");
    // när man går till Recept är "Aktuella recept" alltid förvalt; annars behålls valet
    sel.value = !fresh && cur !== "" && [...sel.options].some(o => o.value === cur) ? cur : (def ? String(def.id) : "");
    if (fresh) $("#rQ").value = "";
    await loadList();
    if (R.pendingOpen) { const id = R.pendingOpen; R.pendingOpen = null; await openRecipe(id); return; }
    if (R.cur) renderEditor();
  };
  // öppna ett recept från en annan vy (t.ex. "Används till" på en lagerartikel)
  window.gotoRecipe = id => {
    $$("dialog[open]").forEach(d => d.close());
    if (window.recDirty && R.dirty && R.cur && R.cur.id !== id && !confirm("Du har osparade ändringar i receptet. Lämna ändå?")) return;
    R.dirty = false; R.pendingOpen = id; showView("recipes", true);
  };
  async function loadList() {
    const g = $("#rGroup").value, p = new URLSearchParams(), q = $("#rQ").value.trim();
    // sökning letar i alla grupper (utom borttagna)
    if (g === "deleted") p.set("deleted", 1); else if (g === "modified") p.set("modified", 1); else if (g === "hidden") p.set("hidden", 1); else if (g === "archived") p.set("archived", 1); else if (g && !q) p.set("group", g);
    if (q) p.set("q", q);
    $("#rQHidWrap").classList.toggle("hidden", !can("manage_users"));
    if (q && can("manage_users") && $("#rQHid").checked && g !== "archived") p.set("all_hidden", 1);
    R.searching = !!q && !["deleted", "modified", "hidden", "archived"].includes(g);
    R.list = await api("/api/rec/recipes?" + p);
    renderList();
    const ra = $("#rResetAll");
    if (ra) { ra.classList.toggle("hidden", !(g === "modified" && can("manage_users") && R.list.length)); ra.textContent = `Återställ alla ${R.list.length} till original`; }
  }
  function renderList() {
    if ($("#rCostPdf")) $("#rCostPdf").classList.toggle("hidden", !canCost());
    const box = $("#rList");
    if (!R.list.length) { box.innerHTML = `<div class="empty">Inga recept</div>`; return; }
    const gname = id => (R.meta.groups.find(g => g.id === id) || {}).name;
    box.innerHTML = (R.searching ? `<div class="small muted" style="padding:8px 14px">Sökning i alla grupper · ${R.list.length} träffar</div>` : "") +
      R.list.map(r => `<button class="recitem ${R.cur && R.cur.id === r.id ? "on" : ""} ${R.multi && R.sel.has(r.id) ? "sel" : ""}" data-r="${r.id}">${R.multi ? `<input type="checkbox" class="mchk" tabindex="-1" ${R.sel.has(r.id) ? "checked" : ""}>` : ""}
      <b>${esc(r.name)}${$("#rGroup").value === "archived" ? "" : r.hidden ? ` <span class="pill hid" title="Dolt – bara admin ser receptet">dold</span>` : ""}${r.modified ? ` <span class="pill" title="Ändrat jämfört med originalet">ändrad</span>` : ""}</b><span>${esc([R.searching ? r.groups.map(gname).join(", ") : "", r.customer, r.date, r.signature].filter(Boolean).join(" · "))}</span></button>`).join("");
  }
  let qT; $("#rQ").addEventListener("input", () => { clearTimeout(qT); qT = setTimeout(loadList, 180); });
  $("#rGroup").addEventListener("change", loadList);
  $("#rQHid").addEventListener("change", () => { if ($("#rQ").value.trim()) loadList(); });
  $("#rResetAll").onclick = async () => {
    const n = R.list.length;
    if (!confirm(`Återställa alla ${n} ändrade recept till sina original?\n\nDe nuvarande versionerna sparas i historiken på varje recept.`)) return;
    try { const r = await api("/api/rec/reset-all", { method: "POST" }); toast(`${r.count} recept återställda`); R.cur = null; $("#rEd").innerHTML = `<div class="recempty">Välj ett recept i listan</div>`; await window.openRecipes(); }
    catch (err) { toast(err.message, true); }
  };
  R.sel = new Set();
  $("#rList").addEventListener("click", e => {
    const b = e.target.closest("[data-r]"); if (!b) return;
    if (R.multi) { const id = +b.dataset.r; R.sel.has(id) ? R.sel.delete(id) : R.sel.add(id); renderList(); updMulti(); return; }
    openRecipe(+b.dataset.r);
  });
  // flera satsningslistor: välj recept i listan och skriv ut varje recept med sin fulla sats
  function updMulti() {
    const b = $("#rMultiPrint"); b.classList.toggle("hidden", !R.multi || !R.sel.size); $("#rMultiFull").classList.toggle("hidden", !R.multi);
    b.textContent = `Skriv ut ${R.sel.size} satsningslist${R.sel.size === 1 ? "a" : "or"}`;
  }
  $("#rMulti").onchange = e => { R.multi = e.target.checked; if (!R.multi) R.sel.clear(); renderList(); updMulti(); };
  // Recepturkostnad för alla recept (bara admin ser priser): egen utskriftssida som sparas som PDF
  if ($("#rCostPdf")) $("#rCostPdf").onclick = () => window.open("/recipe-costs.html", "_blank");
  $("#rMultiPrint").onclick = () => {
    if (!R.sel.size) return;
    window.open("/recipe-print.html?" + new URLSearchParams({ ids: [...R.sel].join(","), type: "batch", full: $("#rMultiFull").value }), "_blank");
  };
  $("#rNew").onclick = () => {
    if (R.dirty && !confirm("Du har osparade ändringar. Lämna ändå?")) return;
    const g = $("#rGroup").value;
    setRecipe({ id: null, name: "", customer: "", date: new Date().toISOString().slice(0, 10),
      signature: (state.me.display_name || state.me.username).split(" ").map(w => w[0]).join("").toUpperCase().slice(0, 3),
      batch_weight: 100, reduction: 0, work_cost: 0, pack_cost: 0, casing_cost: 0, margin: 0, info: "",
      groups: g && g !== "deleted" ? [+g] : [], lines: [], active: true });
    R.dirty = true; renderEditor(); setTimeout(() => $("#rEd .namein").focus(), 50);
  };

  async function openRecipe(id) {
    if (R.dirty && !confirm("Du har osparade ändringar. Lämna ändå?")) return;
    try { setRecipe(await api("/api/rec/recipes/" + id)); renderEditor(); window.scrollTo(0, 0); }
    catch (err) { toast(err.message, true); }
  }
  function setRecipe(r) {
    R.cur = JSON.parse(JSON.stringify(r)); R.orig = JSON.stringify(r); R.dirty = false; R.viewingVersion = null; R.viewingOriginal = null; R.editing = false; R.costEdit = false;
    R.batch = { weight: r.batch_weight || 100, mode: "raw" };  // satsvikten är råvarorna (före tillverkningslättnad)
    renderList();
  }
  function markDirty() { R.dirty = JSON.stringify(R.cur) !== R.orig || !R.cur.id; const d = $("#rDirty"); if (d) d.classList.toggle("hidden", !R.dirty); const sb = $("#rSave"); if (sb) sb.disabled = !R.dirty; }

  // ======================================================================= redigerare
  function renderEditor() {
    const r = R.cur, ed = editable(), cost = canCost();
    $("#recWrap").classList.add("editing");
    const groups = R.meta.groups.map(g => `<button type="button" class="gchip ${r.groups.includes(g.id) ? "on" : ""}" data-g="${g.id}" ${ed ? "" : "disabled"}>${esc(g.name)}</button>`).join("");
    $("#rEd").innerHTML = `
      ${R.viewingVersion ? `<div class="vbanner"><span>Du tittar på versionen från <b>${esc(R.viewingVersion.ts.slice(0, 16))}</b> (${esc(R.viewingVersion.who)}). Tryck <b>Spara</b> för att återställa den.</span><button type="button" class="btn sm" id="rVerCancel">Avbryt</button></div>` : ""}
      ${R.viewingOriginal ? `<div class="vbanner"><span>Du tittar på <b>originalet</b> från ${esc((R.viewingOriginal.ts || "").slice(0, 16))}.</span>${canEdit() ? `<button type="button" class="btn sm primary" id="rDoReset">Återställ till originalet</button>` : ""}<button type="button" class="btn sm" id="rOrigCancel">Tillbaka</button></div>`
        : r.id && r.modified && !R.viewingVersion ? `<div class="vbanner mod"><span><b>Ändrat jämfört med originalet</b>${r.original_ts ? ` (original från ${esc(r.original_ts.slice(0, 10))})` : ""}.</span>
          <button type="button" class="btn sm" id="rShowOrig">Visa original</button>
          ${canEdit() ? `<button type="button" class="btn sm" id="rDoReset">Återställ till original</button>` : ""}
          ${can("manage_users") ? `<button type="button" class="btn sm" id="rSetOrig" title="Det som står nu blir det nya originalet">Gör till nytt original</button>` : ""}</div>` : ""}
      ${r.archived ? `<div class="vbanner hid"><span>📦 <b>Gamla original</b> – sparat som säkerhetskopia. Syns bara under "Gamla original" och kommer inte med i sökningar.</span></div>` : ""}
      ${r.hidden && !r.archived ? `<div class="vbanner hid"><span>🔒 <b>Dolt recept</b> – bara admin ser det.</span><button type="button" class="btn sm" id="rUnhide">Visa för alla</button></div>` : ""}
      ${r.active === false ? `<div class="vbanner"><span>Receptet är borttaget.</span>${canEdit() ? `<button type="button" class="btn sm" id="rRestore">Återställ receptet</button>` : ""}</div>` : ""}
      <div class="rechead">
        <button type="button" class="btn ghost sm" id="rBack" style="margin:-6px 0 6px -8px">← Alla recept</button>
        ${!ed && canEdit() && r.id && r.active !== false && !R.viewingOriginal && !R.viewingVersion
          ? `<div class="namerow"><input class="namein" id="rName" value="${esc(r.name)}" disabled><button type="button" class="btn sm" id="rRename" title="Byt namn på receptet">✎ Byt namn</button></div>`
          : `<input class="namein" id="rName" value="${esc(r.name)}" placeholder="Receptets namn" ${ed ? "" : "disabled"}>`}
        <div class="recmeta">
          <label class="f">Kund<input type="text" data-h="customer" list="fxCustList" value="${esc(r.customer)}" ${ed ? "" : "disabled"}></label>
          <label class="f">Datum<input type="date" data-h="date" value="${esc(r.date)}" ${ed ? "" : "disabled"}></label>
          <label class="f">Signatur<input type="text" data-h="signature" value="${esc(r.signature)}" ${ed ? "" : "disabled"}></label>
          <label class="f">Rökprogram<select id="rSmoke" ${canEdit() && r.id && r.active !== false && !R.viewingOriginal && !R.viewingVersion ? "" : "disabled"}>
            <option value="">– Inget –</option>${(R.smoke || []).map(p => `<option value="${p.id}" ${p.id === r.smoke_id ? "selected" : ""}>${esc(smokeLabel(p))}</option>`).join("")}
            ${canEdit() ? `<option value="__new">+ Nytt rökprogram…</option>` : ""}</select></label>
        </div>
        <div class="gchips" id="rGroups">${groups}</div>
        <div class="recbtns">
          ${ed ? `<button type="button" class="btn primary" id="rSave" ${R.dirty ? "" : "disabled"}>Spara</button>
                 ${r.id && !R.viewingVersion ? `<button type="button" class="btn" id="rEditEnd">${R.dirty ? "Avbryt ändringar" : "Klar"}</button>` : ""}
                 <span class="dirty ${R.dirty ? "" : "hidden"}" id="rDirty">● Osparade ändringar</span>`
            : canEdit() && r.active !== false && r.id && !R.viewingOriginal ? `<button type="button" class="btn" id="rEditStart">✎ Redigera recept</button>
              <button type="button" class="btn" id="rInfoBtn" title="Ändra namn, kund, datum och signatur">Ändra uppgifter</button>
              <button type="button" class="btn" id="rCopy2" title="Skapa ett nytt recept med samma innehåll">Kopiera till nytt</button>` : ""}
          <span class="grow"></span>
          ${can("manage_users") && r.id && !r.hidden && !R.viewingOriginal ? `<button type="button" class="btn" id="rHide" title="Bara admin kommer att se receptet">🔒 Dölj</button>` : ""}
          <button type="button" class="btn" id="rPrintBatch">Satsningslista</button>
          <button type="button" class="btn" id="rPrintCard">Skriv ut recept</button>
          ${ed && r.id ? `<button type="button" class="btn" id="rCopy" title="Skapa ett nytt recept med samma innehåll">Kopiera</button>
            <button type="button" class="btn" id="rVer">Historik${r.versions ? ` (${r.versions})` : ""}</button>
            <button type="button" class="btn danger" id="rDel">Ta bort</button>` : ""}
        </div>
        ${r.updated_by ? `<div class="small muted" style="margin-top:8px">Senast sparat ${esc((r.updated_at || "").slice(0, 16))} av ${esc(r.updated_by)}</div>` : ""}
      </div>
      <div class="recbody">
        <div>
          <div class="card">
            <div id="rAlg"></div>
            <table class="lines" id="rLines"><thead><tr><th></th><th>Ingrediens</th><th class="num">Vikt kg</th><th class="num">%</th>
              ${cost ? `<th class="num">kr/kg</th><th class="num">Kostnad</th>` : ""}<th class="num">Sats kg</th><th></th></tr></thead><tbody></tbody><tfoot></tfoot></table>
            <div class="lnlegend" id="rLegend"></div>
            ${ed ? `<div class="addrow"><input type="search" id="rAdd" placeholder="+ Lägg till ingrediens – skriv namnet…" autocomplete="off"><div class="suggest hidden" id="rSug"></div></div>` : ""}
          </div>
          <div class="recpanel" style="margin-top:14px">
            <h3>Receptinformation</h3>
            <textarea id="rInfo" rows="5" style="resize:vertical" ${ed ? "" : "disabled"} placeholder="Instruktioner, ingrediensförteckning, allergener…">${esc(r.info)}</textarea>
          </div>
          <div class="recpanel"><h3>Ingrediensförteckning (förslag)</h3><div class="decl" id="rDecl"></div></div>
          ${r.smoke || canEdit() ? `<div class="recpanel"><h3>Rökprogram${canEdit() ? ` <button type="button" class="linkbtn" id="rSmokeEdit" style="padding:0 0 0 6px;font-size:13px;font-family:inherit">${r.smoke ? "Ändra programmet" : "Hantera rökprogram"}</button>` : ""}</h3>
            ${r.smoke ? smokeTable(r.smoke) : `<div class="small muted">Inget rökprogram valt. Välj ett under Rökprogram ovan – det skrivs ut på satsningslistan.</div>`}</div>` : ""}
        </div>
        <div id="rPanels"></div>
      </div>`;
    bindEditor();
    recalc();
  }

  function bindEditor() {
    const ed = editable();
    $("#rBack").onclick = () => { $("#recWrap").classList.remove("editing"); };
    if (ed) {
      $("#rName").oninput = e => { R.cur.name = e.target.value; markDirty(); };
      $$("#rEd [data-h]").forEach(i => i.oninput = () => { R.cur[i.dataset.h] = i.value; markDirty(); });
      $("#rInfo").oninput = e => { R.cur.info = e.target.value; markDirty(); };
      $("#rGroups").onclick = e => {
        const b = e.target.closest("[data-g]"); if (!b) return;
        const id = +b.dataset.g, i = R.cur.groups.indexOf(id);
        i >= 0 ? R.cur.groups.splice(i, 1) : R.cur.groups.push(id);
        b.classList.toggle("on", i < 0); markDirty();
      };
      $("#rSave").onclick = save;
      bindAdd();
      if ($("#rCopy")) $("#rCopy").onclick = copyRecipe;
      if ($("#rDel")) $("#rDel").onclick = delRecipe;
      if ($("#rVer")) $("#rVer").onclick = showVersions;
    }
    if ($("#rVerCancel")) $("#rVerCancel").onclick = () => openRecipe(R.cur.id);
    if ($("#rEditStart")) $("#rEditStart").onclick = () => { R.editing = true; renderEditor(); };
    // snabbväg: Ändra tillverkningslättnad låser upp receptet och ställer markören i fältet
    $("#rEd").onclick = e => {
      if (e.target.id !== "rRedEdit") return;
      R.editing = true; renderEditor();
      const el = $('#rPanels [data-p="reduction"]'); if (el) { el.focus(); el.select(); el.scrollIntoView({ block: "center" }); }
    };
    if ($("#rSmoke")) $("#rSmoke").onchange = async e => {
      const v = e.target.value;
      if (v === "__new") { e.target.value = R.cur.smoke_id || ""; openSmoke(null, true); return; }
      if (R.dirty) { toast("Spara eller avbryt ändringarna i receptet först", true); e.target.value = R.cur.smoke_id || ""; return; }
      try { const r2 = await api(`/api/rec/recipes/${R.cur.id}/info`, { method: "PUT", body: { smoke_id: v ? +v : null } });
        const keep = R.batch; setRecipe(r2); R.batch = keep; renderEditor(); toast(v ? "Rökprogrammet kopplades" : "Rökprogrammet togs bort från receptet"); }
      catch (err) { toast(err.message, true); }
    };
    if ($("#rSmokeEdit")) $("#rSmokeEdit").onclick = () => openSmoke(R.cur.smoke_id || null);
    if ($("#rInfoBtn")) $("#rInfoBtn").onclick = () => openInfo("edit");
    if ($("#rRename")) $("#rRename").onclick = () => openInfo("edit");
    if ($("#rRename")) $(".namerow").ondblclick = () => openInfo("edit");
    const setHidden = async on => {
      if (R.dirty && !confirm("Du har osparade ändringar som inte följer med. Fortsätta?")) return;
      try { const r = await api(`/api/rec/recipes/${R.cur.id}/hidden`, { method: "PUT", body: { hidden: on } }); const keep = R.batch; setRecipe(r); R.batch = keep;
        toast(on ? "Receptet är dolt – bara admin ser det" : "Receptet visas för alla igen"); await window.openRecipes(); }
      catch (err) { toast(err.message, true); }
    };
    if ($("#rHide")) $("#rHide").onclick = () => setHidden(true);
    if ($("#rUnhide")) $("#rUnhide").onclick = () => setHidden(false);
    if ($("#rCopy2")) $("#rCopy2").onclick = () => openInfo("copy");
    if ($("#rEditEnd")) $("#rEditEnd").onclick = () => {
      if (R.dirty && !confirm("Släng de osparade ändringarna?")) return;
      const keep = R.batch; setRecipe(JSON.parse(R.orig)); R.batch = keep; renderEditor();
    };
    if ($("#rShowOrig")) $("#rShowOrig").onclick = async () => {
      try {
        const o = await api(`/api/rec/recipes/${R.cur.id}/original`), d = o.data, keep = R.batch, cur = R.cur;
        d.id = cur.id; d.updated_at = cur.updated_at; d.updated_by = cur.updated_by; d.versions = cur.versions; d.active = cur.active; d.modified = cur.modified; d.original_ts = cur.original_ts;
        d.lines = d.lines.filter(l => R.ing.has(l.ingredient_id)).map(l => ({ ingredient_id: l.ingredient_id, weight: l.weight }));
        R.cur = d; R.viewingOriginal = o; R.batch = keep; renderEditor();
      } catch (err) { toast(err.message, true); }
    };
    if ($("#rOrigCancel")) $("#rOrigCancel").onclick = () => openRecipe(R.cur.id);
    if ($("#rDoReset")) $("#rDoReset").onclick = async () => {
      if (!confirm("Återställa receptet till originalet? Det nuvarande receptet sparas i historiken.")) return;
      try { const r = await api(`/api/rec/recipes/${R.cur.id}/reset`, { method: "POST" }); const keep = R.batch; setRecipe(r); R.batch = keep; toast("Receptet är återställt till originalet"); await refreshMetaAndList(); renderEditor(); }
      catch (err) { toast(err.message, true); }
    };
    if ($("#rSetOrig")) $("#rSetOrig").onclick = async () => {
      if (!confirm(`Göra receptet som det ser ut nu till det nya originalet?\n\nDet gamla originalet sparas som säkerhetskopia under "Gamla original": "${R.cur.name} (gamla)".`)) return;
      try { const r = await api(`/api/rec/recipes/${R.cur.id}/set-original`, { method: "POST" }); const old = r.old_original; delete r.old_original;
        const keep = R.batch; setRecipe(r); R.batch = keep; toast(old ? `Nytt original sparat. Det gamla finns under Gamla original som "${old.name}"` : "Nytt original sparat"); await refreshMetaAndList(); renderEditor(); }
      catch (err) { toast(err.message, true); }
    };
    if ($("#rRestore")) $("#rRestore").onclick = async () => { await api(`/api/rec/recipes/${R.cur.id}/restore`, { method: "POST" }); toast("Receptet är återställt"); await window.openRecipes(); openRecipe(R.cur.id); };
    $("#rPrintBatch").onclick = () => printRecipe("batch");
    // admin: klicka på en ingrediens för att ändra dess näringsvärden (gäller i alla recept)
    $("#rLines").addEventListener("click", async e => {
      const rn = e.target.closest("[data-ingren]");
      if (rn && can("manage_users")) {
        const ing = R.ing.get(+rn.dataset.ingren); if (!ing) return;
        const nn = (prompt(`Nytt namn på ${ing.name}` + (ing.used > 1 ? `\n\nGäller i alla ${ing.used} recept som använder ingrediensen.` : ""), ing.name) || "").trim();
        if (!nn || nn === ing.name) return;
        const dup = [...R.ing.values()].find(x => x.id !== ing.id && x.name.trim().toLowerCase() === nn.toLowerCase());
        if (dup && !confirm(`Det finns redan en ingrediens som heter "${dup.name}". Döpa om ändå?\n\n(Vill du i stället använda den i det här receptet, använd ⇄ byt.)`)) return;
        try { await api("/api/rec/ingredients/" + ing.id, { method: "PUT", body: { name: nn } }); }
        catch (err) { toast(err.message, true); return; }
        toast(`Ingrediensen heter nu ${nn}`); await loadMeta(); recalc(); return;
      }
      const b = e.target.closest("[data-ingopen]"); if (!b || !can("manage_users")) return;
      if (!stockItems.length) { try { stockItems = await api("/api/items"); } catch { stockItems = []; } }
      R.ingFromRecipe = true; openIng(R.ing.get(+b.dataset.ingopen));
      $("#dlgIng").addEventListener("close", () => { R.ingFromRecipe = false; }, { once: true });
    });
    $("#rPrintCard").onclick = () => printRecipe("card");
  }

  function linesHtml(c) {
    const ed = editable(), cost = canCost();
    return c.lines.map((l, i) => `<tr class="${l.raw ? "raw" : "dry"} ${noNutr(l.ing) ? "nonutr" : ""}" data-i="${i}">
      <td class="hm small muted num">${i + 1}</td>
      <td class="nm">${can("manage_users") ? `<button type="button" class="ingopen" data-ingopen="${l.ingredient_id}" title="Ändra näringsvärden och pris för ${esc(l.name)}">${esc(l.name)}</button> <button type="button" class="swapbtn" data-ingren="${l.ingredient_id}" title="Döp om ingrediensen (gäller i alla recept)">✎ döp om</button>` : `<b>${esc(l.name)}</b>`}${swapOk() ? ` <button class="swapbtn" type="button" data-swap="${i}" title="Byt mot en annan råvara – bara i det här receptet (vikten behålls)">⇄ byt</button>` : ""}<span class="sub">${esc((l.group && l.group.name) || "")}${l.ing.is_meat ? " · kött" : ""}${l.allergens.length ? ` <span class="algpill" title="Allergen">⚠ ${esc(l.allergens.join(", "))}</span>` : ""}${noNutr(l.ing) ? ` · <span style="color:#9a5b00;font-weight:600">saknar näringsvärde</span>` : ""}${cost && l.price_missing && l.weight ? ` · <span style="color:var(--out)">pris saknas</span>` : ""}</span></td>
      <td class="num">${ed ? `<input class="w" type="text" inputmode="decimal" data-w="${i}" value="${numStr(l.weight)}">` : `<b>${n3.format(l.weight)}</b>`}</td>
      <td class="num small hm">${n1.format(l.pct)} %</td>
      ${cost ? `<td class="num small hm">${l.price ? n2.format(l.price) : "–"}${l.ing.price_source === "lager" ? `<span class="src" title="${l.ing.item_recipe_price != null ? "Receptpris" : "Lagerpris"} från lagret: ${esc(l.ing.item_name || "")}">lager</span>` : l.ing.price_source === "fortnox" ? `<span class="src" style="background:#e4ebf4;color:var(--info)" title="Pris från Fortnox: ${esc(l.ing.fx_description || "")}">fortnox</span>` : ""}</td><td class="num small hm">${n2.format(l.cost)}</td>` : ""}
      <td class="num ${R.batch.mode === "ingredient" && l.ingredient_id === R.batch.ingId ? "basis" : ""}">${n3.format(l.batch_kg)}<span class="sub" style="display:inline;margin-left:3px">kg</span></td>
      <td class="num" style="white-space:nowrap">${ed ? `<button class="mv" type="button" data-up="${i}" title="Flytta upp">↑</button><button class="mv" type="button" data-dn="${i}" title="Flytta ner">↓</button><button class="rm" type="button" data-rm="${i}" title="Ta bort raden">✕</button>` : ""}</td></tr>`).join("")
      || `<tr><td colspan="8" class="empty">Inga ingredienser ännu${ed ? " – lägg till nedan" : ""}</td></tr>`;
  }

  function recalc(keepFocus) {
    const c = RecipeCalc.compute(R.cur, R.ing, R.grp, effBatch());
    R.calc = c;
    const ab = $("#rAlg");
    if (ab) ab.innerHTML = c.allergens.length ? `<div class="algbox">⚠ <b>Innehåller allergener:</b> ${c.allergens.map(a => `<b>${esc(a.name)}</b> <span class="muted">(${esc(a.from.join(", "))})</span>`).join(", ")}</div>` : "";
    const tb = $("#rLines tbody");
    const active = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.w : null;
    const caret = active != null ? document.activeElement.selectionStart : null;
    if (!keepFocus) tb.innerHTML = linesHtml(c);
    else { // uppdatera bara beräknade celler så att markören stannar kvar
      c.lines.forEach((l, i) => {
        const tr = tb.querySelector(`tr[data-i="${i}"]`); if (!tr) return;
        const cells = tr.children, cost = canCost();
        cells[3].textContent = n1.format(l.pct) + " %";
        if (cost) cells[5].textContent = n2.format(l.cost);
        cells[cost ? 6 : 4].innerHTML = `${n3.format(l.batch_kg)}<span class="sub" style="display:inline;margin-left:3px">kg</span>`;
      });
    }
    const cost = canCost();
    $("#rLines tfoot").innerHTML = `<tr><td></td><td>Summa</td><td class="num">${n3.format(c.total)}</td><td class="num">100 %</td>
      ${cost ? `<td class="num">${c.total ? n2.format(c.lines.reduce((a, l) => a + l.cost, 0) / c.total) : ""}</td><td class="num">${n2.format(c.lines.reduce((a, l) => a + l.cost, 0))}</td>` : ""}
      <td class="num">${n3.format(c.batch.raw)}</td><td></td></tr>`;
    if (!keepFocus) bindLines();
    if (active != null && !keepFocus) { const inp = tb.querySelector(`[data-w="${active}"]`); if (inp) { inp.focus(); try { inp.setSelectionRange(caret, caret); } catch {} } }
    renderPanels(c);
    const nn = c.lines.filter(l => noNutr(l.ing)).length, np = canCost() ? c.lines.filter(l => l.price_missing && l.weight).length : 0;
    if ($("#rLegend")) $("#rLegend").innerHTML = nn || np ? `${nn ? `<span><i style="background:#fbe3bd"></i>${nn} ${nn === 1 ? "ingrediens saknar" : "ingredienser saknar"} näringsvärde – näringsdeklarationen blir för låg</span>` : ""}${np ? `<span style="color:var(--out)">${np} saknar pris</span>` : ""}` : "";
    // ingrediensförteckning: beräknad ordning, eller egen ordning som kan flyttas och återställas
    const od = RecipeCalc.orderDecl(c, R.cur.decl_order), canMove = canEdit() && R.cur.id && R.cur.active !== false && !R.viewingOriginal && !R.viewingVersion;
    const items = od.items.map(it => ({ t: it.t, k: it.k, html: it.t === "main" ? `<span title="${esc(it.d.from.join(", "))}${it.d.allergen ? " – allergen" : ""}">${it.d.allergen ? `<b class="alg">${esc(it.d.name)}</b>` : esc(it.d.name)}</span> <span class="muted">${n1.format(it.d.pct)} %</span>`
      : `<span class="last" title="Tillsats">${esc(it.x)}</span>` }));
    $("#rDecl").innerHTML = items.length
      ? (od.changed ? `<div class="declmod">✎ <b>Ändrad ordning</b> – skiljer sig från den beräknade (fallande vikt, tillsatser sist).${canMove ? ` <button type="button" class="btn sm" id="rDeclReset">Återställ till beräknad</button>` : ""}</div>` : "")
        + (canMove ? `<ol class="declist">${items.map((it, i) => `<li class="${it.t}"><span class="dtxt">${it.html}</span><span class="dbtn"><button type="button" class="mv" data-dmv="${i}" data-d="-1" title="Flytta upp" ${i === 0 ? "disabled" : ""}>↑</button><button type="button" class="mv" data-dmv="${i}" data-d="1" title="Flytta ner" ${i === items.length - 1 ? "disabled" : ""}>↓</button></span></li>`).join("")}</ol>`
          : items.map(it => it.html).join(", "))
        + `<div class="declbar"><button type="button" class="btn sm" id="rDeclCopy">Kopiera text</button><span class="small muted">Utan procent. Kontrollera alltid mot gällande regler.</span></div>`
      : `<span class="muted">–</span>`;
    if ($("#rDeclCopy")) $("#rDeclCopy").onclick = () => { navigator.clipboard?.writeText(od.text).then(() => toast("Ingrediensförteckningen kopierades")).catch(() => prompt("Kopiera:", od.text)); };
    const saveDecl = async order => {
      try { const r2 = await api(`/api/rec/recipes/${R.cur.id}/decl`, { method: "PUT", body: { order } });
        R.cur.decl_order = r2.decl_order; const o = JSON.parse(R.orig); o.decl_order = r2.decl_order; R.orig = JSON.stringify(o); recalc(); }
      catch (err) { toast(err.message, true); }
    };
    $$("#rDecl [data-dmv]").forEach(b => b.onclick = () => {
      const i = +b.dataset.dmv, j = i + +b.dataset.d, list = items.slice();
      [list[i], list[j]] = [list[j], list[i]];
      saveDecl({ all: list.map(x => x.k) });
    });
    if ($("#rDeclReset")) $("#rDeclReset").onclick = () => { if (confirm("Återställa till den beräknade ordningen (fallande vikt)?")) saveDecl(null).then(() => toast("Ordningen är återställd")); };
  }

  function bindLines() {
    const tb = $("#rLines tbody");
    tb.oninput = e => {
      const i = e.target.dataset.w; if (i == null) return;
      const v = parseNum(e.target.value);
      R.cur.lines[+i].weight = isNaN(v) ? 0 : v;
      markDirty(); recalc(true);
    };
    tb.onkeydown = e => {
      if (e.target.dataset.w == null || !["Enter", "ArrowDown", "ArrowUp"].includes(e.key)) return;
      e.preventDefault();
      const ins = $$("#rLines input.w"), k = ins.indexOf(e.target) + (e.key === "ArrowUp" ? -1 : 1);
      if (ins[k]) { ins[k].focus(); ins[k].select(); } else if ($("#rAdd")) $("#rAdd").focus();
    };
    tb.onfocusin = e => { if (e.target.dataset.w != null) e.target.select(); };
    tb.onclick = e => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.swap != null) { openSwap(+b.dataset.swap); return; }
      const L = R.cur.lines;
      if (b.dataset.rm != null) L.splice(+b.dataset.rm, 1);
      else if (b.dataset.up != null && +b.dataset.up > 0) { const i = +b.dataset.up; [L[i - 1], L[i]] = [L[i], L[i - 1]]; }
      else if (b.dataset.dn != null && +b.dataset.dn < L.length - 1) { const i = +b.dataset.dn; [L[i + 1], L[i]] = [L[i], L[i + 1]]; }
      else return;
      markDirty(); recalc();
    };
  }

  // ---- lägg till ingrediens (sök)
  function bindAdd() {
    const inp = $("#rAdd"), box = $("#rSug");
    let hits = [];
    const render = () => {
      const t = inp.value.trim().toLowerCase();
      if (!t) { box.classList.add("hidden"); return; }
      const used = new Set(R.cur.lines.map(l => l.ingredient_id));
      const words = t.split(/\s+/);
      hits = R.meta.ingredients.filter(i => i.active && !used.has(i.id) && words.every(w => i.name.toLowerCase().includes(w)))
        .sort((a, b) => (a.name.toLowerCase().startsWith(t) ? 0 : 1) - (b.name.toLowerCase().startsWith(t) ? 0 : 1) || b.used - a.used || a.name.localeCompare(b.name, "sv"))
        .slice(0, 12);
      R.sel = hits.length ? 0 : -1;
      box.innerHTML = hits.length ? hits.map((i, k) => `<button type="button" data-k="${k}" class="${k === 0 ? "on" : ""}">${esc(i.name)}<span>${esc((R.grp.get(i.group_id) || {}).name || "")}</span></button>`).join("")
        : `<div class="small muted" style="padding:10px 12px">Ingen ingrediens hittades${can("rec_ingredients") ? " – lägg upp den under Ingredienser" : ""}</div>`;
      box.classList.remove("hidden");
    };
    const pick = k => {
      const i = hits[k]; if (!i) return;
      R.cur.lines.push({ ingredient_id: i.id, weight: 0 });
      inp.value = ""; box.classList.add("hidden"); markDirty(); recalc();
      const ins = $$("#rLines input.w"); const last = ins[ins.length - 1]; if (last) { last.focus(); last.select(); }
    };
    inp.oninput = render;
    inp.onkeydown = e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); if (!hits.length) return;
        R.sel = (R.sel + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length;
        $$("#rSug button").forEach((b, k) => b.classList.toggle("on", k === R.sel));
      } else if (e.key === "Enter") { e.preventDefault(); pick(R.sel); }
      else if (e.key === "Escape") box.classList.add("hidden");
    };
    box.onmousedown = e => { const b = e.target.closest("[data-k]"); if (b) { e.preventDefault(); pick(+b.dataset.k); } };
    inp.onblur = () => setTimeout(() => box.classList.add("hidden"), 150);
  }

  // satsning utifrån en given mängd av en ingrediens (t.ex. 15 kg lammkött): räkna om till råvaruvikt
  // rader för övrigt material; key "r" = receptet (per kg), "p<k>" = Fortnox-produkt nr k (per förpackning)
  function matRows(ms, key, per, ed) {
    const cost = canCost();
    return ms.map((m, j) => `<div class="fxm"><span>${esc(m.name)}${m.active ? "" : " (borttagen)"}</span>
        ${ed ? `<input type="text" inputmode="decimal" data-mq="${key}:${j}" value="${numStr(m.qty)}" title="Mängd per ${esc(per)}">` : `<b>${n3.format(m.qty)}</b>`}<span class="u">${esc(m.unit || "st")}/${esc(per)}</span>
        ${cost && m.cost != null ? `<span class="c">${n2.format(m.cost)} kr</span>` : ""}
        ${ed ? `<label class="dd" title="Dra från lagret när ordern är klar"><input type="checkbox" data-md="${key}:${j}" ${m.deduct ? "checked" : ""}> dra från lager</label><button type="button" class="rm" data-mrm="${key}:${j}" title="Ta bort">✕</button>` : m.deduct ? `<span class="sub">dras från lager</span>` : ""}</div>`).join("")
      + (ed ? `<input type="text" class="fxmadd" data-madd="${key}" list="rMatList" placeholder="+ Lägg till material per ${esc(per)}${key === "r" ? " (nät, clips …)" : " (film, etikett, tråg …)"}" autocomplete="off">` : "");
  }
  function effBatch() {
    const b = R.batch;
    if (b.mode !== "ingredient") return b;
    const lines = R.cur.lines || [], total = lines.reduce((a, l) => a + (+l.weight || 0), 0);
    const ln = lines.find(l => l.ingredient_id === b.ingId);
    if (!ln || !(+ln.weight > 0) || !total) return { weight: 0, mode: "raw" };
    return { weight: (b.ingKg || 0) * total / +ln.weight, mode: "raw" };
  }
  // ---- paneler
  function renderPanels(c) {
    const r = R.cur, ed = editable(), cost = canCost(), N = c.nutrition;
    const inp = (key, val, w) => ed ? `<input type="text" inputmode="decimal" data-p="${key}" value="${numStr(val)}" style="width:${w || 96}px">` : `<b>${n2.format(+val || 0)}</b>`;
    let h = `
      <div class="recpanel"><h3>Satsning</h3>
        <div class="kv">
          <span>Utgå från</span><span><select id="rBatchM" style="width:auto;min-height:30px;padding:3px 6px"><option value="raw">Råvaror (före lättnad)</option><option value="finished" ${R.batch.mode === "finished" ? "selected" : ""}>Färdig vara (efter lättnad)</option><option value="ingredient" ${R.batch.mode === "ingredient" ? "selected" : ""}>En ingrediens</option></select></span>
          ${R.batch.mode === "ingredient" ? `<span>Ingrediens</span><span><select id="rBatchI" style="width:100%;max-width:190px;min-height:30px;padding:3px 6px">${(R.cur.lines || []).filter(l => +l.weight > 0).map(l => `<option value="${l.ingredient_id}" ${l.ingredient_id === R.batch.ingId ? "selected" : ""}>${esc((R.ing.get(l.ingredient_id) || {}).name || "?")}</option>`).join("")}</select></span>
          <span>Mängd</span><span><input type="text" inputmode="decimal" id="rBatchK" value="${numStr(R.batch.ingKg)}" placeholder="kg" style="width:96px"> kg</span>`
          : `<span>Satsvikt</span><span><input type="text" inputmode="decimal" id="rBatchW" value="${numStr(R.batch.weight)}" style="width:96px"> kg</span>`}
          <span>Väg upp råvaror</span><span class="num">${n2.format(c.batch.raw)} kg</span>
          <span>Ger färdig vara</span><span class="num">${n2.format(c.batch.finished)} kg</span>
          ${cost ? `<span>Råvarukostnad för satsen</span><span class="num">${kr.format(c.cost.batch_raw_cost)}</span>` : ""}
        </div>
        ${ed ? `<div class="sp">Receptets standardsatsvikt: ${inp("batch_weight", r.batch_weight, 80)} kg råvaror (före tillverkningslättnad)</div>` : ""}
      </div>
      <div class="recpanel"><h3>Receptdata</h3>
        <div class="kv">
          <span>Summa råvaror</span><span class="num">${n2.format(c.total)} kg</span>
          <span>Tillverkningslättnad</span><span>${inp("reduction", r.reduction, 70)} %${!ed && canEdit() && r.id && r.active !== false && !R.viewingOriginal ? ` <button type="button" class="linkbtn" id="rRedEdit" style="padding:0 0 0 6px;font-size:13px">Ändra</button>` : ""}</span>
          <span>Tillverkningslättnad</span><span class="num">${n2.format(c.reduction_kg)} kg</span>
          <span class="sum">Färdig vara</span><span class="num sum">${n2.format(c.final)} kg</span>
        </div>
      </div>
      <div class="recpanel"><h3>Näringsvärde per 100 g</h3>
        <div class="kv">
          <span>Energi</span><span class="num">${Math.round(N.kj)} kJ / ${Math.round(N.kcal)} kcal</span>
          <span>Fett</span><span class="num">${n1.format(N.fat)} g</span>
          <span>– varav mättat fett</span><span class="num">${n1.format(N.fat_sat)} g</span>
          <span>Kolhydrat</span><span class="num">${n1.format(N.carbs)} g</span>
          <span>– varav sockerarter</span><span class="num">${n1.format(N.sugar)} g</span>
          <span>Protein</span><span class="num">${n1.format(N.protein)} g</span>
          <span>– varav kollagen</span><span class="num">${n1.format(N.collagen)} g</span>
          <span>Salt</span><span class="num">${n2.format(N.salt)} g</span>
          <span>Vatten</span><span class="num">${n1.format(N.water)} g</span>
          <span>Natrium</span><span class="num">${n2.format(N.sodium)} g</span>
          <span>Övrigt</span><span class="num">${n1.format(N.other)} g</span>
        </div>
      </div>
      <div class="recpanel"><h3>Kött- och salthalt</h3>
        <div class="kv">
          <span>Köttråvaror (av färdig vara)</span><span class="num">${n1.format(c.meat.raw_pct)} %</span>
          <span><b style="color:var(--ink)">Kötthalt enligt EU</b></span><span class="num">${n1.format(c.meat.meat_pct)} %</span>
          <span>Teknologisk salthalt</span><span class="num">${n2.format(c.tech_salt)} %</span>
        </div>
        ${c.meat.species.length ? `<details class="sp"><summary>Så räknas kötthalten</summary>
          Kött får bara innehålla en viss andel fett och bindväv (EU 1169/2011 bilaga VII del B). Det som överstiger gränsen räknas inte som kött.
          <table><tr><th>Djurslag</th><th class="num">kg</th><th class="num">Fett</th><th class="num">Bindv.</th><th class="num">Kött</th></tr>
          ${c.meat.species.map(s => `<tr><td>${esc(s.label)}<br><span class="muted">gräns ${s.fat_limit} % fett, ${s.cp_limit} % kollagen/protein</span></td><td class="num">${n1.format(s.kg)}</td>
            <td class="num">${n1.format(s.fat_pct)} %${s.excess_fat ? `<br>−${n1.format(s.excess_fat)} kg` : ""}</td><td class="num">${n1.format(s.cp_pct)} %${s.excess_ct ? `<br>−${n1.format(s.excess_ct)} kg` : ""}</td><td class="num">${n1.format(s.meat_pct)} %</td></tr>`).join("")}
          </table>Kontrollera alltid mot gällande regler innan märkning.</details>` : ""}
      </div>`;
    if (cost) {
      const C = c.cost, canC = !ed && canEdit() && r.id && r.active !== false && !R.viewingOriginal && !R.viewingVersion;
      const matEd = canEdit() && r.id && r.active !== false && !R.viewingOriginal && !R.viewingVersion;
      // kostnaderna kan ändras direkt (utan att låsa upp receptet) – de räknas inte som ändring av receptet
      const cin = (key, val) => ed ? inp(key, val, 80) : R.costEdit ? `<input type="text" inputmode="decimal" data-c="${key}" value="${numStr(val)}" style="width:80px">` : `<b>${n2.format(+val || 0)}</b>`;
      h += `<div class="recpanel"><h3>Kostnadskalkyl per kg färdig vara${canC && !R.costEdit ? ` <button type="button" class="linkbtn" id="rCostEdit" style="padding:0 0 0 6px;font-size:13px;font-family:inherit">Ändra</button>` : ""}</h3>
        <div class="kv">
          <span>Råvaror</span><span class="num">${n2.format(C.raw_per_kg)} kr</span>
          <span>Tarm${(ed || R.costEdit || canC) ? ` <button type="button" class="linkbtn" id="rCasingCalc" title="Räkna ut tarmkostnad per kg från pris och diameter" style="padding:0 0 0 4px;font-size:12px">räkna ut</button>` : ""}</span><span>${cin("casing_cost", r.casing_cost)} kr</span>
          ${r.casing_calc && r.casing_calc.item_id ? `<span class="sub" style="grid-column:1/-1;margin-top:-4px">Tarm: ${esc(r.casing_calc.item_name || "lagerartikel")}, ${esc(r.casing_calc.diam || "")} mm – följer lagrets pris</span>` : ""}
          <span>Arbete</span><span>${cin("work_cost", r.work_cost)} kr</span>
          <span>Förpackning</span><span>${cin("pack_cost", r.pack_cost)} kr</span>
          <span>Övrigt material</span><span class="num">${n2.format(C.other)} kr</span>
          ${(r.materials || []).length || matEd ? `<div class="fxmat" data-mt="kg" style="grid-column:1/-1;margin:-2px 0 4px">${matRows(r.materials || [], "r", "kg", matEd)}</div>` : ""}
          <span class="sum">Självkostnad</span><span class="num sum">${n2.format(C.cost_per_kg)} kr</span>
          <span>Marginal</span><span>${cin("margin", r.margin)} kr</span>
          <span class="sum">Pris</span><span class="num sum">${n2.format(C.price_per_kg)} kr/kg</span>
          <span>Påläggsprocent</span><span class="num">${n1.format(C.markup_pct)} %</span>
          <span>Marginal av pris</span><span class="num">${n1.format(C.margin_pct)} %</span>
        </div>
        ${R.costEdit ? `<div class="rmact"><button type="button" class="btn sm primary" id="rCostSave">Spara kostnader</button><button type="button" class="btn sm" id="rCostCancel">Avbryt</button></div>` : ""}
        ${(r.fx || []).length && (r.fx.some(x => (x.materials || []).length) || matEd) ? `<div class="pkmat"><div class="pkh">Övrigt material per förpackning <span class="muted">(läggs på självkostnaden per såld enhet under Produkter i Fortnox)</span></div>
          ${r.fx.map((x, k) => (x.materials || []).length || matEd ? `<div class="pkp"><b>${esc(x.article_number)}</b> ${esc(x.description || "")}<div class="fxmat" data-mt="pk">${matRows(x.materials || [], "p" + k, x.unit || "st", matEd)}</div></div>` : "").join("")}</div>` : ""}
        ${matEd ? `<datalist id="rMatList">${stockItems.map(i => `<option value="${esc(itemPickLabel(i))}">`).join("")}</datalist>
          <div class="small muted" style="margin-top:6px">Material per kg följer vikten (t.ex. nät, clips). Material per förpackning gäller en Fortnox-artikel (film, etikett, tråg). Priset är receptpris, annars lagerpris. Med "dra från lager" dras materialet av när ordern är klar.</div>` : ""}
        ${C.missing.length ? `<div class="warnbox">⚠ Pris saknas för ${C.missing.length} ingrediens${C.missing.length > 1 ? "er" : ""}: ${C.missing.map(esc).join(", ")}. Kalkylen räknar dem som 0 kr.</div>` : ""}
      </div>`;
    }
    // produkter i Fortnox som tillverkas av receptet
    const fx = r.fx || [], fxEd = canEdit() && r.id && r.active !== false && !R.viewingOriginal && !R.viewingVersion;
    if (r.id && (fx.length || fxEd)) {
      const cpk = cost ? c.cost.cost_per_kg : null;
      h += `<div class="recpanel"><h3>Produkter i Fortnox</h3>
        ${fx.length ? `<table class="fxp"><thead><tr><th>Artikel</th><th class="num">kg/enh.</th>${cost ? `<th class="num">Pris</th><th class="num">Marginal</th>` : ""}</tr></thead><tbody>
          ${fx.map((x, k) => { const kgU = x.kg_eff, ms = x.materials || [], mc = ms.reduce((a, m) => a + (m.cost || 0), 0);
            const sc = cpk != null && kgU ? cpk * kgU + mc : null, sp = x.sales_price, mg = sc != null && sp ? sp - sc : null;
            const src = { kg: "säljs per kg", manuell: "inskriven vikt", fortnox: "vikt från Fortnox", namn: "vikt från benämningen" }[x.kg_src] || "";
            return `<tr><td><b>${esc(x.article_number)}</b> ${esc(x.description || "")}${fxEd ? ` <button type="button" class="rm" data-fxrm="${k}" title="Ta bort kopplingen">✕</button>` : ""}
                <span class="sub">per ${esc(x.unit || "st")}${kgU ? ` · ${esc(src)}` : ""}${cost && sc != null ? ` · självkostnad ${n2.format(sc)} kr${mc ? ` (varav material ${n2.format(mc)} kr)` : ""}` : ""}${x.active === 0 ? " · inaktiv" : ""}</span>
                ${!kgU ? `<span class="sub" style="color:var(--out)">Ange vikten per ${esc(x.unit || "st")} för att räkna marginalen</span>` : ""}
                ${(x.stock || []).map(st => `<span class="sub">Lager: ${esc(st.name)} – lagerpris <b>${n2.format(st.price || 0)} kr</b>${st.price_auto && st.price_recipe_id === r.id ? " (räknas härifrån med lagerpriser)" : st.price_auto && st.price_recipe_id ? " (räknas från ett annat recept)" : " (sätts för hand)"}</span>`).join("")}
</td>
              <td class="num">${x.kg_src === "kg" ? "1" : fxEd ? `<input type="text" inputmode="decimal" data-fxkg="${k}" value="${kgU ? numStr(kgU) : ""}" placeholder="kg" style="width:54px" title="Vikt i kg per såld enhet, t.ex. 0,4 för 400 g">` : kgU ? n3.format(kgU) : "–"}</td>
              ${cost ? `<td class="num">${sp ? n2.format(sp) : "–"}</td><td class="num ${mg < 0 ? "neg" : ""}">${mg != null ? `${n2.format(mg)}<span class="sub">${n1.format(mg / sp * 100)} %</span>` : "–"}</td>` : ""}</tr>`; }).join("")}
        </tbody></table>` : `<div class="small muted">Inga produkter kopplade.</div>`}
        ${fxEd ? `<div class="addrow" style="margin-top:8px"><input type="text" id="rFxAdd" list="fxArtList" placeholder="+ Koppla Fortnox-artikel (sök nr eller namn)…" autocomplete="off"></div>` : ""}
        ${cost && fx.length ? `<div class="small muted" style="margin-top:6px">Självkostnad per såld enhet = självkostnad per kg × vikt per enhet + övrigt material per förpackning (se Kostnadskalkyl). Vikten hämtas från Fortnox eller benämningen (t.ex. 400 g) om du inte skriver in den. Töm fältet för att hämta den igen. Pris = försäljningspris i Fortnox (standardprislistan).</div>` : ""}
      </div>`;
    }
    $("#rPanels").innerHTML = h;
    // kostnader: snabbredigering
    if ($("#rCostEdit")) $("#rCostEdit").onclick = () => { R.costEdit = true; recalc(); const el = $("#rPanels [data-c]"); if (el) { el.focus(); el.select(); } };
    $$("#rPanels [data-c]").forEach(i => i.oninput = () => { const v = parseNum(i.value); R.cur[i.dataset.c] = isNaN(v) ? 0 : v; recalcKeep(null, null, i.dataset.c); });
    if ($("#rCostCancel")) $("#rCostCancel").onclick = () => { const o = JSON.parse(R.orig); ["casing_cost", "work_cost", "pack_cost", "margin"].forEach(k => R.cur[k] = o[k]); R.costEdit = false; recalc(); };
    if ($("#rCostSave")) $("#rCostSave").onclick = async () => {
      const body = {}; ["casing_cost", "work_cost", "pack_cost", "margin"].forEach(k => body[k] = R.cur[k]);
      try { const r2 = await api(`/api/rec/recipes/${R.cur.id}/info`, { method: "PUT", body }); const keep = R.batch; setRecipe(r2); R.batch = keep; R.costEdit = false; toast("Kostnaderna sparades"); renderEditor(); }
      catch (err) { toast(err.message, true); }
    };
    if ($("#rCasingCalc")) $("#rCasingCalc").onclick = openCasing;
    // Fortnox-produkter
    const saveFx = async list => {
      try { const r2 = await api(`/api/rec/recipes/${R.cur.id}/fx`, { method: "PUT", body: { links: list.map(x => ({ article: x.article_number, kg: x.kg_set ? x.kg : null })) } });
        R.cur.fx = r2.fx; const o = JSON.parse(R.orig); o.fx = r2.fx; R.orig = JSON.stringify(o); recalc(); toast("Kopplingen sparades"); }
      catch (err) { toast(err.message, true); }
    };
    if ($("#rFxAdd")) {
      if (window.fxArticlesForPicker && !R.fxArts) window.fxArticlesForPicker().then(a => { R.fxArts = a || []; });
      $("#rFxAdd").onchange = e => {
        const nr = e.target.value.split(" – ")[0].trim(), a = (R.fxArts || []).find(x => x.article_number === nr);
        if (!a) { toast("Välj en artikel i listan", true); return; }
        if ((R.cur.fx || []).some(x => x.article_number === nr)) { toast("Artikeln är redan kopplad", true); return; }
        saveFx([...(R.cur.fx || []), { article_number: nr, kg: null, kg_set: 0 }]);
      };
    }
    if ($("#rPanels [data-madd]") && !stockItems.length && !R.matTried) { R.matTried = true; api("/api/items").then(a => { stockItems = a || []; if (stockItems.length) recalc(); }).catch(() => {}); }
    const matList = key => key === "r" ? (R.cur.materials || []) : (R.cur.fx[+key.slice(1)].materials || []);
    const saveMat = async (key, list) => {
      const url = key === "r" ? `/api/rec/recipes/${R.cur.id}/materials` : `/api/rec/recipes/${R.cur.id}/fx/${encodeURIComponent(R.cur.fx[+key.slice(1)].article_number)}/materials`;
      try { const r2 = await api(url, { method: "PUT", body: { materials: list.map(m => ({ item_id: m.item_id, qty: m.qty, deduct: m.deduct })) } });
        R.cur.fx = r2.fx; R.cur.materials = r2.materials; const o = JSON.parse(R.orig); o.fx = r2.fx; o.materials = r2.materials; R.orig = JSON.stringify(o); recalc(); toast("Materialet sparades"); }
      catch (err) { toast(err.message, true); recalc(); }
    };
    const kj = v => { const i = v.lastIndexOf(":"); return [v.slice(0, i), +v.slice(i + 1)]; };
    $$("#rPanels [data-madd]").forEach(i => i.onchange = () => {
      const key = i.dataset.madd, m = /#(\d+)\s*$/.exec(i.value || ""), it = m ? stockItems.find(x => x.id === +m[1]) : null;
      if (!it) { toast("Välj en lagerartikel i listan", true); return; }
      const ms = matList(key);
      if (ms.some(x => x.item_id === it.id)) { toast("Materialet är redan tillagt", true); return; }
      saveMat(key, [...ms, { item_id: it.id, qty: key === "r" ? 0.01 : 1, deduct: false }]);
    });
    $$("#rPanels [data-mq]").forEach(i => i.onchange = () => {
      const [key, j] = kj(i.dataset.mq), v = parseNum(i.value);
      if (!(v > 0)) { toast("Skriv mängden, t.ex. 0,35", true); return; }
      saveMat(key, matList(key).map((m, x) => x === j ? { ...m, qty: v } : m));
    });
    $$("#rPanels [data-md]").forEach(i => i.onchange = () => { const [key, j] = kj(i.dataset.md); saveMat(key, matList(key).map((m, x) => x === j ? { ...m, deduct: i.checked } : m)); });
    $$("#rPanels [data-mrm]").forEach(b => b.onclick = () => { const [key, j] = kj(b.dataset.mrm); saveMat(key, matList(key).filter((_, x) => x !== j)); });
    $$("#rPanels [data-fxrm]").forEach(b => b.onclick = () => saveFx(R.cur.fx.filter((_, k) => k !== +b.dataset.fxrm)));
    $$("#rPanels [data-fxkg]").forEach(i => i.onchange = () => {
      if (!i.value.trim()) { saveFx(R.cur.fx.map((x, k) => k === +i.dataset.fxkg ? { ...x, kg: null, kg_set: 0 } : x)); return; }
      const v = parseNum(i.value); if (!(v > 0)) { toast("Skriv vikten i kg per enhet", true); return; }
      saveFx(R.cur.fx.map((x, k) => k === +i.dataset.fxkg ? { ...x, kg: v, kg_set: 1 } : x));
    });
    if ($("#rBatchW")) $("#rBatchW").oninput = e => { const v = parseNum(e.target.value); R.batch.weight = isNaN(v) ? 0 : v; recalcKeep("rBatchW"); };
    if ($("#rBatchK")) $("#rBatchK").oninput = e => { const v = parseNum(e.target.value); R.batch.ingKg = isNaN(v) ? 0 : v; recalcKeep("rBatchK"); };
    if ($("#rBatchI")) $("#rBatchI").onchange = e => { R.batch.ingId = +e.target.value; recalc(); };
    $("#rBatchM").onchange = e => {
      const m = e.target.value;
      if (m === "ingredient" && R.batch.mode !== "ingredient") {
        // förval: första köttråvaran (annars största ingrediensen) och dess mängd i nuvarande sats
        const cur = RecipeCalc.compute(R.cur, R.ing, R.grp, effBatch());
        const ls = cur.lines.filter(l => l.weight > 0), pick = ls.find(l => (R.ing.get(l.ingredient_id) || {}).is_meat) || ls.sort((a, b) => b.weight - a.weight)[0];
        if (pick) { R.batch.ingId = pick.ingredient_id; R.batch.ingKg = Math.round(pick.batch_kg * 1000) / 1000; }
      } else if (m !== "ingredient" && R.batch.mode === "ingredient") {
        const eb = effBatch(); R.batch.weight = Math.round((m === "raw" ? eb.weight : eb.weight * (1 - (+R.cur.reduction || 0) / 100)) * 1000) / 1000;
      }
      R.batch.mode = m; recalc();
      if (m === "ingredient" && $("#rBatchK")) { $("#rBatchK").focus(); $("#rBatchK").select(); }
    };
    $$("#rPanels [data-p]").forEach(i => i.oninput = () => {
      const v = parseNum(i.value); R.cur[i.dataset.p] = isNaN(v) ? 0 : v; markDirty();
      if (i.dataset.p === "batch_weight") { R.batch.weight = R.cur.batch_weight; R.batch.mode = "raw"; }
      recalcKeep(null, i.dataset.p);
    });
  }
  function recalcKeep(id, p, cKey) {
    const sel = () => id ? $("#" + id) : cKey ? $(`#rPanels [data-c="${cKey}"]`) : $(`#rPanels [data-p="${p}"]`);
    const el = sel(), pos = el ? el.selectionStart : null;
    recalc(true);
    const n = sel();
    if (n) { n.focus(); try { n.setSelectionRange(pos, pos); } catch {} }
  }

  // ---- byt råvara på en rad (bara admin, bara i det här receptet)
  function swapOk() { return can("manage_users") && R.cur && R.cur.active !== false && !R.viewingOriginal && !R.viewingVersion; }
  function openSwap(i) {
    const line = R.cur.lines[i], cur = R.ing.get(line.ingredient_id);
    if (!editable()) { R.editing = true; renderEditor(); }
    const words = normI(cur ? cur.name : "").split(" ").filter(w => w.length > 1);
    const score = n => { const m = normI(n); return words.filter(w => m.includes(w)).length / (words.length || 1); };
    const used = new Set(R.cur.lines.map(l => l.ingredient_id));
    $("#swTitle").textContent = `Byt ut ${cur ? cur.name : "råvaran"}`;
    $("#swSub").textContent = `Gäller bara det här receptet. Vikten ${n3.format(line.weight)} kg behålls.`;
    $("#swQ").value = "";
    const draw = () => {
      const q = normI($("#swQ").value).split(" ").filter(Boolean);
      let list = R.meta.ingredients.filter(x => x.active && x.id !== line.ingredient_id);
      list = q.length ? list.filter(x => q.every(t => normI(x.name).includes(t))).sort((a, b) => (b.used || 0) - (a.used || 0))
        : list.map(x => ({ x, s: score(x.name) })).filter(o => o.s >= .5).sort((a, b) => b.s - a.s || (b.x.used || 0) - (a.x.used || 0)).map(o => o.x);
      $("#swList").innerHTML = list.slice(0, 40).map(x => `<button type="button" class="swrow" data-sw="${x.id}" ${used.has(x.id) ? "disabled title=\"Finns redan i receptet\"" : ""}>
          <b>${esc(x.name)}</b><span class="sub">${esc((R.grp.get(x.group_id) || {}).name || "")} · i ${x.used || 0} recept${x.price ? ` · ${n2.format(x.price)} kr/kg` : ""}${used.has(x.id) ? " · finns redan i receptet" : ""}</span></button>`).join("")
        || `<div class="empty small">${q.length ? "Inga träffar" : "Inga liknande namn – sök efter råvaran"}</div>`;
    };
    $("#swQ").oninput = draw; draw();
    $("#swList").onclick = e => {
      const b = e.target.closest("[data-sw]"); if (!b || b.disabled) return;
      const nu = R.ing.get(+b.dataset.sw);
      R.cur.lines[i] = { ingredient_id: nu.id, weight: line.weight };
      $("#dlgSwap").close(); markDirty(); renderEditor();
      toast(`${cur ? cur.name : "Råvaran"} bytt mot ${nu.name} – tryck Spara`);
    };
    $("#dlgSwap").showModal(); $("#swQ").focus();
  }
  const normI = t => (t || "").toLowerCase().replace(/[^a-zåäö0-9%]+/g, " ").trim();

  // ---- tarmkalkyl: kr per kg utifrån tarmpris och fyllnadsdiameter
  function casingCalc(v, reduction) {
    const price = parseNum(v.price), diam = parseNum(v.diam), dens = parseNum(v.density) || 1.05, waste = parseNum(v.waste) || 0;
    const perM = v.unit === "hank" ? price / (parseNum(v.hank_m) || NaN) : v.unit === "st" ? price / ((parseNum(v.piece_cm) || NaN) / 100) : price;
    if (!(price >= 0) || !(diam > 0) || !(perM >= 0) || !isFinite(perM)) return null;
    const kgPerM = Math.PI * Math.pow(diam / 2000, 2) * 1000 * dens;          // liter per meter × densitet
    const rawKg = perM * (1 + waste / 100) / kgPerM;                            // kr per kg fylld (rå) korv
    const fin = v.finished !== false && reduction < 100 ? rawKg / (1 - reduction / 100) : rawKg;
    return { perM, kgPerM, mPerKg: 1 / kgPerM, rawKg, fin };
  }
  async function openCasing() {
    const f = $("#csForm"), cc = R.cur.casing_calc || {};
    if (!stockItems.length) { try { stockItems = await api("/api/items"); } catch { stockItems = []; } }
    if (!state.cats.length) { try { await loadCats(); } catch {} }
    const lbl = it => itemPickLabel(it);
    const byCat = (stockItems || []).slice().sort((a, b) => (/tarm|skinn/i.test(catName(b.category_id)) ? 1 : 0) - (/tarm|skinn/i.test(catName(a.category_id)) ? 1 : 0));
    $("#csItems").innerHTML = byCat.map(it => `<option value="${esc(lbl(it))}">`).join("");
    const linked = cc.item_id ? stockItems.find(x => x.id === +cc.item_id) : null;
    f.item.value = linked ? lbl(linked) : "";
    f.price.value = cc.price || ""; f.unit.value = cc.unit || "m"; f.hank_m.value = cc.hank_m || "91,44"; f.piece_cm.value = cc.piece_cm || "";
    f.diam.value = cc.diam || ""; f.density.value = cc.density || "1,05"; f.waste.value = cc.waste || "0"; f.finished.checked = cc.finished !== false;
    $("#csRed").textContent = `${n1.format(+R.cur.reduction || 0)} %`;
    upd(); $("#dlgCasing").showModal(); f.price.focus();
    function upd(ev) {
      // lagerartikel: priset hämtas från lagret (receptpris, annars lagerpris)
      const m = /#(\d+)\s*$/.exec(f.item.value || ""), it = m ? stockItems.find(x => x.id === +m[1]) : null;
      f.price.readOnly = !!it;
      if (it) {
        const p = it.recipe_price != null ? it.recipe_price : (it.needs_price ? null : it.price);
        f.price.value = p != null ? String(Math.round(p * 1e4) / 1e4).replace(".", ",") : "";
        if (ev && ev.target === f.item) {
          const u = (it.unit || "").toLowerCase();
          f.unit.value = /^(m|meter|metr)/.test(u) ? "m" : /(härva|harva|hank|knippe|bunt)/.test(u) ? "hank" : /^(st|styck)/.test(u) ? "st" : f.unit.value;
        }
        $("#csItemInfo").innerHTML = p != null ? `Från lagret: <b>${n2.format(p)} kr per ${esc(it.unit || "enhet")}</b> (${it.recipe_price != null ? "receptpris" : "lagerpris"}). Ändras priset i lagret följer tarmkostnaden med automatiskt.`
          : `<span style="color:var(--out)">Lagerartikeln saknar pris.</span>`;
      } else $("#csItemInfo").innerHTML = f.item.value.trim() ? `<span style="color:var(--out)">Välj en artikel i listan</span>` : "";
      $("#csHankWrap").classList.toggle("hidden", f.unit.value !== "hank"); $("#csPieceWrap").classList.toggle("hidden", f.unit.value !== "st");
      const v = { price: f.price.value, unit: f.unit.value, hank_m: f.hank_m.value, piece_cm: f.piece_cm.value, diam: f.diam.value, density: f.density.value, waste: f.waste.value, finished: f.finished.checked, item_id: it ? it.id : null, item_name: it ? it.name : null };
      const r = casingCalc(v, +R.cur.reduction || 0);
      $("#csUse").disabled = !r;
      $("#csOut").innerHTML = r ? `<div class="kv">
          <span>Pris per meter tarm</span><span>${n2.format(r.perM)} kr</span>
          <span>Korv per meter (${n1.format(parseNum(v.diam))} mm)</span><span>${n3.format(r.kgPerM)} kg</span>
          <span>Tarm per kg korv</span><span>${n2.format(r.mPerKg)} m</span>
          <span>Per kg rå (fylld) korv</span><span>${n2.format(r.rawKg)} kr</span>
          <span><b>Tarmkostnad per kg ${v.finished ? "färdig vara" : "korv"}</b></span><span class="big">${n2.format(r.fin)} kr</span></div>`
        : `<span class="muted">Fyll i tarmpris och fyllnadsdiameter.</span>`;
      f._v = v; f._r = r;
    }
    f.oninput = upd; f.onchange = upd;
    f.onsubmit = async e => {
      e.preventDefault(); if (!f._r) return;
      const val = Math.round(f._r.fin * 100) / 100;
      if (editable()) { R.cur.casing_cost = val; R.cur.casing_calc = f._v; $("#dlgCasing").close(); markDirty(); recalc(); toast("Tarmkostnaden är ifylld – tryck Spara"); return; }
      try {
        const r2 = await api(`/api/rec/recipes/${R.cur.id}/info`, { method: "PUT", body: { casing_cost: val, casing_calc: f._v } });
        const keep = R.batch; setRecipe(r2); R.batch = keep; $("#dlgCasing").close(); toast(`Tarmkostnaden är ${n2.format(val)} kr/kg`); renderEditor();
      } catch (err) { toast(err.message, true); }
    };
  }

  // ---- spara / kopiera / ta bort / historik
  async function save() {
    const r = R.cur;
    if (!r.name.trim()) { toast("Receptet måste ha ett namn", true); $("#rName").focus(); return; }
    const body = { ...r, base_updated_at: r.id ? JSON.parse(R.orig).updated_at : undefined };
    $("#rSave").disabled = true;
    try {
      const saved = r.id ? await api("/api/rec/recipes/" + r.id, { method: "PUT", body }) : await api("/api/rec/recipes", { method: "POST", body });
      const keepBatch = R.batch;
      setRecipe(saved); R.batch = keepBatch;
      toast("Receptet sparades"); await refreshMetaAndList(); renderEditor();
    } catch (err) { toast(err.message, true); $("#rSave").disabled = false; }
  }
  async function refreshMetaAndList() { await loadMeta(); await loadList(); }
  // ändra uppgifter / kopiera till nytt recept
  let riMode = "edit", riGroups = [];
  function openInfo(mode) {
    riMode = mode; const r = R.cur, f = $("#riForm"), today = new Date().toISOString().slice(0, 10);
    $("#riErr").textContent = "";
    $("#riTitle").textContent = mode === "copy" ? "Kopiera till nytt recept" : "Ändra receptuppgifter";
    $("#riSub").textContent = mode === "copy" ? `Allt innehåll i ${r.name} kopieras. Ange uppgifter för det nya receptet.` : "Innehållet i receptet ändras inte.";
    f.name.value = mode === "copy" ? r.name.replace(/\s+\d{4}-\d{2}-\d{2}$/, "") + " (kopia)" : r.name;
    f.customer.value = r.customer || ""; f.date.value = mode === "copy" ? today : (r.date || "");
    f.signature.value = mode === "copy" ? (state.me.display_name || state.me.username).split(" ").map(w => w[0]).join("").toUpperCase().slice(0, 3) : (r.signature || "");
    riGroups = [...(r.groups || [])];
    $("#riGroupsWrap").classList.toggle("hidden", mode !== "copy");
    $("#riGroups").innerHTML = R.meta.groups.map(g => `<button type="button" class="gchip ${riGroups.includes(g.id) ? "on" : ""}" data-g="${g.id}">${esc(g.name)}</button>`).join("");
    $("#riSave").textContent = mode === "copy" ? "Skapa kopia" : "Spara";
    $("#dlgRInfo").showModal(); f.name.focus(); f.name.select();
  }
  $("#riGroups").onclick = e => { const b = e.target.closest("[data-g]"); if (!b) return; const id = +b.dataset.g, i = riGroups.indexOf(id); i >= 0 ? riGroups.splice(i, 1) : riGroups.push(id); b.classList.toggle("on", i < 0); };
  $("#riForm").addEventListener("submit", async e => {
    e.preventDefault(); const f = e.target;
    const body = { name: f.name.value.trim(), customer: f.customer.value.trim(), date: f.date.value, signature: f.signature.value.trim() };
    if (!body.name) { $("#riErr").textContent = "Receptet måste ha ett namn"; return; }
    try {
      if (riMode === "copy") {
        body.groups = riGroups;
        const r = await api(`/api/rec/recipes/${R.cur.id}/copy`, { method: "POST", body });
        $("#dlgRInfo").close(); toast(`Kopian "${r.name}" är skapad`);
        const keep = R.batch; setRecipe(r); R.batch = keep; await refreshMetaAndList(); renderEditor();
      } else {
        const r = await api(`/api/rec/recipes/${R.cur.id}/info`, { method: "PUT", body });
        $("#dlgRInfo").close(); toast("Uppgifterna sparades");
        const keep = R.batch; setRecipe(r); R.batch = keep; await refreshMetaAndList(); renderEditor();
      }
    } catch (err) { $("#riErr").textContent = err.message; }
  });
  function copyRecipe() {
    if (R.dirty && !confirm("Kopian görs av det du ser nu, inklusive osparade ändringar. Fortsätta?")) return;
    const c = JSON.parse(JSON.stringify(R.cur));
    c.id = null; c.name = c.name.replace(/\s+\d{4}-\d{2}-\d{2}$/, "") + " " + new Date().toISOString().slice(0, 10);
    c.date = new Date().toISOString().slice(0, 10); c.updated_by = null; c.versions = 0;
    R.cur = c; R.orig = "{}"; R.dirty = true; R.viewingVersion = null; renderList(); renderEditor();
    toast("Kopia skapad – ändra namnet och tryck Spara"); $("#rName").select();
  }
  async function delRecipe() {
    if (!confirm(`Ta bort "${R.cur.name}"?\n\nReceptet flyttas till "Borttagna" och kan återställas.`)) return;
    try { await api("/api/rec/recipes/" + R.cur.id, { method: "DELETE" }); toast("Receptet togs bort"); R.cur = null; R.dirty = false; $("#rEd").innerHTML = `<div class="recempty">Välj ett recept i listan</div>`; $("#recWrap").classList.remove("editing"); await refreshMetaAndList(); }
    catch (err) { toast(err.message, true); }
  }
  async function showVersions() {
    const box = $("#verList"); box.innerHTML = "Laddar…"; $("#dlgVer").showModal();
    const vs = await api(`/api/rec/recipes/${R.cur.id}/versions`);
    box.innerHTML = vs.length ? vs.map((v, k) => {
      const d = v.data, tot = d.lines.reduce((a, l) => a + l.weight, 0);
      return `<div class="req" style="border-color:var(--line2)"><div class="grow"><b>${esc(v.ts.slice(0, 16))}</b> <span class="muted small">sparad av ${esc(v.who)}</span>
        <div class="small muted">Versionen innan: ${d.lines.length} ingredienser, ${n2.format(tot)} kg, lättnad ${n1.format(d.reduction)} %</div></div>
        <button type="button" class="btn sm" data-v="${k}">Visa</button></div>`;
    }).join("") : `<div class="muted">Inga tidigare versioner ännu.</div>`;
    box.onclick = e => {
      const b = e.target.closest("[data-v]"); if (!b) return;
      const v = vs[+b.dataset.v], d = JSON.parse(JSON.stringify(v.data));
      d.id = R.cur.id; d.updated_at = R.cur.updated_at; d.updated_by = R.cur.updated_by; d.versions = R.cur.versions; d.active = R.cur.active;
      d.lines = d.lines.filter(l => R.ing.has(l.ingredient_id)).map(l => ({ ingredient_id: l.ingredient_id, weight: l.weight }));
      R.cur = d; R.viewingVersion = v; markDirty(); $("#dlgVer").close(); renderEditor();
    };
  }

  // ---- utskrift
  function printRecipe(type) {
    if (!R.cur.id || R.dirty) { if (!confirm("Utskriften visar det senast sparade receptet. Fortsätta?")) return; }
    if (!R.cur.id) return;
    const eb = effBatch(), p = new URLSearchParams({ id: R.cur.id, type, batch: eb.weight || 0, mode: eb.mode });
    if (R.batch.mode === "ingredient") { p.set("ing", R.batch.ingId); p.set("ingkg", R.batch.ingKg || 0); }
    window.open("/recipe-print.html?" + p, "_blank");
  }

  // ---- receptgrupper
  $("#rGroupsBtn").onclick = () => { renderRG(); $("#rgErr").textContent = ""; $("#dlgRGroups").showModal(); };
  function renderRG() {
    $("#rgList").innerHTML = R.meta.groups.map(g => `<div class="permrow" data-gid="${g.id}"><input type="text" value="${esc(g.name)}" style="flex:1"><span class="small muted" style="min-width:70px;text-align:right">${g.count} recept</span>
      <button type="button" class="btn sm" data-save>Spara</button><button type="button" class="btn sm danger" data-del ${g.count ? "disabled title='Gruppen innehåller recept'" : ""}>Ta bort</button></div>`).join("");
  }
  $("#rgList").onclick = async e => {
    const row = e.target.closest("[data-gid]"); if (!row) return; const id = row.dataset.gid;
    try {
      if (e.target.closest("[data-save]")) { await api("/api/rec/groups/" + id, { method: "PUT", body: { name: row.querySelector("input").value } }); toast("Gruppen sparades"); }
      else if (e.target.closest("[data-del]")) { await api("/api/rec/groups/" + id, { method: "DELETE" }); toast("Gruppen togs bort"); }
      else return;
      await window.openRecipes(); renderRG();
    } catch (err) { $("#rgErr").textContent = err.message; }
  };
  $("#rgAdd").onclick = async () => {
    try { await api("/api/rec/groups", { method: "POST", body: { name: $("#rgNew").value } }); $("#rgNew").value = ""; await window.openRecipes(); renderRG(); }
    catch (err) { $("#rgErr").textContent = err.message; }
  };

  // ======================================================================= ingredienser
  let stockItems = [];
  // ======================================================================= rökprogram
  function smokeLabel(p) { return (p.number ? p.number + " – " : "") + p.name; }
  function smokeTable(p) {
    const st = p.steps || [];
    return `<div class="small" style="margin-bottom:6px"><b>${esc(smokeLabel(p))}</b></div>
      ${st.length ? `<table class="smk"><thead><tr><th>Steg</th><th>Typ</th><th class="num">Temp</th><th class="num">Kärntemp</th><th class="num">LFH %</th><th>Till</th><th>Tid</th></tr></thead><tbody>
        ${st.map((x, i) => `<tr><td>${i + 1}</td><td>${esc(x.type)}</td><td class="num">${esc(x.temp)}</td><td class="num">${esc(x.core)}</td><td class="num">${esc(x.rh)}</td><td>${esc(x.until)}</td><td>${esc(x.time)}</td></tr>`).join("")}</tbody></table>`
        : `<div class="small muted">Inga steg inlagda.</div>`}
      ${p.note ? `<div class="small" style="margin-top:6px;color:var(--muted)">${esc(p.note)}</div>` : ""}`;
  }
  let smCur = null, smSteps = [];
  async function openSmoke(id, isNew) {
    try { R.smoke = await api("/api/rec/smoke"); } catch { }
    $("#smErr").textContent = "";
    const sel = $("#smPick");
    sel.innerHTML = `<option value="">+ Nytt rökprogram</option>` + R.smoke.map(p => `<option value="${p.id}">${esc(smokeLabel(p))}${p.used ? ` (${p.used} recept)` : ""}</option>`).join("");
    loadSmoke(isNew ? null : (id || (R.smoke[0] && R.smoke[0].id) || null));
    $("#dlgSmoke").showModal();
  }
  function loadSmoke(id) {
    const p = id ? R.smoke.find(x => x.id === id) : null, f = $("#smForm");
    smCur = p; $("#smPick").value = p ? p.id : "";
    f.number.value = p ? p.number : ""; f.name.value = p ? p.name : ""; f.note.value = p ? p.note : "";
    smSteps = p ? JSON.parse(JSON.stringify(p.steps)) : [{ temp: "", core: "0", rh: "", type: "", until: "Tid", time: "" }];
    $("#smDel").classList.toggle("hidden", !p);
    $("#smUsed").textContent = p ? (p.used ? `Används i ${p.used} recept.` : "Används inte i något recept.") : "";
    renderSteps();
  }
  function renderSteps() {
    $("#smSteps").innerHTML = smSteps.map((x, i) => `<tr data-i="${i}"><td class="small muted">${i + 1}</td>
      <td><input type="text" data-k="type" value="${esc(x.type)}" list="smTypes" placeholder="Typ"></td>
      <td><input type="text" data-k="temp" value="${esc(x.temp)}" inputmode="decimal"></td>
      <td><input type="text" data-k="core" value="${esc(x.core)}" inputmode="decimal"></td>
      <td><input type="text" data-k="rh" value="${esc(x.rh)}" inputmode="decimal"></td>
      <td><select data-k="until"><option ${x.until !== "Kärna" ? "selected" : ""}>Tid</option><option ${x.until === "Kärna" ? "selected" : ""}>Kärna</option></select></td>
      <td><input type="text" data-k="time" value="${esc(x.time)}" placeholder="t.ex. 1.30 tim"></td>
      <td class="nowrap"><button type="button" class="rm" data-up ${i ? "" : "disabled"} title="Flytta upp">↑</button><button type="button" class="rm" data-rm title="Ta bort steget">✕</button></td></tr>`).join("");
  }
  $("#smSteps").addEventListener("input", e => { const tr = e.target.closest("tr"), k = e.target.dataset.k; if (tr && k) smSteps[+tr.dataset.i][k] = e.target.value; });
  $("#smSteps").addEventListener("change", e => { const tr = e.target.closest("tr"), k = e.target.dataset.k; if (tr && k) smSteps[+tr.dataset.i][k] = e.target.value; });
  $("#smSteps").addEventListener("click", e => {
    const tr = e.target.closest("tr"); if (!tr) return; const i = +tr.dataset.i;
    if (e.target.closest("[data-rm]")) { smSteps.splice(i, 1); renderSteps(); }
    if (e.target.closest("[data-up]") && i) { [smSteps[i - 1], smSteps[i]] = [smSteps[i], smSteps[i - 1]]; renderSteps(); }
  });
  $("#smAddStep").onclick = () => { smSteps.push({ temp: "", core: "0", rh: "", type: "", until: "Tid", time: "" }); renderSteps(); const r = $("#smSteps tr:last-child input"); if (r) r.focus(); };
  $("#smPick").onchange = e => loadSmoke(e.target.value ? +e.target.value : null);
  $("#smForm").addEventListener("submit", async e => {
    e.preventDefault(); const f = e.target;
    const body = { number: f.number.value.trim(), name: f.name.value.trim(), note: f.note.value.trim(), steps: smSteps };
    if (!body.name) { $("#smErr").textContent = "Ge programmet ett namn"; return; }
    try {
      const p = await api(smCur ? `/api/rec/smoke/${smCur.id}` : "/api/rec/smoke", { method: smCur ? "PUT" : "POST", body });
      R.smoke = await api("/api/rec/smoke");
      toast(smCur ? "Rökprogrammet sparades" : "Rökprogrammet lades till");
      const link = !smCur && R.cur && R.cur.id && !R.cur.smoke_id && !R.dirty && confirm(`Koppla "${smokeLabel(p)}" till ${R.cur.name}?`);
      $("#dlgSmoke").close();
      if (link) { const r2 = await api(`/api/rec/recipes/${R.cur.id}/info`, { method: "PUT", body: { smoke_id: p.id } }); const keep = R.batch; setRecipe(r2); R.batch = keep; }
      else if (R.cur && R.cur.id && !R.dirty) { const r2 = await api(`/api/rec/recipes/${R.cur.id}`); const keep = R.batch; setRecipe(r2); R.batch = keep; }
      if (R.cur) renderEditor();
    } catch (err) { $("#smErr").textContent = err.message; }
  });
  $("#smDel").onclick = async () => {
    if (!smCur || !confirm(`Ta bort rökprogrammet "${smokeLabel(smCur)}"?${smCur.used ? ` Det kopplas bort från ${smCur.used} recept.` : ""}`)) return;
    try { await api(`/api/rec/smoke/${smCur.id}`, { method: "DELETE" }); toast("Rökprogrammet togs bort"); R.smoke = await api("/api/rec/smoke");
      $("#dlgSmoke").close(); if (R.cur && R.cur.id && !R.dirty) { const r2 = await api(`/api/rec/recipes/${R.cur.id}`); const keep = R.batch; setRecipe(r2); R.batch = keep; renderEditor(); } }
    catch (err) { $("#smErr").textContent = err.message; }
  };

  window.openIngredients = async function () {
    await loadMeta();
    if (!$("#iLinkView").classList.contains("hidden")) closeLinkList();
    const gs = $("#iGroup"), cur = gs.value;
    gs.innerHTML = `<option value="">Alla grupper</option>` + R.meta.ingredient_groups.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join("");
    gs.value = cur;
    renderIngredients();
    try { stockItems = await api("/api/items"); } catch { stockItems = []; }
  };
  function renderIngredients() {
    const q = $("#iQ").value.trim().toLowerCase().split(/\s+/).filter(Boolean), g = $("#iGroup").value, f = $("#iFilter").value;
    const rows = R.meta.ingredients.filter(i => (f === "inactive" ? !i.active : i.active || f === "")
      && (!g || i.group_id === +g) && q.every(t => i.name.toLowerCase().includes(t))
      && (f !== "used" || i.used) && (f !== "noprice" || (i.used && i.price_missing))
      && (f !== "linked" || i.item_id) && (f !== "fx" || i.fx_article) && (f !== "unlinked" || (i.used && !i.item_id && !i.fx_article)));
    $("#iTable tbody").innerHTML = rows.length ? rows.map(i => `<tr data-ing="${i.id}" class="${i.active ? "" : "off"}">
      <td class="c-main"><b>${esc(i.name)}</b>${i.is_meat ? `<span class="pill ok">kött</span>` : ""}${i.used && i.price_missing ? `<span class="pill bad">Pris saknas</span>` : ""}${noNutr(i) ? `<span class="pill nutr">Näringsvärde saknas</span>` : ""}${RecipeCalc.allergensOf(i).length ? `<span class="algpill">⚠ ${esc(RecipeCalc.allergensOf(i).map(k => RecipeCalc.ALLERGEN_NAME[k]).join(", "))}</span>` : ""}<span class="sub">${esc((R.grp.get(i.group_id) || {}).name || "")}${i.item_id ? ` · kopplad till ${esc(i.item_name)}` : i.fx_article ? ` · Fortnox ${esc(i.fx_article)} ${esc(i.fx_description || "")}` : ""}</span></td>
      <td class="hide-m small">${esc((R.grp.get(i.group_id) || {}).name || "")}</td>
      <td class="num hide-m">${n1.format(i.protein)}</td><td class="num hide-m">${n1.format(i.fat)}</td><td class="num hide-m">${n1.format(i.carbs)}</td><td class="num hide-m">${n2.format(i.salt)}</td>
      <td class="num m-right">${i.price ? n2.format(i.price) : "–"}${i.price_source === "lager" ? `<span class="src">lager</span>` : i.price_source === "fortnox" ? `<span class="src" style="background:#e4ebf4;color:var(--info)">fortnox</span>` : ""}</td>
      <td class="num hide-m">${i.used || ""}</td></tr>`).join("") : `<tr><td colspan="8" class="empty">Inga ingredienser</td></tr>`;
  }
  let iqT; $("#iQ").addEventListener("input", () => { clearTimeout(iqT); iqT = setTimeout(renderIngredients, 120); });
  $("#iGroup").addEventListener("change", renderIngredients);
  $("#iFilter").addEventListener("change", renderIngredients);
  $("#iTable tbody").addEventListener("click", e => { const tr = e.target.closest("[data-ing]"); if (tr) openIng(R.ing.get(+tr.dataset.ing)); });
  $("#iNew").onclick = () => openIng(null);

  // ---- koppla ingredienser mot lagret (lista)
  const normN = t => (t || "").toLowerCase().replace(/[^a-zåäö0-9]+/g, " ").replace(/\b(kg|st|g|gr|påse|säck|krt|kart|ca)\b/g, " ").replace(/\s+/g, " ").trim();
  const itLabel = it => itemPickLabel(it);
  const itOf = v => { const m = /#(\d+)\s*$/.exec(v || ""); return m ? stockItems.find(i => i.id === +m[1]) : null; };
  function suggest(ing) {
    const n = normN(ing.name), words = n.split(" ").filter(w => w.length > 2);
    if (!words.length) return [];
    return stockItems.map(it => {
      const m = normN(it.name);
      if (m === n) return { it, score: 2 };
      const hit = words.filter(w => m.includes(w)).length / words.length;
      const back = m.split(" ").filter(w => w.length > 2), hb = back.length ? back.filter(w => n.includes(w)).length / back.length : 0;
      return { it, score: hit * .7 + hb * .3 + (m.startsWith(words[0]) ? .15 : 0) };
    }).filter(x => x.score >= .55).sort((a, b) => b.score - a.score).slice(0, 3);
  }
  const sureOf = ing => { const s = suggest(ing); return s.length && s[0].score >= 2 && !(s[1] && s[1].score >= 2) ? s[0].it : null; };
  const kgUnit = it => /^(kg|kilo)$/i.test((it && it.unit) || "");
  const recPrice = (it, fac) => { const p = it.recipe_price != null ? it.recipe_price : it.price; return p ? p / (fac || 1) : null; };
  function ilRows() {
    const f = $("#ilF").value, g = $("#ilG").value, q = $("#ilQ").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return R.meta.ingredients.filter(i => i.active && (f === "all" || (f === "linked" ? i.item_id : i.used)) && (f !== "unlinked" || (!i.item_id && !i.fx_article))
      && (f !== "sure" || (!i.item_id && sureOf(i))) && (!g || i.group_id === +g) && q.every(t => i.name.toLowerCase().includes(t)))
      .sort((a, b) => (b.used || 0) - (a.used || 0) || a.name.localeCompare(b.name, "sv"));
  }
  const IL = { edits: {} };
  const pn = v => parseFloat(String(v).replace(/\s/g, "").replace(",", "."));
  const curP = i => i.price || 0;
  const canStockPrice = () => can("manage_stock");
  function ilChanges() {
    return Object.entries(IL.edits).map(([id, raw]) => ({ i: R.ing.get(+id), v: pn(raw) }))
      .filter(x => x.i && !isNaN(x.v) && x.v >= 0 && Math.abs(x.v - curP(x.i)) > 1e-6 && (!x.i.item_id || canStockPrice()));
  }
  function ilSummary() {
    const ch = ilChanges(), bad = Object.values(IL.edits).filter(r => r !== "" && !(pn(r) >= 0)).length;
    $("#ilSave").classList.toggle("hidden", !ch.length && !bad);
    $("#ilSaveTxt").innerHTML = `<b>${ch.length}</b> nya priser${bad ? ` · <span style="color:#ffb4a3">${bad} ogiltiga</span>` : ""}`;
    $("#ilSaveBtn").disabled = !ch.length || bad > 0;
    $("#ilBulkLbl").textContent = `Ändra pris på alla ${Math.min(ilRows().length, 400)} visade`;
  }
  function renderLinkList() {
    const used = R.meta.ingredients.filter(i => i.active && i.used), linked = used.filter(i => i.item_id).length, fx = used.filter(i => !i.item_id && i.fx_article).length;
    $("#ilSum").innerHTML = `<b>${used.length}</b> ingredienser används i recepten · <span class="ilok">${linked} kopplade till lagret</span>${fx ? ` · ${fx} kopplade till Fortnox` : ""} · <b>${used.length - linked - fx}</b> ej kopplade`;
    const sure = R.meta.ingredients.filter(i => i.active && i.used && !i.item_id && !i.fx_article && sureOf(i));
    $("#ilSure").textContent = `Koppla alla med exakt samma namn (${sure.length})`; $("#ilSure").disabled = !sure.length;
    const rows = ilRows();
    $("#ilTable tbody").innerHTML = rows.slice(0, 400).map(i => {
      const it = i.item_id ? stockItems.find(x => x.id === i.item_id) : null, sg = it ? [] : suggest(i);
      const p = it ? i.price : null;  // räknat av servern: receptpris (annars lagerpris) / kg per enhet
      return `<tr data-ing="${i.id}"><td class="c-main"><b>${esc(i.name)}</b>${i.used && i.price_missing ? `<span class="pill bad">Pris saknas</span>` : ""}<span class="sub">${esc((R.grp.get(i.group_id) || {}).name || "")} · i ${i.used} recept${!it && i.own_price ? ` · eget pris ${n2.format(i.own_price)} kr/kg` : ""}${!it && i.fx_article ? ` · Fortnox ${esc(i.fx_article)}` : ""}</span></td>
        <td><input type="text" list="ilItems" data-it value="${it ? esc(itLabel(it)) : ""}" placeholder="Sök lagerartikel…">
          ${sg.length ? `<div class="ilsugg">${sg.map(x => `<button type="button" class="sugg" data-sg="${x.it.id}">${x.score >= 2 ? "Samma namn: " : ""}${esc(x.it.name)} (${esc([catName(x.it.category_id), x.it.unit || "–", x.it.price && !x.it.needs_price ? n2.format(x.it.price) + " kr" : ""].filter(Boolean).join(" · "))})</button>`).join("")}</div>` : ""}
          ${it && !kgUnit(it) && (i.item_factor || 1) === 1 ? `<div class="small" style="color:var(--warn)">${it.unit ? `Lagret räknar i ${esc(it.unit)} – ange kg per ${esc(it.unit)}` : "Lagerartikeln saknar enhet – kontrollera kg per enhet"}</div>` : ""}
          ${it && i.own_price && p && Math.abs(p - i.own_price) / i.own_price > .3 ? `<div class="small" style="color:var(--warn)">Priset ändras från ${n2.format(i.own_price)} (eget pris) till ${n2.format(p)} kr/kg – kontrollera lagerpriset</div>` : ""}</td>
        <td class="num hide-m">${it ? `<input type="text" inputmode="decimal" class="ilfac" data-fac value="${n2.format(i.item_factor || 1)}" ${kgUnit(it) ? 'title="Lagret räknar i kg"' : ""}>` : ""}</td>
        <td class="num">${it ? (p ? n2.format(p) : `<span class="muted">saknas</span>`) : i.price ? `<span class="muted">${n2.format(i.price)}</span>` : "–"}${it && it.price !== undefined ? `<span class="sub">${it.recipe_price != null ? "receptpris" : "lagerpris"}</span>` : `<span class="sub">${it ? "" : i.fx_article ? "fortnox" : "eget pris"}</span>`}</td>
        <td class="num">${i.fx_article && !it ? `<span class="small muted" title="Priset kommer från Fortnox">Fortnox</span>` : it && !canStockPrice() ? "" : `<input type="text" inputmode="decimal" class="ilnew" data-np value="${IL.edits[i.id] != null ? esc(IL.edits[i.id]) : ""}" placeholder="${i.price ? n2.format(i.price) : "kr/kg"}">`}</td></tr>`;
    }).join("") || `<tr><td colspan="5" class="empty">${$("#ilF").value === "unlinked" ? "Alla ingredienser som används är kopplade ✓" : "Inga ingredienser"}</td></tr>`;
    ilMark();
  }
  function ilMark() {
    $$("#ilTable tbody tr[data-ing]").forEach(tr => { const i = R.ing.get(+tr.dataset.ing), raw = IL.edits[i.id];
      tr.classList.toggle("chg", raw != null && raw !== "" && pn(raw) >= 0 && Math.abs(pn(raw) - curP(i)) > 1e-6); });
    ilSummary();
  }
  async function linkIng(id, itemId, factor) {
    const body = { item_id: itemId || null };
    if (factor != null) body.item_factor = factor;
    const r = await api("/api/rec/ingredients/" + id, { method: "PUT", body });
    const k = R.meta.ingredients.findIndex(x => x.id === id); if (k >= 0) R.meta.ingredients[k] = r; R.ing.set(id, r);
    return r;
  }
  async function openLinkList() {
    if (!stockItems.length) { try { stockItems = await api("/api/items"); } catch { stockItems = []; } }
    $("#ilItems").innerHTML = stockItems.map(it => `<option value="${esc(itLabel(it))}">`).join("");
    const gs = $("#ilG"); gs.innerHTML = `<option value="">Alla grupper</option>` + R.meta.ingredient_groups.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join("");
    ["#iToolbar", "#iTableCard", "#iNew", "#iLinkBtn"].forEach(x => $(x).classList.add("hidden"));
    $("#iLinkView").classList.remove("hidden");
    renderLinkList();
  }
  function closeLinkList() {
    ["#iToolbar", "#iTableCard", "#iNew", "#iLinkBtn"].forEach(x => $(x).classList.remove("hidden"));
    $("#iLinkView").classList.add("hidden"); renderIngredients();
  }
  $("#iLinkBtn").onclick = openLinkList;
  $("#ilClose").onclick = closeLinkList;
  $("#ilF").onchange = renderLinkList; $("#ilG").onchange = renderLinkList;
  let ilT; $("#ilQ").oninput = () => { clearTimeout(ilT); ilT = setTimeout(renderLinkList, 150); };
  $("#ilTable tbody").addEventListener("input", e => {
    if (!e.target.matches("[data-np]")) return;
    const id = +e.target.closest("[data-ing]").dataset.ing;
    if (e.target.value.trim() === "") delete IL.edits[id]; else IL.edits[id] = e.target.value;
    ilMark();
  });
  $("#ilTable tbody").addEventListener("keydown", e => {
    if (!e.target.matches("[data-np]") || !["Enter", "ArrowDown", "ArrowUp"].includes(e.key)) return;
    e.preventDefault(); const all = $$("#ilTable [data-np]"), k = all.indexOf(e.target) + (e.key === "ArrowUp" ? -1 : 1);
    if (all[k]) { all[k].focus(); all[k].select(); } else e.target.blur();
  });
  $("#ilBulkOp").onchange = e => { $("#ilBulkVal").placeholder = e.target.value === "pct" ? "+5" : "0,00"; };
  $("#ilBulkGo").onclick = () => {
    const val = pn($("#ilBulkVal").value), op = $("#ilBulkOp").value;
    if (isNaN(val)) return toast("Skriv in ett värde först", true);
    let n = 0;
    for (const i of ilRows().slice(0, 400)) {
      if (i.fx_article && !i.item_id) continue;
      if (i.item_id && !canStockPrice()) continue;
      let v = op === "pct" ? (i.price ? i.price * (1 + val / 100) : null) : val;
      if (v == null || v < 0) continue;
      IL.edits[i.id] = String(Math.round(v * 100) / 100).replace(".", ","); n++;
    }
    renderLinkList(); toast(`${n} priser ändrade – granska och tryck Spara priser`);
  };
  $("#ilUndo").onclick = () => { if (confirm("Ångra alla osparade prisändringar?")) { IL.edits = {}; renderLinkList(); } };
  $("#ilSaveBtn").onclick = async () => {
    const ch = ilChanges(); if (!ch.length) return;
    const tgt = $("#ilTarget").value, linked = ch.filter(x => x.i.item_id), own = ch.filter(x => !x.i.item_id);
    const big = ch.filter(x => x.i.price && Math.abs(x.v - x.i.price) / x.i.price >= .5);
    if (!confirm(`Spara ${ch.length} nya priser?` + (linked.length ? `\n\n${linked.length} är kopplade till lagret: deras ${tgt === "recipe" ? "receptpris" : "lagerpris"} uppdateras (omräknat med kg per lagerenhet).` : "")
      + (own.length ? `\n${own.length} får nytt eget pris på ingrediensen.` : "")
      + (big.length ? `\n\nOBS: ${big.length} ändras med 50 % eller mer.` : ""))) return;
    $("#ilSaveBtn").disabled = true;
    try {
      // flera ingredienser kan peka på samma lagerartikel – sista värdet gäller
      const per = new Map(); linked.forEach(x => per.set(x.i.item_id, Math.round(x.v * (x.i.item_factor || 1) * 1e4) / 1e4));
      if (per.size) await api("/api/prices", { method: "POST", body: { field: tgt, items: [...per].map(([id, price]) => ({ id, price })) } });
      for (const x of own) await api("/api/rec/ingredients/" + x.i.id, { method: "PUT", body: { price: x.v } });
      IL.edits = {}; toast(`${ch.length} priser sparade`);
      await loadMeta(); try { stockItems = await api("/api/items"); } catch {}
      renderLinkList();
    } catch (err) { toast(err.message, true); }
    finally { $("#ilSaveBtn").disabled = false; }
  };
  $("#ilTable tbody").addEventListener("change", async e => {
    const tr = e.target.closest("[data-ing]"); if (!tr) return; const id = +tr.dataset.ing;
    try {
      if (e.target.matches("[data-it]")) {
        const v = e.target.value.trim(), it = itOf(v);
        if (v && !it) return toast("Välj en lagerartikel från listan", true);
        await linkIng(id, it ? it.id : null, it ? 1 : null); toast(it ? `Kopplad till ${it.name}` : "Kopplingen togs bort");
      } else if (e.target.matches("[data-fac]")) {
        const f = parseFloat(e.target.value.replace(/\s/g, "").replace(",", "."));
        if (!(f > 0)) return toast("Skriv ett tal större än 0", true);
        await linkIng(id, R.ing.get(id).item_id, f); toast("Sparat");
      } else return;
      renderLinkList();
    } catch (err) { toast(err.message, true); }
  });
  $("#ilTable tbody").addEventListener("click", async e => {
    const b = e.target.closest("[data-sg]"); if (!b) return;
    const id = +b.closest("[data-ing]").dataset.ing, it = stockItems.find(x => x.id === +b.dataset.sg);
    try { await linkIng(id, it.id, 1); toast(`Kopplad till ${it.name}`); renderLinkList(); } catch (err) { toast(err.message, true); }
  });
  $("#ilSure").onclick = async () => {
    const list = R.meta.ingredients.filter(i => i.active && i.used && !i.item_id && !i.fx_article).map(i => ({ i, it: sureOf(i) })).filter(x => x.it);
    if (!list.length || !confirm(`Koppla ${list.length} ingredienser till lagerartikeln med exakt samma namn?\n\nKontrollera sedan kg per lagerenhet för artiklar som inte räknas i kg.`)) return;
    let n = 0;
    for (const { i, it } of list) { try { await linkIng(i.id, it.id, 1); n++; } catch {} }
    toast(`${n} ingredienser kopplade`); renderLinkList();
  };
  $("#ilCsv").onclick = () => {
    const rows = ilRows(), q = v => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`;
    const lines = [["Ingrediens", "Grupp", "Antal recept", "Lagerartikel", "Lagerenhet", "Kg per lagerenhet", "Pris i recept kr/kg"].map(q).join(";")]
      .concat(rows.map(i => { const it = i.item_id ? stockItems.find(x => x.id === i.item_id) : null, p = i.price;
        return [i.name, (R.grp.get(i.group_id) || {}).name || "", i.used, it ? it.name : "", it ? it.unit : "", it ? String(i.item_factor || 1).replace(".", ",") : "", p ? String(Math.round(p * 100) / 100).replace(".", ",") : ""].map(q).join(";"); }));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" }));
    a.download = "Receptingredienser_lager.csv"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  };

  // ---- Att komplettera: insatsvaror som saknar pris och/eller näringsvärde
  window.openIngMissing = async function () {
    await loadMeta();
    if (!stockItems.length) { try { stockItems = await api("/api/items"); } catch { stockItems = []; } }
    const gs = $("#imG"), cur = gs.value;
    gs.innerHTML = `<option value="">Alla grupper</option>` + R.meta.ingredient_groups.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join("");
    gs.value = cur; renderIngMissing();
  };
  const missPrice = i => i.price_missing;
  function imBadge() {
    const b = $("#imBadge"); if (!b || !R.meta) return;
    const n = R.meta.ingredients.filter(i => i.active && i.used && (i.price_missing || noNutr(i))).length;
    b.textContent = n; b.classList.toggle("hidden", !n || !can("rec_ingredients"));
  }
  function imRows() {
    const f = $("#imF").value, u = $("#imU").value, g = $("#imG").value, q = $("#imQ").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return R.meta.ingredients.filter(i => i.active && (u === "all" || i.used) && (!g || i.group_id === +g) && q.every(t => i.name.toLowerCase().includes(t))
      && (f === "price" ? missPrice(i) : f === "nutr" ? noNutr(i) : f === "both" ? missPrice(i) && noNutr(i) : missPrice(i) || noNutr(i)))
      .sort((a, b) => (b.used || 0) - (a.used || 0) || a.name.localeCompare(b.name, "sv"));
  }
  function renderIngMissing() {
    const used = R.meta.ingredients.filter(i => i.active && i.used);
    const nP = used.filter(missPrice).length, nN = used.filter(noNutr).length;
    $("#imSum").innerHTML = `Av ${used.length} insatsvaror i recepten saknar <b style="color:var(--out)">${nP} pris</b> och <b style="color:#9a5b00">${nN} näringsvärde</b>.`;
    imBadge();
    const rows = imRows();
    $("#imTable tbody").innerHTML = rows.map(i => `<tr data-ing="${i.id}" style="cursor:pointer">
      <td class="c-main"><b>${esc(i.name)}</b></td>
      <td class="small">${esc((R.grp.get(i.group_id) || {}).name || "")}</td>
      <td>${missPrice(i) ? `<span class="pill bad">Pris</span>` : ""}${noNutr(i) ? `<span class="pill nutr">Näringsvärde</span>` : ""}</td>
      <td class="num hide-m">${i.price ? n2.format(i.price) : "–"}${i.price_source === "lager" ? `<span class="src">lager</span>` : i.price_source === "fortnox" ? `<span class="src" style="background:#e4ebf4;color:var(--info)">fortnox</span>` : ""}</td>
      <td class="num">${i.used || ""}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">Inget saknas här ✓</td></tr>`;
  }
  ["#imF", "#imU", "#imG"].forEach(x => $(x).addEventListener("change", renderIngMissing));
  let imT; $("#imQ").addEventListener("input", () => { clearTimeout(imT); imT = setTimeout(renderIngMissing, 150); });
  $("#imTable tbody").addEventListener("click", e => { const tr = e.target.closest("[data-ing]"); if (tr) { R.ingFromMissing = true; openIng(R.ing.get(+tr.dataset.ing)); } });

  let editIng = null;
  function similar(name) {
    const words = name.toLowerCase().replace(/[^a-zåäö0-9 ]/g, " ").split(/\s+/).filter(w => w.length > 2);
    if (!words.length) return [];
    return stockItems.map(it => {
      const n = it.name.toLowerCase();
      return { it, score: words.filter(w => n.includes(w)).length / words.length + (n.startsWith(words[0]) ? .3 : 0) };
    }).filter(x => x.score >= .5).sort((a, b) => b.score - a.score).slice(0, 4).map(x => x.it);
  }
  function openIng(i) {
    editIng = i; const f = $("#ingForm"); f.reset(); $("#ingErr").textContent = "";
    $("#ingTitle").textContent = i ? i.name : "Ny ingrediens";
    $("#ingUsed").innerHTML = i ? (i.used ? (R.ingFromRecipe && i.used > 1 ? `<b style="color:var(--warn)">Ändringar gäller i alla ${i.used} recept som använder ${esc(i.name)}</b>` : `Används i ${i.used} recept`) : "Används inte i något recept") : "";
    f.group_id.innerHTML = `<option value="">Välj grupp…</option>` + R.meta.ingredient_groups.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join("");
    $("#ingItemQ").value = "";
    fillItemSelect("", i ? i.item_id : null);
    const al = RecipeCalc.allergensOf(i);
    $("#ingAlg").innerHTML = RecipeCalc.ALLERGENS.map(([k, n]) => `<label class="algchk"><input type="checkbox" value="${k}" ${al.includes(k) ? "checked" : ""}> ${esc(n)}</label>`).join("");
    if (i) {
      f.name.value = i.name; f.group_id.value = i.group_id; f.is_meat.checked = i.is_meat;
      f.decl_name.value = i.decl_name || ""; f.decl_last.value = i.decl_last || "";
      for (const k of RecipeCalc.NUTR) f[k].value = numStr(i[k]);
      f.price.value = numStr(i.own_price); f.item_id.value = i.item_id || ""; f.item_factor.value = numStr(i.item_factor || 1);
      f.active.checked = i.active;
    } else { f.active.checked = true; f.item_factor.value = "1"; }
    delete $("#ingStockPrices").dataset.item; $("#ingStockPrices").classList.add("hidden");
    $("#ingFxWrap").classList.add("hidden");
    if (window.fxArticlesForPicker) window.fxArticlesForPicker().then(arts => {
      R.fxArts = arts || [];
      $("#ingFxWrap").classList.toggle("hidden", !R.fxArts.length);
      const a = i && i.fx_article ? R.fxArts.find(x => x.article_number === i.fx_article) : null;
      f.fx_article.value = a ? `${a.article_number} – ${a.description}` : (i && i.fx_article) || "";
      syncIngPrice();
    });
    $("#ingDel").classList.toggle("hidden", !i || i.used > 0);
    $("#ingCopy").classList.toggle("hidden", !i || !i.id);
    $("#ingActiveWrap").classList.toggle("hidden", !i);
    syncIngPrice();
    $("#dlgIng").showModal();
  }
  const fxOf = f => { const nr = (f.fx_article.value || "").split(" – ")[0].trim(); return (R.fxArts || []).find(a => a.article_number === nr); };
  function syncIngPrice() {
    const f = $("#ingForm"), id = +f.item_id.value, it = stockItems.find(x => x.id === id), fa = !it ? fxOf(f) : null;
    $("#ingFactorWrap").classList.toggle("hidden", !it && !fa);
    $("#ingOwnWrap").classList.toggle("hidden", !!it || !!fa);
    $("#ingFxWrap").style.opacity = it ? .5 : 1;
    if (!it) $("#ingStockPrices").classList.add("hidden");
    const info = $("#ingPriceInfo"), fac = parseNum(f.item_factor.value) || 1;
    const kgTxt = (v, unit) => v == null ? "–" : /^kg$/i.test(unit || "kg") || fac === 1 && !unit ? `${n2.format(v)} kr/kg` : `${n2.format(v)} kr per ${esc(unit)} <span class="muted">= ${n2.format(v / fac)} kr/kg</span>`;
    const row = (label, val, use, note) => `<tr class="${use ? "use" : ""}"><td>${label}</td><td class="n">${val}</td><td>${use ? `<span class="tag">används i recepten</span>` : note || ""}</td></tr>`;
    let rows = "";
    if (it) {
      const sp = $("#ingStockPrices");
      sp.classList.toggle("hidden", !can("manage_stock") || it.price === undefined);
      if (sp.dataset.item !== String(it.id)) {
        sp.dataset.item = String(it.id);
        f.stock_price.value = it.price && !it.needs_price ? numStr(it.price) : "";
        f.stock_recipe_price.value = it.recipe_price != null ? numStr(it.recipe_price) : "";
      }
      $("#ingSpLbl").textContent = `Lagerpris (kr per ${it.unit || "enhet"})`; $("#ingRpLbl").textContent = `Receptpris (kr per ${it.unit || "enhet"})`;
      const open = !sp.classList.contains("hidden"), eSp = parseNum(f.stock_price.value), eRp = parseNum(f.stock_recipe_price.value);
      const useRp = open ? (!isNaN(eRp) ? eRp : null) : it.recipe_price, useSp = open ? (!isNaN(eSp) ? eSp : null) : (it.needs_price ? null : it.price);
      rows = row("Receptpris", useRp != null ? kgTxt(useRp, it.unit) : `<span class="muted">tomt</span>`, useRp != null, useRp == null ? `<span class="small muted">lagerpriset används</span>` : "")
        + row("Lagerpris", useSp != null ? kgTxt(useSp, it.unit) : `<span style="color:var(--out)">saknas</span>`, useRp == null && useSp != null)
        + (editIng && editIng.own_price ? row("Eget pris på ingrediensen", `${n2.format(editIng.own_price)} kr/kg`, false, `<span class="small muted">används inte när den är kopplad</span>`) : "");
      info.innerHTML = `<div class="small muted" style="margin-bottom:4px">Kopplad till <b>${esc(it.name)}</b></div><table class="ptbl">${rows}</table>`
        + ((useRp ?? useSp) ? "" : `<div class="small" style="color:var(--out);margin-top:4px">Inget pris – recepten räknar med 0 kr.</div>`)
        + (useSp != null && window.recipePriceWarn(useSp, useRp) ? `<div class="pwarn" style="margin:6px 0 0">⚠ ${esc(window.recipePriceWarn(useSp, useRp))}</div>` : "");
    } else if (fa) {
      const base = fa.purchase_price || (fa.last_invoice && fa.last_invoice.price);
      rows = row(`Fortnox ${fa.purchase_price ? "inköpspris" : "senaste faktura"}`, base ? kgTxt(base, fa.unit) : `<span style="color:var(--out)">saknas</span>`, !!base)
        + row("Lagerpris", `<span class="muted">ingen lagerartikel kopplad</span>`, false);
      info.innerHTML = `<table class="ptbl">${rows}</table>`;
    } else {
      const own = parseNum(f.price.value);
      rows = row("Receptpris (eget)", !isNaN(own) && own ? `${n2.format(own)} kr/kg` : `<span style="color:var(--out)">saknas</span>`, !isNaN(own) && own > 0)
        + row("Lagerpris", `<span class="muted">ingen lagerartikel kopplad</span>`, false, `<span class="small muted">koppla ovan för att använda lagrets pris</span>`);
      info.innerHTML = `<table class="ptbl">${rows}</table>`;
    }
    info.classList.remove("hidden");
    const sug = $("#ingSuggest");
    if (!it && f.name.value.trim()) {
      const s = similar(f.name.value);
      sug.innerHTML = s.length ? "Liknande i lagret: " + s.map(x => `<button type="button" class="linkbtn" style="padding:0 4px" data-link="${x.id}">${esc(x.name)}</button><span class="small muted">(${esc([catName(x.category_id), x.price && !x.needs_price ? n2.format(x.price) + " kr" : ""].filter(Boolean).join(", "))})</span>`).join(" ") : "";
    } else sug.innerHTML = "";
  }
  // lagerartiklar i kopplingslistan, filtrerade på sökordet (alla ord ska finnas i namn, kategori, leverantör eller artikelnr)
  function fillItemSelect(q, keep) {
    const f = $("#ingForm"), words = q.toLowerCase().split(/\s+/).filter(Boolean), cur = keep != null ? keep : +f.item_id.value || null;
    const catN = id => state.cats.find(c => c.id === id)?.name || "Lager";
    const hit = it => !words.length || it.id === cur || words.every(w => `${it.name} ${catN(it.category_id)} ${it.supplier || ""} ${it.article_no || ""}`.toLowerCase().includes(w));
    const cats = {}; let n = 0;
    stockItems.filter(hit).forEach(it => { n++; (cats[it.category_id] = cats[it.category_id] || []).push(it); });
    f.item_id.innerHTML = `<option value="">– Ingen koppling, använd eget pris –</option>` + Object.values(cats).map(list =>
      `<optgroup label="${esc(catN(list[0].category_id))}">${list.map(it => `<option value="${it.id}">${esc(it.name)} (${esc(catN(it.category_id))} · ${esc(it.unit || "?")}${it.price ? " · " + n2.format(it.price) + " kr" : ""})</option>`).join("")}</optgroup>`).join("");
    f.item_id.value = cur ? String(cur) : "";
    f.item_id.size = words.length ? Math.min(8, Math.max(2, n + 1)) : 0;  // visa träffarna som en lista medan man söker
    $("#ingItemHits").textContent = words.length ? (n ? `${n} träff${n === 1 ? "" : "ar"} – klicka för att välja (Enter väljer första)` : "Inga träffar") : "";
  }
  $("#ingItemQ").addEventListener("input", e => fillItemSelect(e.target.value));
  $("#ingItemQ").addEventListener("keydown", e => {
    const sel = $("#ingForm").item_id;
    if (e.key === "ArrowDown") { e.preventDefault(); sel.focus(); if (!sel.value && sel.options.length > 1) { sel.selectedIndex = 1; syncIngPrice(); } }
    if (e.key === "Enter") { e.preventDefault(); const o = [...sel.options].find(x => x.value); if (o) { sel.value = o.value; syncIngPrice(); fillItemSelect("", +o.value); e.target.value = ""; } }
  });
  // vald lagerartikel med förpackningsvikt: kg per lagerenhet hämtas därifrån
  $("#ingForm").item_id.addEventListener("change", () => { const it = stockItems.find(x => x.id === +$("#ingForm").item_id.value); if (it && it.kg_per_unit) { $("#ingForm").item_factor.value = numStr(it.kg_per_unit); syncIngPrice(); } });
  $("#ingForm").item_id.addEventListener("change", () => { if ($("#ingItemQ").value) { const v = +$("#ingForm").item_id.value || null; $("#ingItemQ").value = ""; fillItemSelect("", v); } });
  $("#ingForm").item_id.addEventListener("change", syncIngPrice);
  $("#ingForm").item_factor.addEventListener("input", syncIngPrice);
  $("#ingForm").stock_price.addEventListener("input", syncIngPrice);
  $("#ingForm").price.addEventListener("input", syncIngPrice);
  $("#ingForm").stock_recipe_price.addEventListener("input", syncIngPrice);
  $("#ingForm").name.addEventListener("input", syncIngPrice);
  $("#ingForm").fx_article.addEventListener("input", syncIngPrice);
  $("#ingSuggest").addEventListener("click", e => { const b = e.target.closest("[data-link]"); if (!b) return; $("#ingForm").item_id.value = b.dataset.link; syncIngPrice(); });
  $("#ingForm").addEventListener("submit", async e => {
    e.preventDefault(); const f = e.target;
    const body = { name: f.name.value, group_id: f.group_id.value, is_meat: f.is_meat.checked, price: f.price.value,
      decl_name: f.decl_name.value.trim(), decl_last: f.decl_last.value.trim(),
      allergens: $$("#ingAlg input:checked").map(x => x.value),
      item_id: f.item_id.value || null, item_factor: f.item_factor.value || 1 };
    if (!$("#ingFxWrap").classList.contains("hidden")) {
      const v = f.fx_article.value.trim(), nr = v.split(" – ")[0].trim();
      if (v && !fxOf(f)) { $("#ingErr").textContent = "Välj Fortnox-artikeln från listan (eller töm fältet)"; return; }
      body.fx_article = v ? nr : null;
    }
    for (const k of RecipeCalc.NUTR) body[k] = f[k].value;
    if (editIng) body.active = f.active.checked;
    // lager- och receptpris på den kopplade lagerartikeln
    const it = stockItems.find(x => x.id === +f.item_id.value), spOn = it && !$("#ingStockPrices").classList.contains("hidden");
    const priceJobs = [];
    if (spOn) {
      const sv = f.stock_price.value.trim(), rv = f.stock_recipe_price.value.trim();
      if (sv !== "" && !(parseNum(sv) >= 0)) { $("#ingErr").textContent = "Ogiltigt lagerpris"; return; }
      if (rv !== "" && !(parseNum(rv) >= 0)) { $("#ingErr").textContent = "Ogiltigt receptpris"; return; }
      if (sv !== "" && (parseNum(sv) !== it.price || it.needs_price)) priceJobs.push({ field: "stock", items: [{ id: it.id, price: parseNum(sv) }] });
      const rNew = rv === "" ? null : parseNum(rv);
      if (rNew !== (it.recipe_price != null ? it.recipe_price : null)) priceJobs.push({ field: "recipe", items: [{ id: it.id, price: rNew == null ? "" : rNew }] });
      const w = priceJobs.length && window.recipePriceWarn(sv !== "" ? parseNum(sv) : it.price, rNew, it.name);
      if (w && !confirm(w + "\n\nSpara ändå?")) return;
    }
    try {
      for (const j of priceJobs) await api("/api/prices", { method: "POST", body: j });
      if (priceJobs.length) { try { stockItems = await api("/api/items"); } catch {} }
      if (editIng) await api("/api/rec/ingredients/" + editIng.id, { method: "PUT", body }); else await api("/api/rec/ingredients", { method: "POST", body });
      const fromRecipe = R.ingFromRecipe;
      $("#dlgIng").close(); toast(priceJobs.length ? "Ingrediensen och lagerpriserna sparades" : "Ingrediensen sparades"); await loadMeta(); renderIngredients();
      if (fromRecipe && R.cur) recalc();
      if (state.view === "ingmissing") renderIngMissing();
    } catch (err) { $("#ingErr").textContent = err.message; }
  });
  // Kopiera (Mattias 2026-12-07): fyller dialogen med samma uppgifter som en NY ingrediens. Inget sparas förrän man trycker Spara,
  // och originalet ändras aldrig. Namn, näringsvärden, allergener, pris och kopplingar följer med – ändra det som skiljer.
  $("#ingCopy").onclick = () => {
    const src = editIng; if (!src) return;
    openIng({ ...src, id: null, name: src.name + " (kopia)", used: 0, active: true });
    editIng = null;
    $("#ingTitle").textContent = "Ny ingrediens";
    $("#ingUsed").innerHTML = `Kopia av <b>${esc(src.name)}</b> – sparas som en ny ingrediens. Originalet ändras inte.`;
    $("#ingDel").classList.add("hidden"); $("#ingCopy").classList.add("hidden"); $("#ingActiveWrap").classList.add("hidden");
    const n = $("#ingForm").name; n.focus(); n.select();
  };
  $("#ingDel").onclick = async () => {
    if (!confirm(`Ta bort ${editIng.name}?`)) return;
    try { await api("/api/rec/ingredients/" + editIng.id, { method: "DELETE" }); $("#dlgIng").close(); toast("Ingrediensen togs bort"); await loadMeta(); renderIngredients(); }
    catch (err) { $("#ingErr").textContent = err.message; }
  };
})();
