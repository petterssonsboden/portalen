// Säljkontakter (crm-activities): registrera samtal/besök/mejl med utfall + anteckning, kopplat till varningarna.
// Används från arbetslistan (Sälj → Idag), kundsidan i Säljinsikter och ringlistan. Allt via /api/aktiviteter.
(function () {
  if (window.psAct) return;
  const E = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const H = { "X-Requested-With": "lagerapp", "Content-Type": "application/json" };
  async function call(m, u, b) {
    const r = await fetch(u, { method: m, headers: H, credentials: "same-origin", body: b ? JSON.stringify(b) : undefined });
    const d = await r.json().catch(() => ({}));
    if (r.status === 401) throw new Error("Inloggningen har gått ut – logga in igen.");
    if (!r.ok) throw new Error(d.error || "Fel " + r.status);
    return d;
  }
  const ICON = { lost: "⚠", due: "📅", declining: "📉", stopped: "🔻", seasonal: "🗓", cross: "🛒" };
  const css = document.createElement("style");
  css.textContent = `.pa{--pa-bg:var(--ps-card,var(--panel,#fff));--pa-tx:var(--ps-txt,var(--ink,#1f2421));--pa-mu:var(--ps-sec,var(--muted,#636a65));--pa-li:var(--ps-line,var(--line,#ddd9ce));--pa-in:var(--ps-in,var(--panel,#fff));--pa-ok:var(--ps-pos,var(--in,#2f7a4f));--pa-bad:var(--ps-neg,var(--out,#b4462f));--pa-neu:var(--ps-neu,var(--info,#3a5f8f))}
dialog.pa{border:1px solid var(--pa-li);border-radius:14px;padding:0;background:var(--pa-bg);color:var(--pa-tx);width:min(640px,calc(100vw - 24px));max-height:calc(100vh - 32px);box-shadow:0 12px 40px rgba(0,0,0,.3);font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
dialog.pa::backdrop{background:rgba(0,0,0,.45)}
.pa .pa-h{display:flex;gap:10px;align-items:flex-start;padding:16px 18px 6px}.pa .pa-h h3{margin:0;font-size:18px;flex:1}.pa .pa-x{background:none;border:0;color:var(--pa-mu);font-size:22px;cursor:pointer;line-height:1}
.pa .pa-b{padding:4px 18px 8px;overflow:auto;max-height:calc(100vh - 170px)}.pa .pa-f{display:flex;gap:8px;justify-content:flex-end;padding:10px 18px 16px;border-top:1px solid var(--pa-li)}
.pa .pa-l{font-size:12px;color:var(--pa-mu);margin:12px 0 4px;text-transform:uppercase;letter-spacing:.04em}
.pa .pa-chips{display:flex;flex-wrap:wrap;gap:6px}.pa .pa-chips button{border:1px solid var(--pa-li);background:transparent;color:var(--pa-tx);border-radius:99px;padding:6px 12px;font:inherit;cursor:pointer;min-height:34px}
.pa .pa-chips button.on{background:var(--pa-neu);border-color:var(--pa-neu);color:#fff}
.pa textarea,.pa input[type=date]{width:100%;box-sizing:border-box;background:var(--pa-in);color:var(--pa-tx);border:1px solid var(--pa-li);border-radius:8px;padding:8px 10px;font:inherit}
.pa .pa-btn{border:1px solid var(--pa-li);background:transparent;color:var(--pa-tx);border-radius:8px;padding:8px 14px;font:inherit;cursor:pointer}.pa .pa-btn.pri{background:var(--pa-ok);border-color:var(--pa-ok);color:#fff;font-weight:600}
.pa .pa-sig{margin:2px 0;font-size:13px}.pa .pa-mu{color:var(--pa-mu);font-size:12.5px}.pa .pa-err{color:var(--pa-bad);font-size:13px;min-height:18px}
.pa-hist{font-size:13px}.pa-hist .pa-it{border-top:1px solid var(--pa-li,var(--ps-line,var(--line,#ddd)));padding:7px 0;display:flex;gap:8px;align-items:flex-start}.pa-hist .pa-it>div{flex:1;min-width:0}
.pa-hist .pa-mu{color:var(--ps-sec,var(--muted,#636a65));font-size:12px}.pa-hist .pa-r{white-space:nowrap;font-size:12px}.pa-hist .ok{color:var(--ps-pos,var(--in,#2f7a4f))}.pa-hist .no{color:var(--ps-neg,var(--out,#b4462f))}.pa-hist .wait{color:var(--ps-sec,var(--muted,#636a65))}
.pa-hist .pa-del{background:none;border:0;color:var(--ps-sec,var(--muted,#888));cursor:pointer;font-size:13px}`;
  document.head.appendChild(css);

  // historiken (används i dialogen, på kundsidan och i ringlistan)
  function histHtml(d, max) {
    const l = (d.activities || []).slice(0, max || 999);
    if (!l.length) return `<div class="pa-hist"><div class="pa-mu" style="padding:6px 0">Inga säljkontakter registrerade än.</div></div>`;
    return `<div class="pa-hist">${l.map(a => `<div class="pa-it"><div><b>${E(a.outcome_sv)}</b> <span class="pa-mu">· ${E(a.kind_sv)} · ${E(a.at.slice(0, 16))} · ${E(a.user_name || "–")}</span>
        ${a.offered || a.reason_sv ? `<div>${a.offered ? `Erbjudet: ${E(a.offered)}` : ""}${a.offered && a.reason_sv ? " · " : ""}${a.reason_sv ? `Orsak: <b>${E(a.reason_sv)}</b>` : ""}</div>` : ""}
        ${a.note ? `<div>${E(a.note)}</div>` : ""}${a.next_step || a.owner ? `<div class="pa-mu">${a.next_step ? `Nästa steg: ${E(a.next_step)}` : ""}${a.next_step && a.owner ? " · " : ""}${a.owner ? `Ansvarig: ${E(a.owner)}` : ""}</div>` : ""}${a.signals.length ? `<div class="pa-mu">Varning då: ${a.signals.map(s => (ICON[s.kind] || "") + " " + E(s.label)).join(", ")}</div>` : ""}${a.follow_up ? `<div class="pa-mu">Hör av dig igen ${E(a.follow_up)}</div>` : ""}</div>
        <span class="pa-r ${a.result.state === "order" ? "ok" : a.result.state === "none" ? "no" : "wait"}" title="Räknas ur ordrarna: första order inom ${d.followup_days} dagar efter kontakten">${a.result.state === "order" ? "✓ " : a.result.state === "none" ? "✗ " : "… "}${E(a.result.text)}</span>
        ${(d.admin || (a.user_id === d.me && a.at.slice(0, 10) === new Date().toLocaleDateString("sv-SE"))) ? `<button type="button" class="pa-del" data-padel="${a.id}" title="Ta bort felregistrering">✕</button>` : ""}</div>`).join("")}${(d.activities || []).length > l.length ? `<div class="pa-mu" style="padding-top:6px">+${d.activities.length - l.length} äldre</div>` : ""}</div>`;
  }
  async function del(id) {
    if (!confirm("Ta bort den här registrerade kontakten?")) return false;
    await call("DELETE", "/api/aktiviteter/" + id); return true;
  }

  let dlg = null;
  function open(o) {
    return new Promise(async resolve => {
      if (!dlg) { dlg = document.createElement("dialog"); dlg.className = "pa"; document.body.appendChild(dlg); }
      dlg.innerHTML = `<div class="pa-h"><h3>Säljkontakt – ${E(o.customer || o.customer_number)}</h3><button type="button" class="pa-x" data-pax aria-label="Stäng">×</button></div><div class="pa-b"><div class="pa-mu">Hämtar kunden…</div></div>`;
      if (!dlg.open) dlg.showModal();
      let d;
      try { d = await call("GET", "/api/aktiviteter/kund/" + encodeURIComponent(o.customer_number)); }
      catch (e) { dlg.querySelector(".pa-b").innerHTML = `<div class="pa-err">${E(e.message)}</div>`; dlg.querySelector("[data-pax]").onclick = () => { dlg.close(); resolve(null); }; return; }
      const st = { kind: "samtal", outcome: "", reason: "" };
      const sigs = d.signals || [];
      dlg.innerHTML = `<div class="pa-h"><h3>Säljkontakt – ${E(d.customer)}</h3><button type="button" class="pa-x" data-pax aria-label="Stäng">×</button></div>
        <div class="pa-b">
          ${sigs.length ? `<div class="pa-l">Varningar just nu</div>${sigs.map(s => `<div class="pa-sig">${ICON[s.kind] || ""} <b>${E(s.label)}:</b> ${E(s.why)}</div>`).join("")}` : `<div class="pa-mu">Inga varningar för kunden just nu.</div>`}
          <div class="pa-l">Kontakt</div><div class="pa-chips" data-g="kind">${Object.entries(d.kinds).map(([k, n]) => `<button type="button" data-v="${k}" class="${k === st.kind ? "on" : ""}">${E(n)}</button>`).join("")}</div>
          <div class="pa-l">Vad ledde det till? *</div><div class="pa-chips" data-g="outcome">${Object.entries(d.outcomes).map(([k, n]) => `<button type="button" data-v="${k}">${E(n)}</button>`).join("")}</div>
          <div class="pa-l">Erbjöd du något? (artikel eller kampanj)</div><input type="text" maxlength="200" data-offered placeholder="T.ex. 1007 Prinskorv, kampanj v.50" style="width:100%;box-sizing:border-box;background:var(--pa-in);color:var(--pa-tx);border:1px solid var(--pa-li);border-radius:8px;padding:8px 10px;font:inherit">
          <label style="display:flex;gap:8px;align-items:center;margin-top:8px;cursor:pointer"><input type="checkbox" data-listed> Kunden har listat artikeln (bekräftad listning)</label>
          ${(d.listings || []).length ? `<div class="pa-mu" style="margin-top:4px">Listningar hos kunden: ${(d.listings || []).map(x => E(x.article_number + " " + x.article + " – " + (x.state_sv || x.status_sv))).join(" · ")}</div>` : ""}
          <div data-reasonbox style="display:none"><div class="pa-l">Orsak till nej eller uppskjutet</div><div class="pa-chips" data-g="reason">${Object.entries(d.reasons || {}).map(([k, n]) => `<button type="button" data-v="${k}">${E(n)}</button>`).join("")}</div></div>
          <div class="pa-l">Anteckning</div><textarea rows="3" maxlength="1000" data-note placeholder="Kort, det som hjälper nästa säljare – inga telefonnummer eller e-postadresser"></textarea>
          <div class="pa-l">Nästa steg (valfritt)</div><input type="text" maxlength="300" data-next placeholder="T.ex. ring inköparen efter centrala listningen v.3" style="width:100%;box-sizing:border-box;background:var(--pa-in);color:var(--pa-tx);border:1px solid var(--pa-li);border-radius:8px;padding:8px 10px;font:inherit">
          <div class="pa-l">Ansvarig för uppföljningen</div><select data-owner style="width:100%;box-sizing:border-box;background:var(--pa-in);color:var(--pa-tx);border:1px solid var(--pa-li);border-radius:8px;padding:8px 10px;font:inherit"><option value="">–</option>${(d.sellers || []).map(n => `<option ${n === d.my_seller ? "selected" : ""}>${E(n)}</option>`).join("")}</select>
          <div class="pa-l">Hör av dig igen (valfritt)</div><input type="date" data-fu min="${new Date().toLocaleDateString("sv-SE")}">
          <div class="pa-mu" style="margin-top:4px">Kunden visas igen i arbetslistan den dagen (annars om 7 dagar, efter Inget svar imorgon). Om kunden beställer efteråt syns det automatiskt.</div>
          <div class="pa-err" data-err></div>
          <div class="pa-l">Tidigare kontakter</div><div data-hist>${histHtml(d, 8)}</div>
        </div>
        <div class="pa-f"><button type="button" class="pa-btn" data-pax>Avbryt</button><button type="button" class="pa-btn pri" data-save>Spara kontakt</button></div>`;
      dlg.onclick = async e => {
        if (e.target.closest("[data-pax]")) { dlg.close(); resolve(null); return; }
        const ch = e.target.closest(".pa-chips button");
        if (ch) { const g = ch.parentElement.dataset.g; st[g] = ch.dataset.v; ch.parentElement.querySelectorAll("button").forEach(b => b.classList.toggle("on", b === ch));
          if (g === "outcome") { const neg = (d.negative || []).includes(st.outcome); dlg.querySelector("[data-reasonbox]").style.display = neg ? "" : "none";
            if (!neg) { st.reason = ""; dlg.querySelectorAll('[data-g="reason"] button').forEach(b => b.classList.remove("on")); } }
          return; }
        const dl = e.target.closest("[data-padel]");
        if (dl) { try { if (await del(dl.dataset.padel)) { d = await call("GET", "/api/aktiviteter/kund/" + encodeURIComponent(o.customer_number)); dlg.querySelector("[data-hist]").innerHTML = histHtml(d, 8); } } catch (err) { dlg.querySelector("[data-err]").textContent = err.message; } return; }
        if (e.target.closest("[data-save]")) {
          if (!st.outcome) { dlg.querySelector("[data-err]").textContent = "Välj vad kontakten ledde till."; return; }
          const btn = e.target.closest("[data-save]"); btn.disabled = true;
          try {
            const r = await call("POST", "/api/aktiviteter", { customer_number: o.customer_number, customer: d.customer, kind: st.kind, outcome: st.outcome,
              note: dlg.querySelector("[data-note]").value, follow_up: dlg.querySelector("[data-fu]").value, signals: sigs.map(s => s.kind), source: o.source || "kund",
              offered: dlg.querySelector("[data-offered]").value, listed: dlg.querySelector("[data-listed]").checked, reason: st.reason, next_step: dlg.querySelector("[data-next]").value, owner: dlg.querySelector("[data-owner]").value });
            dlg.close(); resolve({ ...r, outcome: st.outcome, outcome_sv: d.outcomes[st.outcome] });
          } catch (err) { dlg.querySelector("[data-err]").textContent = err.message; btn.disabled = false; }
        }
      };
      dlg.oncancel = () => resolve(null);
    });
  }

  // ruta med varningar + senaste kontakter + knapp (kundsidan och ringlistan)
  async function box(el, o) {
    if (!el) return;
    el.innerHTML = `<div class="pa-hist"><div class="pa-mu">Hämtar säljkontakter…</div></div>`;
    let d; try { d = await call("GET", "/api/aktiviteter/kund/" + encodeURIComponent(o.customer_number)); } catch (e) { el.innerHTML = `<div class="pa-hist"><div class="pa-mu">${E(e.message)}</div></div>`; return; }
    const sigs = d.signals || [];
    const cs = d.cases || [];
    const caseHtml = `<div style="margin-bottom:6px">${cs.map(x => `<div style="font-size:13px;margin:2px 0">${x.food_safety ? "⚠️" : "📋"} <b>Öppet ärende:</b> <a href="/arenden?id=${x.id}" target="_blank">${E(x.kind_sv)} – ${E(x.reason_sv)}</a> · väntar på ${E(x.waiting_sv.toLowerCase())} · ${E(x.owner)} · följs upp ${E(x.follow_up)}${x.overdue ? ` <b style="color:#c0392b">försenad</b>` : ""}</div>`).join("")}
      <a href="/arenden?kund=${encodeURIComponent(o.customer_number)}" target="_blank" style="font-size:12.5px">+ Nytt ärende (reklamation/avvikelse)</a></div>`;
    el.innerHTML = caseHtml + `${sigs.length ? `<div style="margin-bottom:6px">${sigs.map(s => `<div style="font-size:13px;margin:2px 0">${ICON[s.kind] || ""} <b>${E(s.label)}:</b> ${E(s.why)}</div>`).join("")}</div>` : `<div class="pa-hist"><div class="pa-mu" style="margin-bottom:4px">Inga varningar för kunden just nu.</div></div>`}
      ${histHtml(d, o.max || 5)}<div style="margin-top:8px"><button type="button" class="${o.btnClass || "btn sm"}" data-paadd>+ Registrera säljkontakt</button></div>`;
    el.onclick = async e => {
      if (e.target.closest("[data-paadd]")) { const r = await open({ ...o, customer: d.customer }); if (r) { box(el, o); o.onSaved && o.onSaved(r); } return; }
      const dl = e.target.closest("[data-padel]"); if (dl) { try { if (await del(dl.dataset.padel)) box(el, o); } catch (err) { alert(err.message); } }
    };
  }

  window.psAct = { open, box, histHtml, call };
})();
