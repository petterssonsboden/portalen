// Säljinsikter: analys av Fortnox-ordrarna (slutat köpa, minskar, dags att beställa, merförsäljning) + AI-sammanfattning
(function () {
  const I = { d: null, trend: "q" };
  const kr0 = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const nq = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 1 });
  const kr = v => kr0.format(v || 0) + " kr";
  const cl = (cn, name) => `<button type="button" class="cl" data-cu="${esc(cn)}">${esc(name)}</button>`;
  // enkel markdown → html (rubriker, fetstil, listor, stycken)
  function md(t) {
    const lines = esc(t).split("\n"); let out = "", list = null;
    const inline = s => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*])\*([^*]+)\*/g, "$1<i>$2</i>");
    const close = () => { if (list) { out += `</${list}>`; list = null; } };
    for (const l of lines) {
      let m;
      if ((m = /^\s*#{1,4}\s+(.*)/.exec(l))) { close(); out += `<h3>${inline(m[1])}</h3>`; }
      else if ((m = /^\s*[-*•]\s+(.*)/.exec(l))) { if (list !== "ul") { close(); out += "<ul>"; list = "ul"; } out += `<li>${inline(m[1])}</li>`; }
      else if ((m = /^\s*\d+[.)]\s+(.*)/.exec(l))) { if (list !== "ol") { close(); out += "<ol>"; list = "ol"; } out += `<li>${inline(m[1])}</li>`; }
      else if (!l.trim()) close();
      else { close(); out += `<p>${inline(l)}</p>`; }
    }
    close(); return out;
  }

  window.openInsights = async function () {
    $("#inBody").innerHTML = `<div class="empty">Analyserar ordrarna…</div>`;
    try { I.d = await api("/api/insikter"); } catch (e) { $("#inBody").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const d = I.d, st = d.stats;
    $("#inCust").innerHTML = `<option value="">Välj kund…</option>` + d.customers.map(c => `<option value="${esc(c.customer_number)}">${esc(c.customer)}</option>`).join("");
    const months = st.from ? Math.round((new Date(st.today) - new Date(st.from)) / 2.63e9) : 0;
    $("#inSub").textContent = st.rows ? `Bygger på ${kr0.format(st.rows)} orderrader, ${st.customers} kunder och ${st.articles} artiklar från ${st.from} (${months} mån).` : "Inga ordrar hämtade från Fortnox än.";
    const warn = [];
    if (!st.rows) warn.push("Det finns inga ordrar att analysera. Hämta ordrar under Fortnox (behörigheten Order behövs).");
    else if (months < 12) warn.push(`Bara ${months} månaders orderhistorik – analysen blir bättre med minst ett år.` + (can("manage_users") ? ` <button type="button" class="linkbtn" data-set>Hämta äldre ordrar</button>` : ""));
    if (st.missing_price) warn.push(`${st.missing_price} äldre ordrar saknar kundens eget pris – de hämtas om från Fortnox vid nästa hämtning. Tills dess räknas de med standardpriset.`);
    if (st.pending_rows) warn.push(`${st.pending_rows} ordrar väntar på att deras rader hämtas från Fortnox – analysen uppdateras när de är klara.`);
    if (!d.settings.has_ai_key) warn.push(`AI-knapparna kräver en AI-nyckel (Claude eller Grok).` + (can("manage_users") ? ` <button type="button" class="linkbtn" data-set>Lägg in nyckel</button>` : " Be en administratör lägga in den."));
    $("#inWarn").classList.toggle("hidden", !warn.length); $("#inWarn").innerHTML = warn.join("<br>");
    // en rad per butik: alla produkter samlade
    const group = (list, val) => {
      const m = new Map();
      list.forEach(x => { const g = m.get(x.customer_number) || { customer_number: x.customer_number, customer: x.customer, items: [], value: 0 }; g.items.push(x); g.value += val(x) || 0; m.set(x.customer_number, g); });
      return [...m.values()].sort((a, b) => b.value - a.value);
    };
    const prods = (items, sub) => items.slice(0, 3).map(x => `<b>${esc(x.name)}</b>${sub ? ` <span class="muted small">${esc(sub(x))}</span>` : ""}`).join(", ") + (items.length > 3 ? ` <span class="muted small">+${items.length - 3} till</span>` : "");
    const tr = (s, i) => { const up = s.diff > 0; return `<tr><td class="muted small" style="width:1.6em">${i + 1}</td><td>${cl(s.customer_number, s.customer)}${s.lost ? `<span class="sub">har slutat beställa</span>` : ""}</td>
      <td class="num small nowrap">${kr(s.prev)} → ${kr(s.recent)}</td>
      <td class="num nowrap"><b style="color:${up ? "var(--ok, #2e7d32)" : "var(--out)"}">${up ? "+" : "−"}${kr(Math.abs(s.diff))}</b><span class="sub">${s.change_pct == null ? "ny" : (up ? "+" : "") + s.change_pct + " %"}</span></td></tr>`; };
    const TM = { q: ["90 d mot 90 d innan", "Senaste 90 dagarna mot de 90 dagarna innan (utan säsongsartiklar)"], ly: ["90 d mot förra året", "Senaste 90 dagarna mot samma 90 dagar förra året"],
                 m: ["Månad mot förra månaden", "Senaste 30 dagarna mot de 30 dagarna innan (utan säsongsartiklar)"], mly: ["Månad mot förra året", "Senaste 30 dagarna mot samma 30 dagar förra året"] };
    I.renderTrend = () => { const w = $("#inTrend"); if (w) w.innerHTML = trendCards(true); };
    const trendCards = inner => { if (!inner) return `<div id="inTrend" style="display:contents">${trendCards(true)}</div>`; const t = (d.trends || {})[I.trend] || { down: [], up: [] }, sw = `<div class="seg small" style="grid-template-columns:repeat(4,1fr);margin:8px 0 0">${Object.entries(TM).map(([k, v]) =>
        `<button type="button" class="${k === I.trend ? "on" : ""}" data-trend="${k}">${v[0]}</button>`).join("")}</div>`;
      const need = { ly: 455, mly: 395 }[I.trend], short = need && st.from && (new Date(st.today) - new Date(st.from)) / 864e5 < need;
      const warn = short ? `<div class="small" style="color:var(--out);margin-top:6px">⚠ Ordrarna börjar ${esc(st.from)} – det räcker inte hela vägen till förra årets period. Hämta längre historik under ⚙ Inställningar.</div>` : "";
      return card("📉 Trendar nedåt – topp 20", TM[I.trend][1] + ", störst tapp i kronor först." + warn + sw, t.down.map(tr), "Ingen butik minskar.") +
             card("📈 Trendar uppåt – topp 20", TM[I.trend][1] + ", störst ökning i kronor först." + warn + sw, t.up.map(tr), "Ingen butik ökar."); };
    const card = (title, lead, rows, empty) => `<div class="incard"><h3>${title}</h3><div class="lead">${lead}</div>${rows.length ? `<table>${rows.join("")}</table>` : `<div class="small muted">${empty}</div>`}</div>`;
    const cp = d.comp, cpc = (o, lbl) => `<div><b>${o.count} st</b><span>${lbl} · ~${kr(o.value)}</span></div>`;
    $("#inBody").innerHTML = `<div class="ingrid">
      ${cp ? `<div class="incard"><h3>💸 Kundersättningar</h3><div class="lead">Ordrar med artikeln Kundersättning. Värdet uppskattas med kundens vanliga pris.</div>
        <div class="kpis">${cpc(cp.month, "denna månad")}${cpc(cp.prev_month, "förra månaden")}${cpc(cp.year, "i år")}${cpc(cp.last_year_to_date, "förra året, samma tid")}</div>
        <button type="button" class="btn sm" data-comp>Visa och filtrera →</button></div>` : ""}
      ${card("🔻 Slutat köpa", "Kunder som köpte en produkt regelbundet men inte gjort det på länge – fortfarande aktiva kunder.",
        group(d.stopped, s => s.value_month).slice(0, 15).map(g => `<tr><td style="width:34%">${cl(g.customer_number, g.customer)}<span class="sub">${g.items.length} produkt${g.items.length > 1 ? "er" : ""}</span></td>
          <td class="small">${prods(g.items, x => "senast " + x.last.slice(5))}</td><td class="num small nowrap">~${kr(g.value)}/mån</td></tr>`), "Inget att visa.")}
      ${card("🎄 Säsong – köpte förra året vid den här tiden", "Kunder som köpte produkten för ett år sedan (±några veckor) men inte i år än.",
        group(d.seasonal, s => s.ly_value).slice(0, 15).map(g => `<tr><td style="width:34%">${cl(g.customer_number, g.customer)}<span class="sub">förra året ${esc(g.items[0].ly_dates[0])}</span></td>
          <td class="small">${prods(g.items, x => nq.format(x.ly_qty) + " st")}</td><td class="num small nowrap">${kr(g.value)}</td></tr>`), "Inga säsongsköp att påminna om just nu.")}
      ${card("🛒 Merförsäljning", "Produkter som liknande kunder köper men inte den här kunden.",
        d.cross_top.slice(0, 15).map(s => `<tr><td style="width:34%">${cl(s.customer_number, s.customer)}<span class="sub">${(s.names || [s.name]).length + (s.more > 3 ? s.more - 3 : 0)} förslag</span></td>
          <td class="small">${(s.names || [s.name]).map(n => `<b>${esc(n)}</b>`).join(", ")}${s.more > 3 ? ` <span class="muted">+${s.more - 3} till</span>` : ""}</td></tr>`), "Behöver fler kunder och ordrar.")}
      ${card("📅 Dags att beställa", "Kunder som enligt sitt eget mönster borde beställa nu – bra läge att höra av sig.",
        d.due.slice(0, 12).map(s => `<tr><td>${cl(s.customer_number, s.customer)}<span class="sub">brukar beställa var ${s.interval}:e dag</span></td>
          <td class="small">senast ${esc(s.last)}<span class="sub">${s.days} dagar sedan</span></td><td class="num small">${kr(s.year_value)}/år</td></tr>`), "Ingen just nu.")}
      ${trendCards()}
      ${card("⚠ Har slutat beställa", "Kunder som brukade beställa regelbundet men inte gjort det på länge.",
        d.lost.slice(0, 12).map(s => `<tr><td>${cl(s.customer_number, s.customer)}<span class="sub">brukade var ${s.interval}:e dag</span></td>
          <td class="small">senast ${esc(s.last)}<span class="sub">${s.days} dagar sedan</span></td><td class="num small">${kr(s.year_value)} senaste året</td></tr>`), "Inga.")}
    </div>
    <div class="incard" id="inBt" style="margin-top:14px"><h3>🎯 Stämmer flaggorna?</h3>
      <div class="lead">Analysen körs som den hade sett ut för några månader sedan och jämförs med vad kunderna sedan faktiskt gjorde. Tar en stund – räknas bara när du trycker.</div>
      <button type="button" class="btn sm" data-bt>Visa träffsäkerhet</button></div>`;
  };
  // Träffsäkerhet (te-backtest del 2): hur ofta Slutat köpa / Har slutat beställa / Minskar har stämt i efterhand
  const BTN = { stopped: ["🔻 Slutat köpa", "köpte inte produkten igen"], lost: ["⚠ Har slutat beställa", "beställde inget alls"], declining: ["📉 Minskar", "låg kvar under 70 %"] };
  async function loadBt() {
    const B = $("#inBt"); if (!B) return;
    B.querySelector("[data-bt]")?.setAttribute("disabled", "");
    B.insertAdjacentHTML("beforeend", `<div class="small muted" data-btwait>Räknar…</div>`);
    let r; try { r = await api("/api/insikter/traffsakerhet"); } catch (e) { B.querySelector("[data-btwait]").textContent = e.message; B.querySelector("[data-bt]")?.removeAttribute("disabled"); return; }
    const pc = v => v == null ? "–" : v + " %";
    const head = `<h3>🎯 Stämmer flaggorna?</h3><div class="lead">Säljinsikterna körda som de hade sett ut på mätdagen, jämförda med vad kunderna gjorde de följande ${r.horizon} dagarna.</div>`;
    if (!r.points.length) { B.innerHTML = head + `<div class="small muted">För kort orderhistorik: det behövs minst 180 dagar före den första mätdagen (${r.horizon} dagar sedan)${r.history_from ? " – historiken börjar " + esc(r.history_from) : ""}. Hämta äldre ordrar under Inställningar.</div>`; return; }
    const S = r.summary, L = r.latest;
    // bara fakta: hur många gånger vanligare det som flaggan förutsåg var bland de flaggade än i jämförelsegruppen
    const verdict = k => { const s = S[k]; if (s.pct == null || s.base_pct == null || s.flagged < 5) return `<span class="muted">för få flaggade för att säga något</span>`;
      if (!s.base_right) return s.right ? `stämde ${s.right} gånger, aldrig i jämförelsen` : `stämde aldrig`;
      const x = (s.right / s.flagged) / (s.base_right / s.base_n); return `<b>${x >= 10 ? Math.round(x) : x.toFixed(1).replace(".", ",")} gånger</b> så ofta som i jämförelsen`; };
    const wrap = t => `<div style="overflow-x:auto">${t}</div>`;
    const row = k => `<tr><td><b>${BTN[k][0]}</b><span class="sub">stämde = ${BTN[k][1]}</span></td><td class="num">${S[k].flagged}</td><td class="num">${S[k].right}</td>
      <td class="num"><b>${pc(S[k].pct)}</b></td><td class="num">${pc(S[k].base_pct)}<span class="sub">${S[k].base_n} st</span></td><td class="small">${verdict(k)}</td></tr>`;
    const ex = (k, cols) => { const l = (L && L[k]) || []; return `<details style="margin-top:6px"><summary class="small">${BTN[k][0]} – ${l.length} flaggade ${L ? esc(L.date) : ""} (${l.filter(x => x.right).length} stämde)</summary>
      ${l.length ? `<div style="overflow-x:auto"><table>${l.map(x => `<tr><td>${cl(x.customer_number, x.customer)}${cols(x)}<td class="small nowrap">${x.right ? `<span style="color:var(--ok,#2f9e5b)">✓ stämde</span>` : `<span style="color:var(--out)">✗ stämde inte</span>`}</td></tr>`).join("")}</table></div>` : `<div class="small muted">Inga.</div>`}</details>`; };
    B.innerHTML = head + wrap(`<table><tr class="small muted"><td>Flagga</td><td class="num">Flaggade</td><td class="num">Stämde</td><td class="num">Andel</td><td class="num">Jämförelse</td><td>Stämde bland flaggade</td></tr>${["stopped", "lost", "declining"].map(row).join("")}</table>`) + `
      <div class="small muted" style="margin:6px 0 10px">Jämförelse = andelen bland liknande kunder/produkter som <i>inte</i> flaggades. Ju större skillnad, desto mer säger flaggan. Summerat över ${r.points.length} mätdag${r.points.length > 1 ? "ar" : ""}.</div>
      ${wrap(`<table><tr class="small muted"><td>Mätdag</td>${["stopped", "lost", "declining"].map(k => `<td class="num">${BTN[k][0]}</td>`).join("")}</tr>
      ${r.points.map(p => `<tr><td class="nowrap">${esc(p.date)}<span class="sub">utfall t.o.m. ${esc(p.to)}</span></td>${["stopped", "lost", "declining"].map(k => `<td class="num">${p[k].right}/${p[k].flagged}<span class="sub">${p[k].flagged ? Math.round(100 * p[k].right / p[k].flagged) + " %" : "–"}</span></td>`).join("")}</tr>`).join("")}</table>`)}
      <div style="margin-top:10px" class="small"><b>Senaste mätdagen i detalj</b></div>
      ${ex("stopped", x => `<span class="sub">${esc(x.name)} · ~${kr(x.value_month)}/mån</span></td><td class="small">${x.next ? "köpte igen " + esc(x.next) : "köpte inte igen"}</td>`)}
      ${ex("lost", x => `<span class="sub">${kr(x.year_value)} året före</span></td><td class="small">${x.next ? "beställde igen " + esc(x.next) : "ingen order"}</td>`)}
      ${ex("declining", x => `<span class="sub">${kr(x.prev)} → ${kr(x.recent)}</span></td><td class="small">sedan ${kr(x.after)}</td>`)}
      <details style="margin-top:8px"><summary class="small">Så räknas träffsäkerheten</summary><ul class="small">${r.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul></details>`;
  }
  $("#inBody").addEventListener("click", e => {
    if (e.target.closest("[data-comp]")) { openComp(); return; }
    if (e.target.closest("[data-bt]")) { loadBt(); return; }
    const t = e.target.closest("[data-trend]"); if (t) { I.trend = t.dataset.trend; I.renderTrend(); return; }
    const b = e.target.closest("[data-cu]"); if (b) openCust(b.dataset.cu);
  });
  $("#inWarn").addEventListener("click", e => { if (e.target.closest("[data-set]")) openSet(); });
  $("#inCust").onchange = e => { if (e.target.value) { openCust(e.target.value); e.target.value = ""; } };

  async function openCust(cn) {
    $("#cuTitle").textContent = "Laddar…"; $("#cuSub").textContent = ""; $("#cuBody").innerHTML = ""; $("#dlgCust").showModal();
    let c; try { c = await api("/api/insikter/kund/" + encodeURIComponent(cn)); } catch (e) { $("#cuBody").textContent = e.message; return; }
    $("#cuTitle").textContent = c.customer;
    $("#cuSub").textContent = [c.customer_number && "Kundnr " + c.customer_number, c.price_list && "Prislista " + c.price_list, c.city, c.email, c.phone].filter(Boolean).join(" · ");
    const adm = can("manage_users");
    const max = Math.max(1, ...c.months.map(m => m.v));
    const chg = c.prev ? Math.round((c.recent - c.prev) / c.prev * 100) : null;
    $("#cuBody").innerHTML = `
      <div class="kv" style="max-width:520px"><span>Senaste 12 månaderna</span><span class="num"><b>${kr(c.year_value)}</b></span>
        <span>Senaste 90 dagarna</span><span class="num">${kr(c.recent)}${chg != null ? ` <span style="color:${chg < 0 ? "var(--out)" : "var(--ok,#2f9e5b)"}">(${chg > 0 ? "+" : ""}${chg} %)</span>` : ""}</span>
        <span>Senaste order</span><span class="num">${esc(c.last || "–")}${c.interval ? ` · brukar var ${c.interval}:e dag` : ""}</span></div>
      <div class="incard" style="margin:10px 0"><h3>📞 Säljkontakter</h3><div id="cuAct"></div></div>
      <div class="small muted" style="margin-top:10px">Försäljning per månad, 24 månader</div>
      <div class="bars">${c.months.map((m, i) => `<i class="${i < 12 ? "ly" : ""}" style="height:${m.v / max * 100}%" title="${esc(m.m)}: ${kr(m.v)}"></i>`).join("")}</div>
      <div class="small muted" style="display:flex;justify-content:space-between"><span>${esc(c.months[0].m)}</span><span>${esc(c.months[c.months.length - 1].m)}</span></div>
      <div style="margin:14px 0;display:flex;gap:8px;flex-wrap:wrap"><button type="button" class="btn primary" id="cuAi" ${I.d && I.d.settings.has_ai_key ? "" : 'disabled title="Lägg in en AI-nyckel under Inställningar"'}>✨ AI-analys av kunden</button>
        ${adm ? `<button type="button" class="btn" data-hide="customer" data-id="${esc(c.customer_number)}" title="Kunden tas bort ur alla listor och analyser i Säljinsikter">🚫 Dölj kunden i insikter</button>` : ""}</div>
      <div class="aibox hidden" id="cuAiBox"></div>
      <div class="ingrid">
        <div class="incard"><h3>🛒 Förslag – köps av liknande kunder</h3>${c.suggest.length ? `<table>${c.suggest.map(s => `<tr><td><b>${esc(s.name)}</b><span class="sub">${esc(s.article)} · köps av ${s.buyers} kunder${s.because.length ? " som också köper " + esc(s.because.join(", ")) : ""}</span></td>
          <td class="num"><button type="button" class="btn sm" data-offer="${esc(s.article)}">Erbjud</button></td></tr>`).join("")}</table>` : `<div class="small muted">Inga förslag.</div>`}</div>
        ${c.seasonal.length ? `<div class="incard"><h3>🎄 Köpte förra året vid den här tiden</h3><table>${c.seasonal.map(s => `<tr><td><b>${esc(s.name)}</b><span class="sub">${esc(s.ly_dates.join(", "))} · ${nq.format(s.ly_qty)} st</span></td>
          <td class="num"><button type="button" class="btn sm" data-offer="${esc(s.article)}">Erbjud</button></td></tr>`).join("")}</table></div>` : ""}
        <div class="incard"><h3>🔻 Slutat köpa</h3>${c.stopped.length ? `<table>${c.stopped.map(s => `<tr><td><b>${esc(s.name)}</b><span class="sub">senast ${esc(s.last)} · brukade var ${s.interval}:e dag (${s.times} ggr)</span></td>
          <td class="num small">~${kr(s.value_month)}/mån<br><button type="button" class="btn sm" data-offer="${esc(s.article)}">Erbjud</button></td></tr>`).join("")}</table>` : `<div class="small muted">Inget.</div>`}</div>
      </div>
      <div class="incard" style="margin-top:14px"><h3>Köper</h3><table><tr><td class="small muted">Produkt</td><td class="small muted num">Gånger</td><td class="small muted num">Antal</td><td class="small muted num">Värde</td><td class="small muted">Senast</td></tr>
        ${c.items.map(i => `<tr><td><b>${esc(i.name)}</b><span class="sub">${esc(i.article)}${i.season ? ` · 📅 säsong ${esc(i.season)}` : ""}</span></td><td class="num">${i.times}</td><td class="num">${nq.format(i.qty)}</td><td class="num">${kr(i.value)}</td><td class="small">${esc(i.last)}<span class="sub">${i.days} dagar sedan</span></td>${adm ? `<td class="num"><button type="button" class="btn sm" data-hide="article" data-id="${esc(i.family || i.article)}" data-name="${esc(i.name)}" title="Dölj artikeln i insikterna för alla kunder">🚫</button></td>` : ""}</tr>`).join("")}</table></div>`;
    if (window.psAct) window.psAct.box($("#cuAct"), { customer_number: c.customer_number, customer: c.customer, source: "kund" });
    $("#cuAi").onclick = async () => {
      const b = $("#cuAi"), box = $("#cuAiBox"); b.disabled = true; b.textContent = "AI analyserar…"; box.classList.remove("hidden"); box.innerHTML = "<i>Analyserar kundens köp…</i>";
      try { const r = await api("/api/insikter/ai", { method: "POST", body: { customer_number: c.customer_number } }); box.innerHTML = md(r.text) + `<div class="small muted" style="margin-top:8px">AI-förslag (${esc(r.model)}) – kontrollera innan du använder dem.</div>`; }
      catch (e) { box.innerHTML = `<span style="color:var(--out)">${esc(e.message)}</span>`; }
      finally { b.disabled = false; b.textContent = "✨ AI-analys av kunden"; }
    };
    $$("#cuBody [data-hide]").forEach(b => b.onclick = async () => {
      const cust = b.dataset.hide === "customer", nm = cust ? c.customer : `${b.dataset.name} (${b.dataset.id})`;
      if (!confirm(cust ? `Dölja ${nm} i Säljinsikter? Kunden syns inte i några listor eller analyser. Du kan visa den igen under ⚙ Inställningar.`
                        : `Dölja ${nm} i Säljinsikter för alla kunder? Du kan visa den igen under ⚙ Inställningar.`)) return;
      try { await api("/api/insikter/dolj", { method: "POST", body: { kind: b.dataset.hide, id: b.dataset.id, hide: true } }); }
      catch (e) { toast(e.message, true); return; }
      toast(cust ? "Kunden är dold i insikterna" : "Artikeln är dold i insikterna");
      if (cust) $("#dlgCust").close(); else openCust(c.customer_number);
      openInsights();
    });
    $$("#cuBody [data-offer]").forEach(b => b.onclick = () => { $("#dlgCust").close(); window.saljNewOffer && window.saljNewOffer(b.dataset.offer, c.customer_number); });
  }

  window.openCustInsight = cn => openCust(cn);
  $("#inAiPlan").onclick = async () => {
    if (!I.d || !I.d.settings.has_ai_key) { if (can("manage_users")) openSet(); else toast("Ingen AI-nyckel inlagd – be en administratör", true); return; }
    const b = $("#inAiPlan"), box = $("#inAi"); b.disabled = true; b.textContent = "AI analyserar…"; box.classList.remove("hidden"); box.innerHTML = "<i>Går igenom kunderna…</i>";
    try { const r = await api("/api/insikter/ai", { method: "POST", body: {} }); box.innerHTML = md(r.text) + `<div class="small muted" style="margin-top:8px">AI-förslag (${esc(r.model)}) – kontrollera innan du använder dem.</div>`; }
    catch (e) { box.innerHTML = `<span style="color:var(--out)">${esc(e.message)}</span>`; }
    finally { b.disabled = false; b.textContent = "✨ AI: veckans säljplan"; }
  };

  // ---- kundersättningar: allt från databasen, filtren ändrar bara urvalet
  const iso = d => d.toISOString().slice(0, 10);
  // dagens datum i svensk tid (toISOString ger UTC – efter midnatt blev "idag" annars gårdagen)
  const isoL = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  function cpPeriod() {
    const p = $("#cpPer").value, n = new Date(), y = n.getFullYear(), m = n.getMonth();
    const loc = (yy, mm, dd) => { const x = new Date(Date.UTC(yy, mm, dd)); return iso(x); };
    const r = { m: [loc(y, m, 1), isoL(n)], pm: [loc(y, m - 1, 1), loc(y, m, 0)], y: [loc(y, 0, 1), isoL(n)], ly: [loc(y - 1, 0, 1), loc(y - 1, 11, 31)],
                12: [loc(y - 1, m, n.getDate() + 1), isoL(n)], all: ["all", isoL(n)] }[p];
    if (r) { $("#cpFrom").value = r[0] === "all" ? "" : r[0]; $("#cpTo").value = r[1]; }
  }
  async function loadComp() {
    const qs = new URLSearchParams({ from: $("#cpPer").value === "all" ? "all" : $("#cpFrom").value, to: $("#cpTo").value, kund: $("#cpKund").value, art: $("#cpArt").value });
    $("#cpBody").innerHTML = `<div class="empty">Laddar…</div>`;
    let r; try { r = await api("/api/insikter/kundersattning?" + qs); } catch (e) { $("#cpBody").textContent = e.message; return; }
    const keep = (sel, opts, cur) => { if (sel.options.length <= 1) sel.innerHTML += opts; sel.value = cur; };
    keep($("#cpKund"), r.all_customers.map(c => `<option value="${esc(c.customer_number)}">${esc(c.customer)}</option>`).join(""), $("#cpKund").value);
    keep($("#cpArt"), r.all_articles.map(a => `<option value="${esc(a.article)}">${esc(a.name)} (${esc(a.article)})</option>`).join(""), $("#cpArt").value);
    const diff = r.count - r.ly_count, max = Math.max(1, ...r.months.map(m => m.count));
    const used = `<div class="small muted" style="margin:-4px 0 10px">Räknar ordrar med artikel ${r.articles_used.length ? r.articles_used.map(x => `<b>${esc(x.article)}</b>${x.name ? " " + esc(x.name) : ""}`).join(", ") : "<b>–</b> (ingen hittad)"}.
      ${can("manage_users") ? ` Artikelnummer: <input id="cpArtSet" type="text" value="${esc(r.setting || "")}" placeholder="t.ex. KUNDERS" style="width:120px;display:inline-block;padding:3px 8px"> <button type="button" class="btn sm" id="cpArtSave">Spara</button>` : ""}</div>`;
    const tbl = (head, rows, empty) => rows.length ? `<table><tr>${head.map((h, i) => `<td class="small muted ${i ? "num" : ""}">${h}</td>`).join("")}</tr>${rows.join("")}</table>` : `<div class="small muted">${empty}</div>`;
    $("#cpBody").innerHTML = used + `
      <div class="kpis"><div><b>${r.count} st</b><span>${esc(r.from)} – ${esc(r.to)}</span></div><div><b>~${kr(r.value)}</b><span>uppskattat värde</span></div>
        ${$("#cpPer").value !== "all" ? `<div><b style="color:${diff > 0 ? "var(--out)" : "var(--ok,#2f9e5b)"}">${diff > 0 ? "+" : ""}${diff} st</b><span>mot samma period förra året (${r.ly_count} st, ~${kr(r.ly_value)})</span></div>` : ""}</div>
      ${r.months.length > 1 ? `<div class="small muted">Antal per månad</div><div class="bars" style="height:90px">${r.months.map(m => `<i style="height:${m.count / max * 100}%" title="${esc(m.m)}: ${m.count} st, ~${kr(m.value)}"></i>`).join("")}</div>
        <div class="small muted" style="display:flex;justify-content:space-between;margin-bottom:12px"><span>${esc(r.months[0].m)}</span><span>${esc(r.months[r.months.length - 1].m)}</span></div>` : ""}
      <div class="ingrid">
        <div class="incard"><h3>Per år</h3>${tbl(["År", "Antal", "Värde"], r.years.map(y => `<tr><td><b>${esc(y.year)}</b></td><td class="num">${y.count}</td><td class="num">~${kr(y.value)}</td></tr>`), "Inga.")}</div>
        <div class="incard"><h3>Per kund</h3>${tbl(["Kund", "Antal", "Värde"], r.customers.map(c => `<tr><td>${cl(c.customer_number, c.customer)}</td><td class="num">${c.count}</td><td class="num">~${kr(c.value)}</td></tr>`), "Inga.")}</div>
        <div class="incard"><h3>Per produkt</h3>${tbl(["Produkt", "Gånger", "Antal", "Värde"], r.articles.map(a => `<tr><td><b>${esc(a.name)}</b><span class="sub">${esc(a.article)}</span></td><td class="num">${a.count}</td><td class="num">${nq.format(a.qty)}</td><td class="num">~${kr(a.value)}</td></tr>`), "Inga.")}</div>
      </div>
      <div class="incard" style="margin-top:14px"><h3>Ordrar</h3>${tbl(["Datum / order", "Kund", "Produkter", "Värde"], r.list.map(x => `<tr><td class="nowrap">${esc(x.date)}<span class="sub">order ${esc(x.doc)}</span></td><td>${cl(x.customer_number, x.customer)}</td>
        <td class="small">${x.items.map(i => `${nq.format(i.qty)} × ${esc(i.name)}`).join(", ") || "–"}${x.note ? `<span class="sub">${esc(x.note)}</span>` : ""}</td><td class="num">~${kr(x.value)}</td></tr>`), "Inga kundersättningar i perioden.")}</div>`;
  }
  $("#cpBody").addEventListener("click", async e => {
    if (!e.target.closest("#cpArtSave")) return;
    try { await api("/api/insikter/settings", { method: "PUT", body: { comp_articles: $("#cpArtSet").value } }); toast("Sparat"); loadComp(); openInsights(); } catch (err) { toast(err.message, true); }
  });
  function openComp() { $("#cpPer").value = "y"; cpPeriod(); $("#cpKund").value = ""; $("#cpArt").value = ""; $("#dlgComp").showModal(); loadComp(); }
  window.openComp = openComp;
  $("#cpPer").onchange = () => { if ($("#cpPer").value !== "c") cpPeriod(); loadComp(); };
  ["#cpFrom", "#cpTo"].forEach(id => $(id).onchange = () => { $("#cpPer").value = "c"; loadComp(); });
  ["#cpKund", "#cpArt"].forEach(id => $(id).onchange = loadComp);
  $("#cpBody").addEventListener("click", e => { const b = e.target.closest("[data-cu]"); if (b) openCust(b.dataset.cu); });

  // ---- säljare (korder): allt från databasen, filtren ändrar bara urvalet
  const SLC = ["#2f6fb0", "#d9822b", "#2f9e5b", "#9b59b6", "#c0392b", "#16a085", "#7f8c8d", "#b7950b"];
  function slPeriod() {
    const p = $("#slPer").value, n = new Date(), y = n.getFullYear(), m = n.getMonth(), loc = (yy, mm, dd) => iso(new Date(Date.UTC(yy, mm, dd)));
    const dow = (n.getDay() + 6) % 7;
    const r = { d: [isoL(n), isoL(n)], w: [loc(y, m, n.getDate() - dow), isoL(n)], m: [loc(y, m, 1), isoL(n)], pm: [loc(y, m - 1, 1), loc(y, m, 0)],
                y: [loc(y, 0, 1), isoL(n)], ly: [loc(y - 1, 0, 1), loc(y - 1, 11, 31)], 12: [loc(y - 1, m, n.getDate() + 1), isoL(n)], all: ["", isoL(n)] }[p];
    if (r) { $("#slFrom").value = r[0]; $("#slTo").value = r[1]; }
  }
  async function loadSellers() {
    const qs = new URLSearchParams({ from: $("#slPer").value === "all" ? "all" : $("#slFrom").value, to: $("#slTo").value, saljare: $("#slWho").value });
    $("#slBody").innerHTML = `<div class="empty">Laddar…</div>`;
    let r; try { r = await api("/api/insikter/saljare?" + qs); } catch (e) { $("#slBody").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const cur = $("#slWho").value;
    $("#slWho").innerHTML = `<option value="">Alla säljare</option>` + r.all_sellers.map(n => `<option>${esc(n)}</option>`).join(""); $("#slWho").value = cur;
    if ($("#slPer").value === "all") $("#slFrom").value = r.from;
    const warn = [];
    if (r.pending) warn.push(`${r.pending} korder saknar säljare än – Vår referens hämtas från Fortnox vid nästa hämtning.`);
    if (!r.total_all) warn.push(`Hittade inga korder bland ${r.orders_in_db} ordrar i databasen. ${r.articles.length ? `Letar efter artikel ${esc(r.articles.join(", "))}.` : "Ingen artikel med namn eller nummer som innehåller \"korder\" finns bland de hämtade artiklarna och orderraderna."}` +
      (can("manage_users") ? ` <span style="white-space:nowrap">Artikelnummer för korder: <input id="slArt" type="text" value="${esc(r.setting || "")}" placeholder="t.ex. 99" style="width:110px;display:inline-block;padding:4px 8px"> <button type="button" class="btn sm" id="slArtSave">Spara</button></span>` : ""));
    $("#slWarn").classList.toggle("hidden", !warn.length); $("#slWarn").innerHTML = warn.join("<br>");
    if ($("#slArtSave")) $("#slArtSave").onclick = async () => { try { await api("/api/insikter/settings", { method: "PUT", body: { korder_articles: $("#slArt").value } }); toast("Sparat"); loadSellers(); } catch (e) { toast(e.message, true); } };
    const col = {}; r.names.forEach((n, i) => col[n] = SLC[i % SLC.length]);
    const tot = b => r.names.reduce((a, n) => a + b.s[n].count, 0), max = Math.max(1, ...r.buckets.map(tot));
    const diff = r.count - r.ly_count;
    const lbl = k => r.by_day ? `${k.slice(8)}/${+k.slice(5, 7)}` : k;
    $("#slBody").innerHTML = `
      <div class="kpis"><div><b>${r.count} korder</b><span>${esc(r.from)} – ${esc(r.to)}</span></div><div><b>${kr(r.value)}</b><span>försäljningsvärde</span></div>
        <div><b>${kr(r.count ? r.value / r.count : 0)}</b><span>snitt per order</span></div><div><b>${nq.format(r.count / r.workdays)}</b><span>per arbetsdag (${r.workdays} dagar)</span></div>
        ${$("#slPer").value !== "all" ? `<div><b style="color:${diff < 0 ? "var(--out)" : "var(--ok,#2f9e5b)"}">${diff > 0 ? "+" : ""}${diff} st</b><span>mot samma period förra året (${r.ly_count} st, ${kr(r.ly_value)})</span></div>` : ""}</div>
      <div class="incard"><h3>Per säljare</h3>${r.sellers.length ? `<table><tr><td class="small muted">Säljare</td><td class="small muted num">Korder</td><td class="small muted num">Per arbetsdag</td><td class="small muted num">Per aktiv dag</td><td class="small muted num">Försäljningsvärde</td><td class="small muted num">Snitt/order</td><td class="small muted num">Kunder</td></tr>
        ${r.sellers.map(v => `<tr><td><span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${col[v.seller]};margin-right:6px"></span><b>${esc(v.seller)}</b></td><td class="num"><b>${v.count}</b></td><td class="num">${nq.format(v.per_workday)}</td>
          <td class="num">${nq.format(v.per_day)}<span class="sub">${v.days} dagar</span></td><td class="num"><b>${kr(v.value)}</b></td><td class="num">${kr(v.avg)}</td><td class="num">${v.customers}</td></tr>`).join("")}</table>` : `<div class="small muted">Inga korder i perioden.</div>`}</div>
      ${r.buckets.length > 1 ? `<div class="incard" style="margin-top:14px"><h3>Korder per ${r.by_day ? "dag" : "månad"}</h3>
        <div class="sbars">${r.buckets.map(b => `<div title="${esc(b.k)}: ${tot(b)} korder"><span class="stack">${r.names.map(n => b.s[n].count ? `<i style="height:${b.s[n].count / max * 100}%;background:${col[n]}" title="${esc(n)}: ${b.s[n].count} st, ${kr(b.s[n].value)}"></i>` : "").join("")}</span><small>${esc(lbl(b.k))}</small></div>`).join("")}</div>
        <table style="margin-top:10px"><tr><td class="small muted">${r.by_day ? "Dag" : "Månad"}</td>${r.names.map(n => `<td class="small muted num">${esc(n)}</td>`).join("")}<td class="small muted num">Totalt</td></tr>
          ${r.buckets.slice().reverse().filter(b => tot(b)).map(b => `<tr><td class="nowrap">${esc(b.k)}</td>${r.names.map(n => `<td class="num">${b.s[n].count ? `${b.s[n].count}<span class="sub">${kr(b.s[n].value)}</span>` : `<span class="muted">–</span>`}</td>`).join("")}
            <td class="num"><b>${tot(b)}</b><span class="sub">${kr(r.names.reduce((a, n) => a + b.s[n].value, 0))}</span></td></tr>`).join("")}</table></div>` : ""}
      <div class="incard" style="margin-top:14px"><h3>Korder</h3>${r.list.length ? `<table><tr><td class="small muted">Datum / order</td><td class="small muted">Säljare</td><td class="small muted">Kund</td><td class="small muted num">Värde</td></tr>
        ${r.list.map(x => `<tr><td class="nowrap">${esc(x.date)}<span class="sub">order ${esc(x.doc)}</span></td><td>${esc(x.seller || (x.seller === "" ? "(ingen referens)" : "(hämtas…)"))}</td><td>${cl(x.customer_number, x.customer)}</td><td class="num">${kr(x.value)}<span class="sub">${x.rows} rader</span></td></tr>`).join("")}</table>` : `<div class="small muted">Inga.</div>`}</div>`;
  }
  // trend per säljare – samma jämförelser som trenderna för kunder
  const ST = { mode: "q", basis: "all", attr: "owner", d: null };
  const STM = { q: ["90 d mot 90 d innan", "Senaste 90 dagarna mot de 90 dagarna innan"], ly: ["90 d mot förra året", "Senaste 90 dagarna mot samma 90 dagar förra året"],
                m: ["Månad mot förra månaden", "Senaste 30 dagarna mot de 30 dagarna innan"], mly: ["Månad mot förra året", "Senaste 30 dagarna mot samma 30 dagar förra året"] };
  async function loadSellerTrend() {
    try { ST.d = await api("/api/insikter/saljartrend?basis=" + ST.basis + "&attr=" + ST.attr); } catch (e) { $("#slTrend").innerHTML = `<div class="small muted">${esc(e.message)}</div>`; return; }
    drawSellerTrend();
  }
  function drawSellerTrend() {
    const d = ST.d, lst = (d && d.trends[ST.mode]) || [];
    const seg = (items, cur, attr) => `<div class="seg small" style="grid-template-columns:repeat(${items.length},1fr);margin:0">${items.map(([k, v]) => `<button type="button" class="${k === cur ? "on" : ""}" ${attr}="${k}">${v}</button>`).join("")}</div>`;
    const max = Math.max(1, ...lst.map(x => Math.max(x.recent, x.prev)));
    $("#slTrend").innerHTML = `<div class="incard"><h3>📈 Trend per säljare</h3><div class="lead">${esc(STM[ST.mode][1])}. Försäljningsvärde exkl. moms per ${ST.attr === "owner" ? "ansvarig säljare (kundfördelningen; kunder utan ansvarig räknas på Vår referens)" : "Vår referens på ordern (den som registrerade)"}${ST.basis === "korder" ? ", bara korder" : ", alla ordrar"}.</div>
      <div style="display:grid;grid-template-columns:3fr 1.2fr 1.4fr;gap:10px;margin-bottom:10px">${seg(Object.entries(STM).map(([k, v]) => [k, v[0]]), ST.mode, "data-stm")}${seg([["all", "Alla ordrar"], ["korder", "Bara korder"]], ST.basis, "data-stb")}${seg([["owner", "Ansvarig säljare"], ["ref", "Vår referens"]], ST.attr, "data-sta")}</div>
      ${lst.length ? `<table>${lst.map(x => { const up = x.diff >= 0; return `<tr><td style="width:22%"><b>${esc(x.seller)}</b><span class="sub">${x.orders_prev} → ${x.orders} ordrar</span></td>
        <td style="width:38%"><div style="display:grid;gap:3px"><span style="display:block;height:7px;border-radius:3px;background:var(--line);width:${x.prev / max * 100}%" title="Före: ${kr(x.prev)}"></span><span style="display:block;height:7px;border-radius:3px;background:${up ? "var(--ok,#2f9e5b)" : "var(--out)"};width:${x.recent / max * 100}%" title="Nu: ${kr(x.recent)}"></span></div></td>
        <td class="num small nowrap">${kr(x.prev)} → ${kr(x.recent)}</td>
        <td class="num nowrap"><b style="color:${up ? "var(--ok,#2f9e5b)" : "var(--out)"}">${up ? "+" : "−"}${kr(Math.abs(x.diff))}</b><span class="sub">${x.change_pct == null ? "ny" : (up ? "+" : "") + x.change_pct + " %"}</span></td></tr>`; }).join("")}</table>`
        : `<div class="small muted">Ingen försäljning i perioderna.</div>`}
      ${d && d.pending ? `<div class="small muted" style="margin-top:6px">${d.pending} ordrar saknar säljare än – de räknas som "(hämtas…)" tills Vår referens hämtats.</div>` : ""}</div>`;
  }
  $("#slTrend").addEventListener("click", e => {
    const m = e.target.closest("[data-stm]"), b = e.target.closest("[data-stb]");
    if (m) { ST.mode = m.dataset.stm; drawSellerTrend(); }
    if (b && b.dataset.stb !== ST.basis) { ST.basis = b.dataset.stb; loadSellerTrend(); }
    const at = e.target.closest("[data-sta]"); if (at && at.dataset.sta !== ST.attr) { ST.attr = at.dataset.sta; loadSellerTrend(); }
  });
  // ---- analys per säljare: vilka kunder/artiklar de tappar, ringlista och AI-coachning
  const SA = { who: "" };
  async function loadSellerAna() {
    let all; try { all = await api("/api/insikter/saljaranalys"); } catch (e) { $("#slAna").innerHTML = ""; return; }
    const ch = (a, b) => { const d = a - b, up = d >= 0; return b ? `<span style="color:${up ? "var(--ok,#2f9e5b)" : "var(--out)"}">${up ? "+" : "−"}${kr(Math.abs(d))}</span><span class="sub">${up ? "+" : ""}${Math.round(d / b * 100)} %</span>` : "–"; };
    const sel = all.sellers.filter(x => x.seller !== "(ingen säljare)");
    if (!SA.who && sel.length) SA.who = sel[0].seller;
    $("#slAna").innerHTML = `<div class="incard"><h3>🧭 Säljarnas kundstock</h3><div class="lead">Varje kund hör till sin ansvariga säljare enligt kundfördelningen (Sälj → Kunder). Kunder utan ansvarig räknas tills vidare till den Vår referens som står på flest av kundens ordrar. Klicka på en säljare för detaljer.</div>
      <table><tr><td class="small muted">Säljare</td><td class="small muted num">Kunder</td><td class="small muted num">12 mån</td><td class="small muted num">90 d mot 90 d innan</td><td class="small muted num">90 d mot förra året</td><td class="small muted num">Minskar</td><td class="small muted num">Slutat beställa</td><td class="small muted num">Slutat köpa artiklar</td><td class="small muted num">Merförsäljning</td></tr>
      ${all.sellers.map(x => `<tr class="${x.seller === SA.who ? "on" : ""}" style="${x.seller === SA.who ? "background:var(--line2)" : ""}"><td><button type="button" class="cl" data-sa="${esc(x.seller)}"><b>${esc(x.seller)}</b></button></td><td class="num">${x.customers}</td><td class="num">${kr(x.year)}</td>
        <td class="num">${ch(x.recent, x.prev)}</td><td class="num">${ch(x.ly_recent, x.ly)}</td><td class="num">${x.declining} kunder</td><td class="num">${x.lost}<span class="sub">${kr(x.lost_value)}/år</span></td>
        <td class="num">${x.stopped_items}<span class="sub">~${kr(x.stopped_value)}/mån</span></td><td class="num">${x.cross} kunder</td></tr>`).join("")}</table></div>
      <div id="slAnaDet" style="margin-top:14px"></div>`;
    if (SA.who) loadSellerDet();
  }
  async function loadSellerDet() {
    $("#slAnaDet").innerHTML = `<div class="empty">Analyserar ${esc(SA.who)}…</div>`;
    let r; try { r = await api("/api/insikter/saljaranalys?saljare=" + encodeURIComponent(SA.who)); } catch (e) { $("#slAnaDet").textContent = e.message; return; }
    const neg = v => `<b style="color:var(--out)">−${kr(Math.abs(v))}</b>`, pos = v => `<b style="color:var(--ok,#2f9e5b)">+${kr(v)}</b>`;
    const card = (t, lead, rows, empty) => `<div class="incard"><h3>${t}</h3><div class="lead">${lead}</div>${rows.length ? `<table>${rows.join("")}</table>` : `<div class="small muted">${empty}</div>`}</div>`;
    const offer = cu => [...cu.stopped.slice(0, 3).map(x => `<span title="Slutat köpa – senast ${esc(x.last)}">↩ ${esc(x.name)}</span>`), ...cu.cross.slice(0, 3).map(x => `<span title="Köps av liknande kunder">＋ ${esc(x.name)}</span>`)].join(" · ");
    const ring = r.customers.filter(cu => cu.stopped.length || cu.cross.length || cu.diff < 0 || cu.lost)
      .sort((a, b) => (b.lost - a.lost) || (a.diff - b.diff)).slice(0, 40);
    $("#slAnaDet").innerHTML = `
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:10px"><h3 style="margin:0">${esc(SA.who)}</h3>
        <button type="button" class="btn primary sm" id="saAi" ${I.d && I.d.settings && !I.d.settings.has_ai_key ? 'disabled title="Lägg in en AI-nyckel under Säljinsikter → Inställningar"' : ""}>✨ AI: vad kan ${esc(SA.who)} göra bättre?</button></div>
      <div class="aibox hidden" id="saAiBox"></div>
      <div class="ingrid">
        ${card("📉 Tappar – 90 dagar mot 90 dagarna innan", "Kunder som köper mindre. Säsongsartiklar räknas inte.", r.losing.slice(0, 15).map(x => `<tr><td>${cl(x.customer_number, x.customer)}${x.stopped.length ? `<span class="sub">slutat köpa: ${esc(x.stopped.slice(0, 3).map(s => s.name).join(", "))}</span>` : ""}</td><td class="num small nowrap">${kr(x.prev)} → ${kr(x.recent)}</td><td class="num nowrap">${neg(x.diff)}</td></tr>`), "Ingen kund minskar.")}
        ${card("📅 Tappar mot förra året", "Senaste 90 dagarna mot samma 90 dagar förra året.", r.losing_ly.slice(0, 15).map(x => `<tr><td>${cl(x.customer_number, x.customer)}</td><td class="num small nowrap">${kr(x.ly)} → ${kr(x.ly_recent)}</td><td class="num nowrap">${neg(x.ly_diff)}</td></tr>`), "Ingen kund minskar mot förra året.")}
        ${card("⚠ Har slutat beställa", "Kunder som brukade beställa regelbundet.", r.lost.map(x => `<tr><td>${cl(x.customer_number, x.customer)}<span class="sub">senast ${esc(x.last || "–")}</span></td><td class="num">${kr(x.year)}/år</td></tr>`), "Inga.")}
        ${card("🔻 Artiklar kunderna slutat köpa", "Produkter säljarens kunder köpte regelbundet men slutat med.", r.stopped_articles.map(x => `<tr><td><b>${esc(x.name)}</b><span class="sub">${esc(x.customers.slice(0, 4).join(", "))}${x.customers.length > 4 ? ` +${x.customers.length - 4}` : ""}</span></td><td class="num">${x.customers.length} kunder</td><td class="num nowrap">~${kr(x.value_month)}/mån</td></tr>`), "Inga.")}
        ${card("🛒 Merförsäljning i kundstocken", "Produkter som liknande kunder köper men inte säljarens kunder.", r.cross.map(x => `<tr><td><b>${esc(x.name)}</b><span class="sub">${esc(x.customers.slice(0, 5).join(", "))}${x.customers.length > 5 ? ` +${x.customers.length - 5}` : ""}</span></td><td class="num">${x.customers.length} kunder</td></tr>`), "Inga förslag.")}
        ${card("📈 Ökar", "Kunder som köper mer – vad gör vi rätt där?", r.growing.slice(0, 10).map(x => `<tr><td>${cl(x.customer_number, x.customer)}</td><td class="num small nowrap">${kr(x.prev)} → ${kr(x.recent)}</td><td class="num nowrap">${pos(x.diff)}</td></tr>`), "Ingen kund ökar.")}
      </div>
      <div class="incard" style="margin-top:14px"><h3>📞 Ringlista – sälj mer på varje kund</h3><div class="lead">En rad per kund med vad som är värt att ta upp: ↩ produkter kunden slutat köpa (vinn tillbaka) och ＋ produkter liknande kunder köper (merförsäljning). Kunder som slutat beställa och som minskar mest står först.</div>
        ${ring.length ? `<table>${ring.map(cu => `<tr><td style="width:24%">${cl(cu.customer_number, cu.customer)}<span class="sub">${cu.lost ? "har slutat beställa" : cu.diff < 0 ? "minskar " + kr(Math.abs(cu.diff)) : kr(cu.year) + "/år"}</span></td><td class="small">${offer(cu) || "<span class='muted'>–</span>"}</td></tr>`).join("")}</table>` : `<div class="small muted">Inget att ta upp just nu.</div>`}</div>`;
  }
  $("#slAna").addEventListener("click", async e => {
    const s = e.target.closest("[data-sa]"); if (s) { SA.who = s.dataset.sa; loadSellerAna(); return; }
    const c = e.target.closest("[data-cu]"); if (c) { openCust(c.dataset.cu); return; }
    if (e.target.closest("#saAi")) {
      const b = $("#saAi"), box = $("#saAiBox"); b.disabled = true; b.textContent = "AI analyserar…"; box.classList.remove("hidden"); box.innerHTML = "<i>Går igenom kundstocken…</i>";
      try { const r = await api("/api/insikter/ai", { method: "POST", body: { seller: SA.who } }); box.innerHTML = md(r.text) + `<div class="small muted" style="margin-top:8px">AI-förslag (${esc(r.model)}) – kontrollera innan du använder dem.</div>`; }
      catch (err) { box.innerHTML = `<span style="color:var(--out)">${esc(err.message)}</span>`; }
      finally { b.disabled = false; b.textContent = `✨ AI: vad kan ${SA.who} göra bättre?`; }
    }
  });
  window.openSellers = () => { if (!$("#slTo").value) slPeriod(); loadSellers(); loadSellerTrend(); loadSellerAna(); };
  $("#slPer").onchange = () => { if ($("#slPer").value !== "c") slPeriod(); loadSellers(); };
  ["#slFrom", "#slTo"].forEach(id => $(id).onchange = () => { $("#slPer").value = "c"; loadSellers(); });
  $("#slWho").onchange = loadSellers;
  $("#slBody").addEventListener("click", e => { const b = e.target.closest("[data-cu]"); if (b) openCust(b.dataset.cu); });

  // ---- rabatter mot ordinarie pris
  function dsPeriod() {
    const p = $("#dsPer").value, n = new Date(), y = n.getFullYear(), m = n.getMonth(), loc = (yy, mm, dd) => iso(new Date(Date.UTC(yy, mm, dd)));
    const r = { m: [loc(y, m, 1), isoL(n)], pm: [loc(y, m - 1, 1), loc(y, m, 0)], y: [loc(y, 0, 1), isoL(n)], ly: [loc(y - 1, 0, 1), loc(y - 1, 11, 31)], 12: [loc(y - 1, m, n.getDate() + 1), isoL(n)] }[p];
    if (r) { $("#dsFrom").value = r[0]; $("#dsTo").value = r[1]; }
  }
  async function loadDiscounts() {
    const qs = new URLSearchParams({ from: $("#dsFrom").value, to: $("#dsTo").value, saljare: $("#dsWho").value, kund: $("#dsKund").value });
    $("#dsBody").innerHTML = `<div class="empty">Räknar…</div>`;
    let r; try { r = await api("/api/insikter/rabatter?" + qs); } catch (e) { $("#dsBody").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const fill = (sel, first, opts) => { const v = sel.value; sel.innerHTML = first + opts; sel.value = v; };
    fill($("#dsWho"), `<option value="">Alla säljare</option>`, r.all_sellers.map(n => `<option>${esc(n)}</option>`).join(""));
    fill($("#dsKund"), `<option value="">Alla kunder</option>`, r.all_customers.map(c => `<option value="${esc(c.customer_number)}">${esc(c.customer)}</option>`).join(""));
    const w = [];
    if (r.no_ref) w.push(`${r.no_ref} ordrar saknar säljare än – Vår referens hämtas från Fortnox vid nästa hämtningar.`);
    if (!r.has_lists) w.push(`Kundernas prislistor är inte hämtade från Fortnox än – tills dess räknas bara radrabatter, inte sänkta priser. Kryssa i behörigheten <b>Pris</b> under Fortnox → Anslutning (och i integrationen i Fortnox utvecklarportal), koppla om och hämta.`);
    else if (r.fallback) w.push(`${r.fallback} artiklar finns inte i kundens egen prislista – för dem räknas orderradens pris som ordinarie (bara radrabatter syns).`);
    if (r.no_std.length) w.push(`${r.no_std.length} artiklar saknar ordinarie pris i Fortnox och räknas inte: ${esc(r.no_std.slice(0, 12).join(", "))}${r.no_std.length > 12 ? " …" : ""}`);
    $("#dsWarn").classList.toggle("hidden", !w.length); $("#dsWarn").innerHTML = w.join("<br>");
    const pc = v => `${nq.format(v)} %`, dc = v => `<b style="color:${v > 0 ? "var(--out)" : "var(--ok,#2f9e5b)"}">${kr(v)}</b>`;
    const head = cols => `<tr>${cols.map((h, i) => `<td class="small muted ${i ? "num" : ""}">${h}</td>`).join("")}</tr>`;
    const max = Math.max(1, ...r.months.map(m => Math.abs(m.disc))), adm = can("manage_users");
    $("#dsBody").innerHTML = `
      <div class="kpis"><div><b>${kr(r.disc)}</b><span>rabatt ${esc(r.from)} – ${esc(r.to)}</span></div><div><b>${pc(r.pct)}</b><span>av ordinarie pris</span></div>
        <div><b>${kr(r.ord)}</b><span>värde enligt kundernas prislistor</span></div><div><b>${kr(r.paid)}</b><span>sålt för</span></div></div>
      ${r.months.length > 1 ? `<div class="incard"><h3>Rabatt per månad</h3><div class="bars" style="height:100px">${r.months.map(m => `<i style="height:${Math.abs(m.disc) / max * 100}%" title="${esc(m.key)}: ${kr(m.disc)} (${pc(m.pct)})"></i>`).join("")}</div>
        <div class="small muted" style="display:flex;justify-content:space-between"><span>${esc(r.months[0].key)}</span><span>${esc(r.months[r.months.length - 1].key)}</span></div></div>` : ""}
      <div class="ingrid" style="margin-top:14px">
        <div class="incard"><h3>Per säljare</h3><div class="lead">Säljaren = Vår referens på ordern.</div>${r.sellers.length ? `<table>${head(["Säljare", "Ordrar", "Ordinarie", "Rabatt", "%"])}
          ${r.sellers.map(x => `<tr><td><b>${esc(x.key)}</b></td><td class="num">${x.orders}</td><td class="num">${kr(x.ord)}</td><td class="num">${dc(x.disc)}</td><td class="num">${pc(x.pct)}</td></tr>`).join("")}</table>` : `<div class="small muted">Inga ordrar.</div>`}</div>
        <div class="incard"><h3>Per artikel</h3><div class="lead">Störst rabatt i kronor först.</div>${r.articles.length ? `<div style="max-height:460px;overflow:auto"><table>${head(["Artikel", "Ordinarie", "Rabatt", "%"])}
          ${r.articles.map(x => `<tr><td><button type="button" class="cl" data-dsart="${esc(x.key)}" data-name="${esc(x.name)}" title="Visa orderraderna bakom rabatten">${esc(x.name)}</button><span class="sub">${esc(x.key)}</span></td><td class="num">${kr(x.ord)}</td><td class="num">${dc(x.disc)}</td><td class="num">${pc(x.pct)}</td>${adm ? `<td class="num"><button type="button" class="btn sm" data-dshide="article" data-id="${esc(x.key)}" data-name="${esc(x.name)}" title="Ta bort artikeln ur all statistik">🚫</button></td>` : ""}</tr>`).join("")}</table></div>` : `<div class="small muted">Inga.</div>`}</div>
      </div>
      <div class="incard" style="margin-top:14px"><h3>Per kund</h3><div class="lead">Störst rabatt i kronor först. Negativ rabatt = kunden betalar mer än ordinarie pris.</div>${r.customers.length ? `<table>${head(["Kund", "Prislista", "Ordrar", "Ordinarie", "Sålt för", "Rabatt", "%"])}
        ${r.customers.map(x => `<tr><td>${cl(x.key, x.customer)}</td><td class="num">${esc(x.price_list || "–")}</td><td class="num">${x.orders}</td><td class="num">${kr(x.ord)}</td><td class="num">${kr(x.paid)}</td><td class="num">${dc(x.disc)}</td><td class="num">${pc(x.pct)}</td>${adm ? `<td class="num"><button type="button" class="btn sm" data-dshide="customer" data-id="${esc(x.key)}" data-name="${esc(x.customer)}" title="Dölj kunden i all statistik">🚫</button></td>` : ""}</tr>`).join("")}</table>` : `<div class="small muted">Inga.</div>`}</div>`;
  }
  async function openDsArt(art, name) {
    $("#daTitle").textContent = `${name} (${art})`; $("#daBody").innerHTML = `<div class="empty">Laddar…</div>`; $("#dlgDsArt").showModal();
    const qs = new URLSearchParams({ from: $("#dsFrom").value, to: $("#dsTo").value, saljare: $("#dsWho").value, kund: $("#dsKund").value, artikel: art });
    let r; try { r = await api("/api/insikter/rabatter?" + qs); } catch (e) { $("#daBody").textContent = e.message; return; }
    const rows = r.detail || [], src = { list: "kundens lista", row: "radpriset (finns ej i kundens lista)" };
    const n2 = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const sum = rows.reduce((a, x) => a + x.disc, 0);
    $("#daSub").textContent = `${r.from} – ${r.to} · ${rows.length} orderrader · rabatt totalt ${kr(sum)}`;
    $("#daBody").innerHTML = (!r.has_lists ? `<div class="warnbox">Kundernas prislistor är inte hämtade – tills dess räknas bara radrabatter (orderradens pris mot vad raden blev).</div>` : "") +
      (rows.length ? `<table class="smk" style="width:100%"><thead><tr><th>Datum / order</th><th>Kund</th><th>Säljare</th><th>Prislista</th><th class="num">Antal</th><th class="num">Ordinarie à</th><th class="num">Radpris à</th><th class="num">Blev à</th><th class="num">Rabatt</th></tr></thead><tbody>
        ${rows.map(x => `<tr><td class="nowrap">${esc(x.date)}<span class="sub">order ${esc(x.doc)}</span></td><td>${esc(x.customer)}</td><td>${esc(x.seller)}</td>
          <td>${esc(x.price_list)}<span class="sub">${esc(src[x.source] || x.source)}</span></td><td class="num">${nq.format(x.qty)}</td><td class="num">${n2.format(x.list_price)}</td>
          <td class="num">${x.row_price == null ? "–" : n2.format(x.row_price)}${x.vat_incl ? `<span class="sub">inkl. moms</span>` : ""}</td><td class="num">${x.unit_paid == null ? "–" : n2.format(x.unit_paid)}</td>
          <td class="num"><b style="color:${x.disc > 0.5 ? "var(--out)" : x.disc < -0.5 ? "var(--ok,#2f9e5b)" : "inherit"}">${kr(x.disc)}</b></td></tr>`).join("")}</tbody></table>
        <div class="small muted" style="margin-top:8px"><b>Ordinarie à</b> = pris enligt prislistan. <b>Radpris à</b> = priset på orderraden. <b>Blev à</b> = radens summa delat med antal (efter radrabatt). Skiljer sig Radpris och Blev har raden en radrabatt.</div>`
        : `<div class="small muted">Inga orderrader i perioden.</div>`);
  }
  window.openDiscounts = () => { if (!$("#dsTo").value) dsPeriod(); loadDiscounts(); };
  $("#dsPer").onchange = () => { if ($("#dsPer").value !== "c") dsPeriod(); loadDiscounts(); };
  ["#dsFrom", "#dsTo"].forEach(id => $(id).onchange = () => { $("#dsPer").value = "c"; loadDiscounts(); });
  ["#dsWho", "#dsKund"].forEach(id => $(id).onchange = loadDiscounts);
  $("#dsBody").addEventListener("click", async e => {
    const da = e.target.closest("[data-dsart]");
    if (da) { openDsArt(da.dataset.dsart, da.dataset.name); return; }
    const h = e.target.closest("[data-dshide]");
    if (h) {
      const cust = h.dataset.dshide === "customer";
      if (!confirm(`Ta bort ${h.dataset.name} (${h.dataset.id}) ur all statistik?\n\nDu kan visa ${cust ? "kunden" : "artikeln"} igen under Säljinsikter → Inställningar.`)) return;
      try { await api("/api/insikter/dolj", { method: "POST", body: { kind: h.dataset.dshide, id: h.dataset.id, hide: true } }); toast(`${h.dataset.name} räknas inte längre`); loadDiscounts(); }
      catch (err) { toast(err.message, true); }
      return;
    }
    const b = e.target.closest("[data-cu]"); if (b) openCust(b.dataset.cu);
  });

  function openSet() {
    const f = $("#isForm"), s = (I.d && I.d.settings) || {}; $("#isErr").textContent = "";
    f.history_from.value = s.history_from || (() => { const d = new Date(); d.setFullYear(d.getFullYear() - 2); return d.toISOString().slice(0, 10); })();
    f.ai_key.value = ""; f.model.value = s.model || ""; $("#isHas").textContent = (s.has_claude_key != null ? s.has_claude_key : s.has_ai_key) ? "(sparad)" : "";
    f.provider.value = s.provider || "anthropic"; f.xai_key.value = ""; f.xai_model.value = s.xai_model || ""; $("#isHasX").textContent = s.has_xai_key ? "(sparad)" : "";
    const ke = s.key_expires || {}; ["ai_key", "ai_xkey", "ai_okey"].forEach(k => { if (f[k + "_expires"]) f[k + "_expires"].value = ke[k] || ""; });
    $("#isExpWarn").innerHTML = (s.key_expiry || []).filter(x => x.level !== "ok").map(x => `<div style="color:${x.level === "soon" ? "#8a6a00" : "#b03030"}"><b>${x.level === "expired" ? x.name + " har gått ut" : x.name + " går ut om " + x.days_left + " dagar"}</b> (${x.expires})</div>`).join("");
    f.openai_key.value = ""; f.openai_model.value = s.openai_model || ""; $("#isHasO").textContent = s.has_openai_key ? "(sparad)" : "";
    const us = s.ai_usage || {}; f.ai_enabled.checked = us.enabled !== false; f.ai_daily_max_calls.value = us.limit != null ? us.limit : "";
    $("#isUsage").textContent = s.ai_usage ? `AI-anrop idag: ${us.calls}${us.limit ? " av högst " + us.limit : ""}${us.failed ? ` (${us.failed} misslyckade)` : ""} · tokens in ${us.in_tokens}, ut ${us.out_tokens}. Varje anrop loggas med leverantör, modell, funktion och svarstid – aldrig frågan eller svaret.` : "";
    const ru = s.rules || { variants: [], rules: [] };
    f.variants.value = (ru.variants || []).join(", ");
    f.ex_words.value = (ru.exclude_words || []).join(", "); f.ex_arts.value = (ru.exclude_articles || []).join(", "); f.ex_zero.checked = ru.exclude_zero !== false;
    I.rules = (ru.rules || []).map(r => ({ match: r.match, only: (r.only || []).join(", "), deny: (r.deny || []).join(", ") }));
    drawRules();
    I.hid = (s.hidden_customers || []).map(x => ({ ...x })); drawHidden();
    I.sea = (ru.seasons || []).map(x => ({ ...x })); drawSeasons();
    $("#dlgInSet").showModal();
  }
  const MON = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];
  function drawSeasons() {
    const sel = (k, v) => `<select data-k="${k}">${MON.map((m, i) => `<option value="${i + 1}" ${+v === i + 1 ? "selected" : ""}>${m}</option>`).join("")}</select>`;
    $("#isSeasons").innerHTML = I.sea.map((r, i) => `<tr data-i="${i}"><td><input type="text" data-k="article" value="${esc(r.article)}" placeholder="t.ex. 220" list="fxArtList"></td>
      <td>${sel("from", r.from)}</td><td>${sel("to", r.to)}</td><td><button type="button" class="rm" data-rm title="Ta bort">✕</button></td></tr>`).join("") || `<tr><td colspan="4" class="small muted">Inga säsongsartiklar.</td></tr>`;
  }
  $("#isSeasons").addEventListener("change", e => { const tr = e.target.closest("tr[data-i]"); if (tr && e.target.dataset.k) I.sea[+tr.dataset.i][e.target.dataset.k] = e.target.value; });
  $("#isSeasons").addEventListener("input", e => { const tr = e.target.closest("tr[data-i]"); if (tr && e.target.dataset.k) I.sea[+tr.dataset.i][e.target.dataset.k] = e.target.value; });
  $("#isSeasons").addEventListener("click", e => { const tr = e.target.closest("tr[data-i]"); if (tr && e.target.closest("[data-rm]")) { I.sea.splice(+tr.dataset.i, 1); drawSeasons(); } });
  $("#isAddSeason").onclick = () => { I.sea.push({ article: "", from: 3, to: 8 }); drawSeasons(); };
  function drawHidden() {
    $("#isHidden").innerHTML = I.hid.map((h, i) => `<span class="hidchip">${esc(h.customer)} <span class="muted small">${esc(h.customer_number)}</span><button type="button" data-unhide="${i}" title="Visa igen">✕</button></span>`).join("") || `<span class="small muted">Inga dolda kunder.</span>`;
    const on = new Set(I.hid.map(h => h.customer_number));
    $("#isHideSel").innerHTML = `<option value="">+ Dölj en kund…</option>` + ((I.d && I.d.customers) || []).filter(c => !on.has(c.customer_number)).map(c => `<option value="${esc(c.customer_number)}">${esc(c.customer)}</option>`).join("");
  }
  $("#isHidden").addEventListener("click", e => { const b = e.target.closest("[data-unhide]"); if (b) { I.hid.splice(+b.dataset.unhide, 1); drawHidden(); } });
  $("#isHideSel").onchange = e => { const c = ((I.d && I.d.customers) || []).find(x => x.customer_number === e.target.value); if (c) { I.hid.push({ ...c }); drawHidden(); } };
  function drawRules() {
    $("#isRules").innerHTML = I.rules.map((r, i) => `<tr data-i="${i}"><td><input type="text" data-k="match" value="${esc(r.match)}" placeholder="t.ex. willys"></td>
      <td><input type="text" data-k="only" value="${esc(r.only)}" placeholder="t.ex. 31"></td><td><input type="text" data-k="deny" value="${esc(r.deny)}" placeholder="t.ex. 31"></td>
      <td><button type="button" class="rm" data-rm title="Ta bort">✕</button></td></tr>`).join("") || `<tr><td colspan="4" class="small muted">Inga regler – alla kunder kan få alla artiklar föreslagna.</td></tr>`;
  }
  $("#isRules").addEventListener("input", e => { const tr = e.target.closest("tr[data-i]"); if (tr && e.target.dataset.k) I.rules[+tr.dataset.i][e.target.dataset.k] = e.target.value; });
  $("#isRules").addEventListener("click", e => { const tr = e.target.closest("tr[data-i]"); if (tr && e.target.closest("[data-rm]")) { I.rules.splice(+tr.dataset.i, 1); drawRules(); } });
  $("#isAddRule").onclick = () => { I.rules.push({ match: "", only: "", deny: "" }); drawRules(); };
  $("#inSetBtn").onclick = openSet;
  $("#isForm").addEventListener("submit", async e => {
    e.preventDefault(); const f = e.target, split = v => String(v || "").split(/[,;\s]+/).map(x => x.trim()).filter(Boolean);
    const body = { history_from: f.history_from.value, model: f.model.value.trim(),
      rules: { variants: split(f.variants.value), exclude_words: f.ex_words.value.split(",").map(x => x.trim()).filter(Boolean),
        exclude_articles: split(f.ex_arts.value), exclude_zero: f.ex_zero.checked, hidden_customers: (I.hid || []).map(h => h.customer_number),
        seasons: (I.sea || []).filter(r => String(r.article).trim()).map(r => ({ article: String(r.article).trim(), from: +r.from, to: +r.to })), rules: I.rules.filter(r => r.match.trim()).map(r => ({ match: r.match.trim(), only: split(r.only), deny: split(r.deny) })) } };
    if (f.ai_key.value.trim()) body.ai_key = f.ai_key.value.trim();
    body.provider = f.provider.value; body.xai_model = f.xai_model.value.trim();
    if (f.xai_key.value.trim()) body.xai_key = f.xai_key.value.trim();
    body.openai_model = f.openai_model.value.trim(); if (f.openai_key.value.trim()) body.openai_key = f.openai_key.value.trim();
    ["ai_key", "ai_xkey", "ai_okey"].forEach(k => { if (f[k + "_expires"]) body[k + "_expires"] = f[k + "_expires"].value; });
    body.ai_enabled = f.ai_enabled.checked; body.ai_daily_max_calls = f.ai_daily_max_calls.value.trim();
    try { await api("/api/insikter/settings", { method: "PUT", body }); $("#dlgInSet").close(); toast("Sparat"); window.openInsights(); }
    catch (err) { $("#isErr").textContent = err.message; }
  });
  $("#isClearX").onclick = async () => { if (!confirm("Ta bort xAI-nyckeln?")) return; try { await api("/api/insikter/settings", { method: "PUT", body: { clear_xai_key: true } }); $("#isHasX").textContent = ""; toast("xAI-nyckeln är borttagen"); } catch (err) { toast(err.message, true); } };
  $("#isClearO").onclick = async () => { if (!confirm("Ta bort OpenAI-nyckeln?")) return; try { await api("/api/insikter/settings", { method: "PUT", body: { clear_openai_key: true } }); $("#isHasO").textContent = ""; toast("OpenAI-nyckeln är borttagen"); } catch (err) { toast(err.message, true); } };
  $("#isClear").onclick = async () => { if (!confirm("Ta bort AI-nyckeln?")) return; try { await api("/api/insikter/settings", { method: "PUT", body: { clear_ai_key: true } }); $("#isHas").textContent = ""; toast("Nyckeln togs bort"); window.openInsights(); } catch (e) { toast(e.message, true); } };
})();
