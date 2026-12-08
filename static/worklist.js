// Sälj → Idag: "Det här bör du göra idag" – prioriterad arbetslista per säljare (Petterssons 4.0, V1)
(function () {
  const W = { d: null, seller: null, f: "" };
  const nf = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const kr = v => nf.format(v || 0) + " kr";
  const KIND = { lost: "⚠", due: "📅", declining: "📉", stopped: "🔻", seasonal: "🗓", cross: "🛒" };

  window.openToday = async function () {
    $("#wlList").innerHTML = `<div class="empty">Tar fram dagens viktigaste kundkontakter…</div>`;
    try { W.d = await api("/api/arbetslista" + (W.seller != null ? "?saljare=" + encodeURIComponent(W.seller) : "")); }
    catch (e) { $("#wlList").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    if (W.seller == null) W.seller = W.d.seller || "";
    $("#wlSeller").innerHTML = `<option value="">Alla säljare</option>` + W.d.sellers.map(s => `<option ${s === W.seller ? "selected" : ""}>${esc(s)}</option>`).join("");
    $("#wlSeller").value = W.seller;
    render();
  };
  function render() {
    const d = W.d, items = d.items.filter(x => !W.f || x.signals.some(s => s.kind === W.f));
    const tot = items.reduce((a, x) => a + x.value_month, 0);
    const counts = {}; d.items.forEach(x => x.signals.forEach(s => counts[s.kind] = (counts[s.kind] || 0) + 1));
    $("#wlHead").innerHTML = `<div class="kpis-l"><div><b>${items.length}</b><span>kunder att kontakta</span></div><div><b>~${kr(tot)}</b><span>uppskattad potential per månad</span></div>
      <div><b>${items.filter(x => x.score >= 70).length}</b><span>hög prioritet (≥ 70)</span></div>${d.hidden ? `<div><b>${d.hidden}</b><span>klara/uppskjutna (dolda)</span></div>` : ""}<div style="display:flex;align-items:center"><button type="button" class="btn" data-wlacts>📞 Säljkontakter – översikt</button></div></div>
      <div class="wlfilt"><button type="button" class="${!W.f ? "on" : ""}" data-f="">Alla</button>${Object.entries({ lost: "Slutat beställa", due: "Borde ha beställt", declining: "Köper mindre", stopped: "Slutat köpa artiklar", seasonal: "Säsong", cross: "Merförsäljning" })
        .map(([k, n]) => `<button type="button" class="${W.f === k ? "on" : ""}" data-f="${k}">${KIND[k]} ${n} <span>${counts[k] || 0}</span></button>`).join("")}</div>
      ${!d.mine && W.seller === "" && can("crm_assign") ? `<div class="small muted" style="margin:6px 0">Tips: koppla säljarna till sina användarkonton (Sälj → Kunder → Säljare) så ser varje säljare sin egen lista direkt.</div>` : ""}`;
    $("#wlList").innerHTML = items.slice(0, 60).map((x, i) => `<div class="wlrow" data-cn="${esc(x.customer_number)}">
        <div class="wlscore" title="Värde ${x.score_parts["värde"]} · brådska ${x.score_parts["brådska"]} · säkerhet ${x.score_parts["säkerhet"]}"><b>${x.score}</b><span>prio</span></div>
        <div class="wlmain"><div class="wltop"><button type="button" class="cl" data-cu="${esc(x.customer_number)}"><b>${i + 1}. ${esc(x.customer)}</b></button>
          <span class="wltag">${KIND[x.signals[0].kind] || ""} ${esc(x.main)}</span>${W.seller === "" && x.seller ? `<span class="small muted">${esc(x.seller)}</span>` : ""}<span class="grow"></span><b class="wlval">~${kr(x.value_month)}/mån</b></div>
          <ul class="wlwhy">${x.signals.map(s => `<li>${KIND[s.kind]} <b>${esc(s.label)}:</b> ${esc(s.why)}</li>`).join("")}</ul>
          ${x.offer.length ? `<div class="wloffer"><span class="small muted">Erbjud:</span> ${x.offer.map(o => `<span class="wlo" title="${esc(o.arg)}">${esc(o.type)} ${esc(o.name)}</span>`).join("")}</div>
            <div class="small muted" style="margin-top:4px">Argument: ${esc(x.offer[0].arg)}.</div>` : ""}
          ${x.last_act ? `<div class="small muted" style="margin-top:4px">Senaste säljkontakt: <b>${esc(x.last_act.outcome_sv)}</b> · ${esc(x.last_act.kind_sv)} ${esc(x.last_act.at.slice(0, 10))} · ${esc(x.last_act.user_name)}</div>` : ""}
          <div class="wlact"><span class="small muted">Följ upp senast ${esc(x.follow_up)}</span><span class="grow"></span>
            ${x.offer[0] && x.offer[0].type !== "🗓" ? `<button type="button" class="btn sm" data-offer="${esc(x.offer[0].article)}">Skapa erbjudande</button>` : ""}
            <button type="button" class="btn sm" data-snooze>Skjut upp 3 dagar</button><button type="button" class="btn sm primary" data-done>✓ Registrera kontakt</button></div></div></div>`).join("")
      || `<div class="empty">Inget att göra just nu – inga kunder med signaler${W.seller ? " för " + esc(W.seller) : ""}.</div>`;
  }
  $("#wlSeller").onchange = e => { W.seller = e.target.value; window.openToday(); };
  // Säljkontakter: översikt över registrerade kontakter och om kunden beställde efteråt
  const A = { days: 30, who: "" };
  async function openActs() {
    $("#wlHead").innerHTML = ""; $("#wlList").innerHTML = `<div class="empty">Hämtar säljkontakter…</div>`;
    let d; try { d = await api(`/api/aktiviteter?dagar=${A.days}${A.who ? "&vem=" + encodeURIComponent(A.who) : ""}`); } catch (e) { $("#wlList").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const pc = v => v == null ? "–" : v + " %";
    $("#wlHead").innerHTML = `<div class="fl" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px"><button type="button" class="btn sm" data-wlback>← Tillbaka till dagens lista</button>
      <span class="small muted">Period:</span><div class="wlfilt" style="margin:0">${[7, 30, 90, 365].map(n => `<button type="button" class="${A.days === n ? "on" : ""}" data-adays="${n}">${n === 365 ? "1 år" : n + " dagar"}</button>`).join("")}</div></div>
      <div class="incard" style="margin-bottom:12px"><h3>Säljkontakter senaste ${d.days === 365 ? "året" : d.days + " dagarna"}</h3><div class="lead">Beställde = kunden lade en order inom ${d.followup_days} dagar efter kontakten (räknas ur ordrarna). Klicka på ett namn för att se bara dennes kontakter.</div>
      ${d.summary.length ? `<div style="overflow-x:auto"><table><tr class="small muted"><td>Vem</td><td class="num">Kontakter</td><td class="num">Beställde efteråt</td><td>Vanligaste utfall</td></tr>
        ${d.summary.map(p => `<tr><td><button type="button" class="cl" data-awho="${esc(p.user_name)}"><b>${esc(p.user_name)}</b></button></td><td class="num">${p.count}</td><td class="num">${p.ordered}/${p.decided}<span class="sub">${pc(p.ordered_pct)}</span></td>
          <td class="small">${Object.entries(p.by_outcome).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, n]) => `${esc(d.outcomes[k] || k)} ${n}`).join(" · ")}</td></tr>`).join("")}</table></div>` : `<div class="small muted">Inga säljkontakter registrerade i perioden. Registrera med ✓ Registrera kontakt i dagens lista eller i ringlistan.</div>`}</div>
      ${A.who ? `<div class="small" style="margin-bottom:6px">Visar <b>${esc(A.who)}</b> · <button type="button" class="linkbtn" data-awho="">visa alla</button></div>` : ""}`;
    const tmp = { activities: d.activities, followup_days: d.followup_days, me: d.me, admin: d.admin };
    $("#wlList").innerHTML = d.activities.length ? `<div class="incard"><h3>Kontakter (${d.total})</h3>${d.activities.map(a => `<div style="border-top:1px solid var(--line2);padding:6px 0"><button type="button" class="cl" data-cu="${esc(a.customer_number)}"><b>${esc(a.customer)}</b></button>
        ${window.psAct ? window.psAct.histHtml({ ...tmp, activities: [a] }, 1).replace('<div class="pa-hist">', '<div class="pa-hist">').replace('<div class="pa-it">', '<div class="pa-it" style="border-top:0;padding-top:2px">') : ""}</div>`).join("")}</div>` : "";
  }
  window.openSaljKontakter = openActs;
  $("#view-today").addEventListener("click", async e => {
    if (e.target.closest("[data-wlacts]")) { openActs(); return; }
    if (e.target.closest("[data-wlback]")) { window.openToday(); return; }
    const ad = e.target.closest("[data-adays]"); if (ad) { A.days = +ad.dataset.adays; openActs(); return; }
    const aw = e.target.closest("[data-awho]"); if (aw) { A.who = aw.dataset.awho; openActs(); return; }
    const pd = e.target.closest("[data-padel]"); if (pd && window.psAct) { if (confirm("Ta bort den här registrerade kontakten?")) { try { await window.psAct.call("DELETE", "/api/aktiviteter/" + pd.dataset.padel); openActs(); } catch (err) { toast(err.message, true); } } return; }
    const f = e.target.closest("[data-f]"); if (f) { W.f = f.dataset.f; render(); return; }
    const cu = e.target.closest("[data-cu]"); if (cu) { window.openCustInsight && window.openCustInsight(cu.dataset.cu); return; }
    const row = e.target.closest("[data-cn]"); if (!row) return;
    const cn = row.dataset.cn, x = W.d.items.find(i => i.customer_number === cn);
    if (e.target.closest("[data-offer]")) { window.saljNewOffer && window.saljNewOffer(e.target.closest("[data-offer]").dataset.offer, cn); return; }
    const done = e.target.closest("[data-done]"), snooze = e.target.closest("[data-snooze]");
    if (done && window.psAct) {   // säljkontakt med utfall + anteckning (döljer kunden till uppföljningsdagen)
      const r = await window.psAct.open({ customer_number: cn, customer: x.customer, source: "arbetslista" });
      if (!r) return;
      row.style.transition = "opacity .4s"; row.style.opacity = 0; setTimeout(() => { W.d.items = W.d.items.filter(i => i.customer_number !== cn); W.d.hidden++; render(); }, 400);
      toast(`${r.outcome_sv} – sparat. Kunden visas igen ${r.hidden_until}.`); return;
    }
    if (done || snooze) {
      const note = done ? (prompt(`Kort anteckning om kontakten med ${x.customer} (valfritt):`, "") ?? null) : "";
      if (note === null) return;
      try { await api("/api/arbetslista/markera", { method: "POST", body: { customer_number: cn, action: done ? "done" : "snooze", days: done ? 7 : 3, note, seller: x.seller } });
        row.style.transition = "opacity .4s"; row.style.opacity = 0; setTimeout(() => { W.d.items = W.d.items.filter(i => i.customer_number !== cn); W.d.hidden++; render(); }, 400);
        toast(done ? "Markerad som kontaktad – visas igen om 7 dagar om signalen finns kvar" : "Uppskjuten 3 dagar"); }
      catch (err) { toast(err.message, true); }
    }
  });
})();
