/*
 * Receptberäkningar – samma formler som i den gamla Receptassistenten (Excel), plus kötthalt enligt EU.
 * Används både i appen och på utskriftssidorna.
 *
 * Ingrediensers näringsvärden anges i gram per 100 g (= %). Vikter i kg. Pris i kr/kg.
 */
(function (root) {
  "use strict";
  // de 14 allergenerna som måste framhävas enligt EU 1169/2011
  const ALLERGENS = [["gluten", "Gluten"], ["kraftdjur", "Kräftdjur"], ["agg", "Ägg"], ["fisk", "Fisk"], ["jordnot", "Jordnötter"],
    ["soja", "Soja"], ["mjolk", "Mjölk"], ["notter", "Nötter"], ["selleri", "Selleri"], ["senap", "Senap"], ["sesam", "Sesamfrön"],
    ["sulfit", "Svaveldioxid/sulfit"], ["lupin", "Lupin"], ["blotdjur", "Blötdjur"]];
  const ALLERGEN_NAME = Object.fromEntries(ALLERGENS);
  const allergensOf = ing => String((ing && ing.allergens) || "").split(",").map(x => x.trim()).filter(x => ALLERGEN_NAME[x]);
  const NUTR = ["protein", "collagen", "fat", "fat_sat", "carbs", "sugar", "water", "salt", "sodium"];

  // EU-förordning 1169/2011 bilaga VII del B: högsta fett- och bindvävshalt (kollagen/köttprotein) som får räknas som kött
  const SPECIES = {
    pig:     { label: "Griskött",                         fat_limit: 30, cp_limit: 25 },
    mammal:  { label: "Däggdjur (nöt, häst, lamm, vilt)", fat_limit: 25, cp_limit: 25 },
    poultry: { label: "Fågel och kanin",                  fat_limit: 15, cp_limit: 10 },
  };

  /**
   * @param recipe   {batch_weight, reduction, work_cost, pack_cost, casing_cost, margin, lines:[{ingredient_id, weight}]}
   * @param ingById  Map/obj id -> ingrediens {name, group_id, is_meat, protein…sodium, price, price_missing}
   * @param grpById  Map/obj id -> ingrediensgrupp {name, raw, species}
   * @param batch    {weight, mode: "finished" | "raw"} – valfritt, annars receptets satsvikt som råvaror (före lättnad)
   */
  function compute(recipe, ingById, grpById, batch) {
    const get = (m, k) => (m instanceof Map ? m.get(k) : m[k]);
    const red = +recipe.reduction || 0;
    const lines = (recipe.lines || []).map(l => {
      const ing = get(ingById, l.ingredient_id) || { name: "?", price: 0 };
      const grp = get(grpById, ing.group_id) || {};
      const w = +l.weight || 0;
      const o = { ingredient_id: l.ingredient_id, name: ing.name, weight: w, ing, group: grp,
                  raw: !!grp.raw, price: ing.price != null ? +ing.price : null, price_missing: !!ing.price_missing };
      for (const n of NUTR) o[n + "_kg"] = w * (+ing[n] || 0) / 100;
      o.cost = o.price != null ? w * o.price : 0;
      o.allergens = allergensOf(ing).map(k => ALLERGEN_NAME[k]);
      return o;
    });
    const total = lines.reduce((a, l) => a + l.weight, 0);
    const sum = n => lines.reduce((a, l) => a + l[n + "_kg"], 0);
    const T = {}; for (const n of NUTR) T[n] = sum(n);
    const redKg = total * red / 100;
    const final = total - redKg;
    lines.forEach(l => { l.pct = total ? l.weight / total * 100 : 0; });

    // --- näringsvärde per 100 g färdig produkt (lättnaden antas vara vatten)
    const per100 = kg => final > 0 ? kg / final * 100 : 0;
    const nut = {
      fat: per100(T.fat), fat_sat: per100(T.fat_sat), carbs: per100(T.carbs), sugar: per100(T.sugar),
      protein: per100(T.protein), collagen: per100(T.collagen),
      water: final > 0 ? (T.water - redKg) / final * 100 : 0,
      sodium: per100(T.sodium),
    };
    nut.salt = nut.sodium * 2.5;
    nut.other = final > 0 ? 100 - nut.fat - nut.carbs - nut.protein - nut.water : 0;
    nut.kj = (nut.carbs + nut.protein) * 17 + nut.fat * 37;
    nut.kcal = nut.kj * 0.239;

    // --- satsning
    let batchFinished, batchRaw;
    const bw = batch && batch.weight != null ? +batch.weight : +recipe.batch_weight || 0;
    // satsvikten avser råvarorna före tillverkningslättnad, om inte "finished" anges
    if (batch && batch.mode === "finished") { batchFinished = bw; batchRaw = red < 100 ? bw / (1 - red / 100) : 0; }
    else { batchRaw = bw; batchFinished = bw * (1 - red / 100); }
    lines.forEach(l => { l.batch_kg = total ? l.weight / total * batchRaw : 0; });

    // --- kostnad (per kg färdig produkt)
    const rawCost = lines.reduce((a, l) => a + l.cost, 0);
    const c = {
      raw_per_kg: final > 0 ? rawCost / final : 0,
      casing: +recipe.casing_cost || 0, work: +recipe.work_cost || 0,
      pack: +recipe.pack_cost || 0, margin: +recipe.margin || 0,
      other: (recipe.materials || []).reduce((a, m) => a + (+m.cost || 0), 0),  // övrigt material per kg
      batch_raw_cost: lines.reduce((a, l) => a + (l.price || 0) * l.batch_kg, 0),
      missing: lines.filter(l => l.weight > 0 && (l.price_missing || !l.price)).map(l => l.name),
    };
    c.cost_per_kg = c.raw_per_kg + c.casing + c.work + c.pack + c.other;
    c.price_per_kg = c.cost_per_kg + c.margin;
    c.markup_pct = c.cost_per_kg ? c.margin / c.cost_per_kg * 100 : 0;
    c.margin_pct = c.price_per_kg ? c.margin / c.price_per_kg * 100 : 0;

    // --- salthalt (teknologisk = NaCl i färdig produkt)
    const techSalt = per100(T.salt);

    // --- kötthalt
    const species = {};
    let meatRawKg = 0;
    for (const l of lines) {
      if (!l.ing.is_meat || !l.weight) continue;
      meatRawKg += l.weight;
      const sp = l.group.species;
      if (!sp) continue;
      const s = species[sp] || (species[sp] = { key: sp, ...SPECIES[sp], kg: 0, fat: 0, protein: 0, collagen: 0, names: [] });
      s.kg += l.weight; s.fat += l.fat_kg; s.protein += l.protein_kg; s.collagen += l.collagen_kg; s.names.push(l.name);
    }
    let meatKg = 0;
    const rows = Object.values(species).map(s => {
      const L = s.cp_limit / 100, F = s.fat_limit / 100;
      // överskott bindväv: kollagen över tillåten andel av köttproteinet
      const ct = Math.max(0, (s.collagen - L * s.protein) / (1 - L));
      const m1 = s.kg - ct;
      // överskott fett: fett över tillåten andel av köttet
      const fx = Math.max(0, (s.fat - F * m1) / (1 - F));
      const ok = Math.max(0, m1 - fx);
      meatKg += ok;
      return { ...s, fat_pct: s.kg ? s.fat / s.kg * 100 : 0, cp_pct: s.protein ? s.collagen / s.protein * 100 : 0,
               excess_ct: ct, excess_fat: fx, meat_kg: ok,
               meat_pct: per100(ok), excess_ct_pct: per100(ct), excess_fat_pct: per100(fx) };
    });
    const meat = { raw_kg: meatRawKg, raw_pct: per100(meatRawKg), meat_kg: meatKg, meat_pct: per100(meatKg), species: rows };

    // --- ingrediensförteckning: fallande vikt (vatten minskas med lättnaden)
    // Varje insatsvara kan ha ett eget namn i förteckningen (t.ex. Nitritsalt -> "salt", "-" = visas inte) och
    // tillsatser som alltid hamnar sist (t.ex. "konserveringsmedel (E250)"). Samma namn slås ihop.
    const splitTop = t => { const out = []; let depth = 0, cur = "";
      for (const ch of String(t || "")) { if (ch === "(") depth++; if (ch === ")") depth = Math.max(0, depth - 1);
        if ((ch === "," || ch === ";") && !depth) { if (cur.trim()) out.push(cur.trim()); cur = ""; } else cur += ch; }
      if (cur.trim()) out.push(cur.trim()); return out; };
    const main = new Map(), last = new Map();
    lines.filter(l => l.weight > 0).forEach(l => {
      const dn = (l.ing && l.ing.decl_name ? String(l.ing.decl_name).trim() : "") || l.name;
      if (dn !== "-") {
        let w = l.weight;
        if (/^vatten$/i.test(dn) || /^vatten$/i.test(l.name.trim())) w = Math.max(0, w - redKg);
        const k = dn.toLowerCase(), e = main.get(k) || { name: dn, weight: 0, from: [] };
        e.weight += w; e.from.push(l.name); e.allergen = e.allergen || l.allergens.length > 0; main.set(k, e);
      }
      splitTop(l.ing && l.ing.decl_last).forEach(x => {
        const m = /^(.*?)\s*\((.*)\)\s*$/.exec(x), fn = m ? m[1].trim() : x, codes = m ? splitTop(m[2]) : [];
        const k = fn.toLowerCase(), e = last.get(k) || { fn, codes: [], weight: 0 };
        codes.forEach(c => { if (!e.codes.some(y => y.toLowerCase() === c.toLowerCase())) e.codes.push(c); });
        e.weight = Math.max(e.weight, l.weight); last.set(k, e);
      });
    });
    const decl = [...main.values()].map(e => ({ name: e.name, pct: per100(e.weight), weight: e.weight, from: e.from, allergen: !!e.allergen })).sort((a, b) => b.weight - a.weight);
    const declLast = [...last.values()].sort((a, b) => b.weight - a.weight).map(e => e.codes.length ? `${e.fn} (${e.codes.join(", ")})` : e.fn);
    const declText = [...decl.map(d => d.name), ...declLast].join(", ");

    // --- allergener: vilka och från vilka ingredienser
    const alg = new Map();
    lines.filter(l => l.weight > 0).forEach(l => l.allergens.forEach(a => { const e = alg.get(a) || []; if (!e.includes(l.name)) e.push(l.name); alg.set(a, e); }));
    const allergens = [...alg.entries()].map(([name, from]) => ({ name, from }));

    return { allergens, lines, total, reduction: red, reduction_kg: redKg, final, nutrition: nut, totals: T,
             batch: { finished: batchFinished, raw: batchRaw }, cost: c, tech_salt: techSalt, meat, declaration: decl, declaration_last: declLast, declaration_text: declText };
  }

  /**
   * Egen ordning på ingrediensförteckningen. order = {main: ["namn", ...], last: ["funktion", ...]} (gemener).
   * Poster som inte finns i ordningen läggs efter i beräknad ordning. Returnerar {main, last, text, changed}.
   */
  function orderDecl(c, order) {
    const key = s => String(s || "").toLowerCase().replace(/\s*\(.*$/, "").trim();
    const sortBy = (list, ord, k) => {
      if (!ord || !ord.length) return list.slice();
      const idx = new Map(ord.map((x, i) => [x, i]));
      return list.map((x, i) => ({ x, i })).sort((a, b) => {
        const ia = idx.has(k(a.x)) ? idx.get(k(a.x)) : 1e6 + a.i, ib = idx.has(k(b.x)) ? idx.get(k(b.x)) : 1e6 + b.i;
        return ia - ib;
      }).map(o => o.x);
    };
    const main = sortBy(c.declaration, order && order.main, d => d.name.toLowerCase());
    const last = sortBy(c.declaration_last, order && order.last, key);
    // gemensam ordning: tillsatser kan flyttas in bland ingredienserna (order.all = ["m:namn", "l:funktion", ...])
    let items = [...main.map(d => ({ t: "main", k: "m:" + d.name.toLowerCase(), d })), ...last.map(x => ({ t: "last", k: "l:" + key(x), x }))];
    if (order && order.all && order.all.length) {
      const idx = new Map(order.all.map((x, i) => [x, i]));
      items = items.map((it, i) => ({ it, i })).sort((a, b) => (idx.has(a.it.k) ? idx.get(a.it.k) : 1e6 + a.i) - (idx.has(b.it.k) ? idx.get(b.it.k) : 1e6 + b.i)).map(o => o.it);
    }
    const def = [...c.declaration.map(d => "m:" + d.name.toLowerCase()), ...c.declaration_last.map(x => "l:" + key(x))];
    const changed = items.some((it, i) => it.k !== def[i]);
    return { main, last, items, text: items.map(it => it.t === "main" ? it.d.name : it.x).join(", "), changed, key };
  }

  root.RecipeCalc = { compute, orderDecl, SPECIES, NUTR, ALLERGENS, ALLERGEN_NAME, allergensOf };
  if (typeof module !== "undefined") module.exports = root.RecipeCalc;
})(typeof window !== "undefined" ? window : globalThis);
