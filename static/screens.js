// Sälj → Skärmar & mål: informationsskärmar (profiler, kiosk-PC) och budget/mål (Petterssons 4.0, V1)
(function () {
  const S = { a: null, b: null, year: new Date().getFullYear(), scope: "company", metric: "orders" };
  const nf = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const MON = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];

  window.openScreens = async function () {
    const tasks = [];
    if (can("display_admin")) tasks.push(loadScreens()); else $("#scScreens").innerHTML = "";
    if (can("budget_admin") || can("mgmt_view")) tasks.push(loadBudget()); else $("#scBudget").innerHTML = "";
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
        <label class="chk" style="margin:0"><input type="checkbox" data-st="sound" ${st.sound ? "checked" : ""}> Ljudsignal när ett orderstopp blir rött (defektering)</label>
        <label style="display:flex;gap:6px;align-items:center">Uppdatera var <input type="number" min="20" max="600" data-st="refresh" value="${st.refresh || 45}" style="width:70px"> s</label>
        ${on.defekt ? `<label style="display:flex;gap:6px;align-items:center">Leveransformer (tomt = alla) <input type="text" data-stl="calls_forms" value="${esc((st.calls_forms || []).join(", "))}" placeholder="Mejeri 1, Coop" style="width:220px"></label>` : ""}</div>
      ${p.id ? `<div class="small muted">Egen adress: <code>${esc(location.origin)}/display</code> (kiosk-PC kopplad till profilen)${on.defekt ? ` · direktvy: <code>${esc(location.origin)}/display/defektering</code>` : ""}</div>` : ""}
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
        pf.querySelectorAll("[data-stl]").forEach(x => st[x.dataset.stl] = x.value.split(",").map(s => s.trim()).filter(Boolean));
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

  // ---------------- budget och mål (läsvy – redigering sker i /admin/budget)
  async function loadBudget() {
    let a;
    try { a = await api(`/api/budget/aktiv?year=${S.year}`); } catch (e) { $("#scBudget").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const months = MON.map((m, i) => `${S.year}-${String(i + 1).padStart(2, "0")}`), co = (a.lines && a.lines.company) || {};
    const tot = months.reduce((x, p) => x + (co[p] || 0), 0);
    $("#scBudget").innerHTML = `<div class="incard"><h3>🎯 Budget och mål</h3>
      <div class="lead">Budgeten tas fram, godkänns och aktiveras i budgetverktyget. Skärmar och mål använder bara den <b>beslutade (aktiva)</b> budgeten – finns ingen jämförs mot förra året.</div>
      <div style="display:flex;gap:8px;align-items:center;margin-bottom:10px"><a class="btn primary" href="/admin/budget" target="_blank" rel="noopener">Öppna budget och prognos ↗</a>
        <select id="buYear">${[S.year - 1, S.year, S.year + 1, S.year + 2].map(y => `<option ${y === S.year ? "selected" : ""}>${y}</option>`).join("")}</select></div>
      ${a.version ? `<div class="small muted" style="margin-bottom:6px">Aktiv: <b>${esc(a.version.name)}</b> · aktiverad ${esc(a.version.activated_at || "")} · underlag ${a.version.basis === "invoiced" ? "fakturerad försäljning" : "orderingång"}</div>
        <table class="crtbl"><thead><tr><th>Månad</th><th class="num">Budget</th></tr></thead><tbody>
        ${months.map((p, i) => `<tr><td>${MON[i]}</td><td class="num">${nf.format(co[p] || 0)}</td></tr>`).join("")}
        <tr><td><b>Totalt</b></td><td class="num"><b>${nf.format(tot)}</b></td></tr></tbody></table>`
        : `<div class="empty">Ingen aktiv budget för ${S.year}. Skärmarna jämför mot förra året.</div>`}</div>`;
  }
  $("#scBudget").addEventListener("change", e => { if (e.target.id === "buYear") { S.year = +e.target.value; loadBudget(); } });
})();
