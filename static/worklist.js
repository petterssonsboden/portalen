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
      <div><b>${items.filter(x => x.score >= 70).length}</b><span>hög prioritet (≥ 70)</span></div>${d.hidden ? `<div><b>${d.hidden}</b><span>klara/uppskjutna (dolda)</span></div>` : ""}</div>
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
          <div class="wlact"><span class="small muted">Följ upp senast ${esc(x.follow_up)}</span><span class="grow"></span>
            ${x.offer[0] && x.offer[0].type !== "🗓" ? `<button type="button" class="btn sm" data-offer="${esc(x.offer[0].article)}">Skapa erbjudande</button>` : ""}
            <button type="button" class="btn sm" data-snooze>Skjut upp 3 dagar</button><button type="button" class="btn sm primary" data-done>✓ Kontaktad</button></div></div></div>`).join("")
      || `<div class="empty">Inget att göra just nu – inga kunder med signaler${W.seller ? " för " + esc(W.seller) : ""}.</div>`;
  }
  $("#wlSeller").onchange = e => { W.seller = e.target.value; window.openToday(); };
  $("#view-today").addEventListener("click", async e => {
    const f = e.target.closest("[data-f]"); if (f) { W.f = f.dataset.f; render(); return; }
    const cu = e.target.closest("[data-cu]"); if (cu) { window.openCustInsight && window.openCustInsight(cu.dataset.cu); return; }
    const row = e.target.closest("[data-cn]"); if (!row) return;
    const cn = row.dataset.cn, x = W.d.items.find(i => i.customer_number === cn);
    if (e.target.closest("[data-offer]")) { window.saljNewOffer && window.saljNewOffer(e.target.closest("[data-offer]").dataset.offer, cn); return; }
    const done = e.target.closest("[data-done]"), snooze = e.target.closest("[data-snooze]");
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
