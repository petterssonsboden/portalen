// Sälj → Skärmar & mål: informationsskärmar (profiler, kiosk-PC) och budget/mål (Petterssons 4.0, V1)
(function () {
  const S = { a: null, b: null, year: new Date().getFullYear(), scope: "company", metric: "orders" };
  const nf = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const MON = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];

  window.openScreens = async function () {
    const tasks = [];
    if (can("display_admin")) tasks.push(loadScreens()); else $("#scScreens").innerHTML = "";
    if (can("budget_admin")) tasks.push(loadBudget()); else $("#scBudget").innerHTML = "";
    await Promise.all(tasks);
  };

  // ---------------- skärmar
  async function loadScreens() {
    try { S.a = await api("/api/display/admin"); } catch (e) { $("#scScreens").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const a = S.a, pname = id => (a.profiles.find(p => p.id === id) || {}).name || "–";
    const ago = t => { if (!t) return "aldrig"; const m = Math.round((Date.now() - new Date(t.replace(" ", "T"))) / 60000); return m < 2 ? "nyss" : m < 120 ? m + " min sedan" : t.slice(0, 16); };
    $("#scScreens").innerHTML = `
      <div class="incard"><h3>📺 Skärmar (kiosk-PC)</h3><div class="lead">Varje TV/kiosk-PC kopplas en gång med en engångskod. Öppna <code>${esc(location.origin)}/display</code> på kiosk-PC:n och skriv in koden. Skärmen kan bara läsa sin egen profil.</div>
        <table class="crtbl"><thead><tr><th>Skärm</th><th>Profil</th><th>Status</th><th>Senast aktiv</th><th></th></tr></thead><tbody>
        ${a.devices.map(d => `<tr data-dev="${d.id}"><td><b>${esc(d.name)}</b><span class="sub">${esc(d.last_ip || "")}</span></td>
          <td><select data-devprof>${`<option value="">– ingen –</option>` + a.profiles.map(p => `<option value="${p.id}" ${p.id === d.profile_id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></td>
          <td>${d.revoked ? `<span class="pill" style="background:#fbeeea;color:var(--out)">återkallad</span>` : d.paired ? `<span class="pill" style="background:#e3f1e6;color:var(--in)">kopplad</span>` : d.pair_code ? `<span class="pill">väntar på kod <b>${esc(d.pair_code)}</b></span>` : `<span class="pill">ej kopplad</span>`}</td>
          <td class="small">${esc(ago(d.last_seen))}${d.last_ok ? `<span class="sub">data ok ${esc(ago(d.last_ok))}</span>` : ""}</td>
          <td class="num nowrap"><button type="button" class="btn sm" data-newcode>Ny kod</button> ${d.revoked ? "" : `<button type="button" class="btn sm" data-revoke>Återkalla</button>`}</td></tr>`).join("") || `<tr><td colspan="5" class="small muted">Inga skärmar än.</td></tr>`}
        </tbody></table>
        <div style="display:flex;gap:8px;margin-top:10px;align-items:center"><input type="text" id="scNewName" placeholder="Namn, t.ex. TV säljkontoret" style="max-width:260px">
          <select id="scNewProf" style="max-width:220px">${a.profiles.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select>
          <button type="button" class="btn primary" id="scNewDev">+ Ny skärm</button></div>
        <div id="scCode"></div></div>
      <div class="incard" style="margin-top:14px"><h3>🎛 Skärmprofiler</h3><div class="lead">Vilka vyer som visas, i vilken ordning och hur länge. Ändringar slår igenom på skärmarna inom en minut.</div>
        <div id="scProfiles">${a.profiles.map(profForm).join("")}</div>
        <button type="button" class="btn" id="scNewProfile" style="margin-top:8px">+ Ny profil</button></div>
      <details style="margin-top:10px"><summary class="small muted">Ändringslogg för skärmar</summary><table class="crtbl">${a.log.map(l => `<tr><td class="small">${esc(l.at)}</td><td class="small">${esc(l.username || "skärm")}</td><td class="small">${esc(l.action)}</td><td class="small">${esc(l.detail)}</td></tr>`).join("")}</table></details>`;
  }
  function profForm(p) {
    const v = S.a.views, on = Object.fromEntries((p.views || []).map((x, i) => [x.type, { s: x.seconds, i }])), st = p.settings || {};
    const order = [...(p.views || []).map(x => x.type), ...Object.keys(v).filter(k => !on[k])];
    return `<div class="scprof" data-prof="${p.id || "new"}"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <input type="text" data-k="name" value="${esc(p.name || "")}" placeholder="Profilnamn" style="max-width:240px;font-weight:700">
        ${S.a.can_private ? `<label class="chk" style="margin:0"><input type="checkbox" data-k="private" ${p.private ? "checked" : ""}> Privat ledningsskärm</label>` : ""}
        <span class="grow"></span>${p.id ? `<a class="btn sm" href="/display?preview=${p.id}" target="_blank" rel="noopener">Förhandsgranska ↗</a>` : ""}
        <button type="button" class="btn primary sm" data-saveprof>Spara</button></div>
      <div class="scviews">${order.map(k => `<label class="scv ${on[k] ? "on" : ""}"><input type="checkbox" data-view="${k}" ${on[k] ? "checked" : ""} ${k === "management" && !S.a.can_private ? "disabled" : ""}> ${esc(v[k])}
        <span><input type="number" min="8" max="600" data-sec="${k}" value="${on[k] ? on[k].s : 25}"> s</span></label>`).join("")}</div>
      <div style="display:flex;gap:16px;flex-wrap:wrap" class="small">
        <label class="chk" style="margin:0"><input type="checkbox" data-st="rotate" ${st.rotate !== false ? "checked" : ""}> Rotera vyerna</label>
        <label class="chk" style="margin:0"><input type="checkbox" data-st="pinned_top" ${st.pinned_top !== false ? "checked" : ""}> Dagens orderingång alltid överst</label>
        <label class="chk" style="margin:0"><input type="checkbox" data-st="animations" ${st.animations !== false ? "checked" : ""}> Animationer och firande</label>
        <label class="chk" style="margin:0"><input type="checkbox" data-st="names" ${st.names ? "checked" : ""}> Visa säljarnas namn och resultat</label>
        <label style="display:flex;gap:6px;align-items:center">Uppdatera var <input type="number" min="20" max="600" data-st="refresh" value="${st.refresh || 45}" style="width:70px"> s</label></div>
      <div class="small muted" style="margin-top:4px">Ordningen = ordningen i listan (kryssade vyer). Individuella säljarresultat på gemensamma skärmar bör bara slås på efter beslut om integritet och arbetsmiljö.</div></div>`;
  }
  $("#scScreens").addEventListener("click", async e => {
    const t = e.target, tr = t.closest("[data-dev]");
    try {
      if (t.id === "scNewDev") {
        const r = await api("/api/display/devices", { method: "POST", body: { name: $("#scNewName").value, profile_id: +$("#scNewProf").value } });
        await loadScreens(); showCode(r.pair_code); return;
      }
      if (tr && t.closest("[data-newcode]")) { const r = await api("/api/display/devices/" + tr.dataset.dev, { method: "PUT", body: { new_code: true } }); await loadScreens(); showCode(r.pair_code); return; }
      if (tr && t.closest("[data-revoke]")) { if (!confirm("Återkalla skärmen? Den slutar visa data direkt och måste kopplas om med en ny kod.")) return;
        await api("/api/display/devices/" + tr.dataset.dev, { method: "PUT", body: { revoke: true } }); toast("Skärmen är återkallad"); loadScreens(); return; }
      if (t.id === "scNewProfile") { $("#scProfiles").insertAdjacentHTML("beforeend", profForm({ name: "", views: [{ type: "sales", seconds: 30 }], settings: {} })); return; }
      const pf = t.closest("[data-saveprof]") && t.closest(".scprof");
      if (pf) {
        const views = [...pf.querySelectorAll("[data-view]")].filter(x => x.checked).map(x => ({ type: x.dataset.view, seconds: +pf.querySelector(`[data-sec="${x.dataset.view}"]`).value || 25 }));
        const st = {}; pf.querySelectorAll("[data-st]").forEach(x => st[x.dataset.st] = x.type === "checkbox" ? x.checked : +x.value);
        const priv = pf.querySelector('[data-k="private"]');
        const body = { name: pf.querySelector('[data-k="name"]').value, views, settings: st, private: priv ? priv.checked : false };
        if (pf.dataset.prof === "new") await api("/api/display/profiles", { method: "POST", body }); else await api("/api/display/profiles/" + pf.dataset.prof, { method: "PUT", body });
        toast("Profilen sparad"); loadScreens();
      }
    } catch (err) { toast(err.message, true); }
  });
  $("#scScreens").addEventListener("change", async e => {
    const s = e.target.closest("[data-devprof]"); if (s) { try { await api("/api/display/devices/" + s.closest("[data-dev]").dataset.dev, { method: "PUT", body: { profile_id: s.value ? +s.value : null } }); toast("Skärmen byter profil inom en minut"); } catch (err) { toast(err.message, true); } }
    const v = e.target.closest("[data-view]"); if (v) v.closest(".scv").classList.toggle("on", v.checked);
  });
  function showCode(code) {
    $("#scCode").innerHTML = `<div class="sccode"><div>Kod till kiosk-PC:n (gäller 15 minuter)</div><b>${esc(code.slice(0, 3))} ${esc(code.slice(3))}</b>
      <div class="small">Öppna <code>${esc(location.origin)}/display</code> på kiosk-PC:n, skriv in koden och tryck <i>Koppla skärmen</i>. Kioskläge i Windows: se README (Chrome --kiosk).</div></div>`;
  }

  // ---------------- budget och mål
  async function loadBudget() {
    try { S.b = await api(`/api/kpi/budget?year=${S.year}&metric=${S.metric}`); } catch (e) { $("#scBudget").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const b = S.b, cur = {}; b.budget.filter(x => x.scope === S.scope).forEach(x => cur[x.period] = x.amount);
    const scopes = [["company", "Hela företaget"], ...b.sellers.map(s => ["seller:" + s, "Säljare: " + s])];
    const sum = a => a.reduce((x, y) => x + (y || 0), 0);
    const months = MON.map((m, i) => `${S.year}-${String(i + 1).padStart(2, "0")}`);
    $("#scBudget").innerHTML = `<div class="incard"><h3>🎯 Budget och mål</h3><div class="lead">Månadsbudget för orderingång. Vecko- och dagsmål på skärmarna räknas fram ur månadsbudgeten fördelad på arbetsdagar (helgdagar räknas bort).</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px">
        <select id="buYear">${[S.year - 1, S.year, S.year + 1, S.year + 2].map(y => `<option ${y === S.year ? "selected" : ""}>${y}</option>`).join("")}</select>
        <select id="buScope">${scopes.map(([k, n]) => `<option value="${esc(k)}" ${k === S.scope ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>
        <span class="grow"></span>
        <input type="text" id="buTotal" placeholder="Årsbelopp, t.ex. 6 500 000" style="max-width:190px"><button type="button" class="btn sm" id="buSpread" title="Fördelar årsbeloppet efter ${esc(S.b.season_basis || "säsong")}">Fördela (${esc((S.b.season_basis || "säsong").split(" ")[0])})</button>
        <button type="button" class="btn sm" id="buCopy" title="Förra årets utfall per månad + angiven procent">Förra året + <input type="number" id="buPct" value="10" style="width:52px;padding:2px 4px"> %</button></div>
      <table class="crtbl"><thead><tr><th>Månad</th><th class="num">Arbetsdagar</th><th class="num">Utfall förra året</th><th class="num">Utfall i år</th><th class="num" style="width:180px">Budget</th><th class="num">Uppfyllt</th></tr></thead><tbody>
      ${months.map((p, i) => `<tr><td>${MON[i]}</td><td class="num">${b.workdays[i]}</td><td class="num">${nf.format(b.last_year[i])}</td><td class="num">${nf.format(b.actual[i])}</td>
        <td class="num"><input type="text" data-m="${p}" value="${cur[p] != null ? nf.format(cur[p]) : ""}" style="text-align:right"></td>
        <td class="num">${cur[p] ? Math.round(b.actual[i] / cur[p] * 100) + " %" : "–"}</td></tr>`).join("")}
      <tr><td><b>Totalt</b></td><td class="num">${sum(b.workdays)}</td><td class="num"><b>${nf.format(sum(b.last_year))}</b></td><td class="num"><b>${nf.format(sum(b.actual))}</b></td><td class="num"><b id="buSum">${nf.format(sum(Object.values(cur)))}</b></td><td></td></tr></tbody></table>
      <div style="display:flex;gap:8px;margin-top:10px"><button type="button" class="btn primary" id="buSave">Spara budget</button><span class="small muted" style="align-self:center">Utfall = orderingång (orderbaserat) exkl. moms. Tomt fält = ingen budget den månaden.</span></div></div>`;
  }
  const num = v => +String(v || "").replace(/\s/g, "").replace(",", ".") || 0;
  $("#scBudget").addEventListener("change", e => {
    if (e.target.id === "buYear") { S.year = +e.target.value; loadBudget(); }
    if (e.target.id === "buScope") { S.scope = e.target.value; loadBudget(); }
  });
  $("#scBudget").addEventListener("input", e => { if (e.target.dataset.m) $("#buSum").textContent = nf.format($$("#scBudget [data-m]").reduce((a, x) => a + num(x.value), 0)); });
  $("#scBudget").addEventListener("click", async e => {
    const t = e.target, ins = $$("#scBudget [data-m]");
    if (t.id === "buSpread") { const tot = num($("#buTotal").value); if (!tot) { toast("Skriv ett årsbelopp först", true); return; }
      ins.forEach((x, i) => x.value = nf.format(Math.round(tot * S.b.season_share[i] / 100) * 100)); ins[0].dispatchEvent(new Event("input", { bubbles: true })); return; }
    if (t.id === "buCopy") { const f = 1 + num($("#buPct").value) / 100; ins.forEach((x, i) => x.value = S.b.last_year[i] ? nf.format(Math.round(S.b.last_year[i] * f / 100) * 100) : ""); ins[0].dispatchEvent(new Event("input", { bubbles: true })); return; }
    if (t.id === "buSave") {
      const months = {}; ins.forEach(x => months[x.dataset.m] = x.value.trim() === "" ? null : num(x.value));
      try { await api("/api/kpi/budget", { method: "PUT", body: { scope: S.scope, metric: S.metric, months } }); toast("Budgeten är sparad"); loadBudget(); } catch (err) { toast(err.message, true); }
    }
  });
})();
