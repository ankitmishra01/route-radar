// India and Europe pages: every route a public source counts there, the likeliest new nonstops and
// every airport, with an estimated profit for each route at one airline's published costs and fares.
// No source here says which airline flies a route, so each route is one market (all airlines).
import { CSV_BTN, bindCSV, esc, fmtInt, fmtMi, fmtMoney, fmtPct, getJSON } from "./util.js";
import { loadGlobal } from "./global.js";
import { bestPlan, compute, fareEstimate } from "./econ.js";

const THIN = 0.05; // under this margin a route is "thin": a small change in fare or cost flips it
const status = (m) => (m == null ? ["–", ""] : m >= THIN ? ["Pays", "Keep"] : m >= 0 ? ["Thin", "Trim"] : ["Loses", "Cut"]);

/** An airline's published cost per seat-km and passenger revenue per passenger-km (US cents) against
 * what this model gives US airlines at that airline's own average trip length, on an A321neo-size
 * plane: so a short-haul airline is compared with short-haul US costs and fares, not long-haul ones. */
export function levelFactors(D, l) {
  const mi = l.stage_km / 1.609344, seats = 196;
  const r = compute(D, { dist: mi, seats, weekly: 7, lf: l.lf, demand: null, fareY: 0, ulrExtra: 0 });
  const usCask = r.costFl / (seats * l.stage_km) * 100; // US cents per seat-km at the airline's own load factor
  const fe = fareEstimate(D, mi);
  const usYield = fe.avg / l.stage_km * 100;
  // the airline's own cost mix, in US$ at its own average trip: what it pays per passenger, per seat-km,
  // per seat block-hour and per seat; at that trip and load factor it adds back to its published cost per seat-km
  let parts = null;
  if (l.parts) {
    const T = l.cask_usc / 100 * l.stage_km, sh = l.parts.shares, at = D.meta.airtime;
    parts = { pax: sh.pax * T / l.lf, km: sh.km * T / l.stage_km, hour: sh.hour * T / (at.c + at.k * mi), seat: sh.seat * T };
  }
  return { cost: l.cask_usc / usCask, fare: l.yield_usc / usYield, us_cask: usCask, us_yield: usYield, parts, mix: l.parts,
    note: `published cost per seat-km (${l.cask_usc.toFixed(2)}¢, ${Math.round(l.cask_usc / usCask * 100)}% of the US model's at its ${fmtInt(l.stage_km)} km average trip) and passenger revenue per passenger-km (${l.yield_usc.toFixed(2)}¢, ${Math.round(l.yield_usc / usYield * 100)}% of US fares at that trip length), filling ${Math.round(l.lf * 100)}% of seats as it does, ${esc(l.year)}` };
}

export async function initMarket(D, onPick) {
  const root = document.getElementById("market");
  const key = root.dataset.market;
  const [G, M] = await Promise.all([loadGlobal(), getJSON(`data/global/market_${key}.json`)]);
  const E = D.meta.global.econ;
  // the cost and fare levels on offer: each market's own airlines first, then US airlines' (measured)
  const levels = (E.market_levels || []).filter((l) => l.markets.includes(key)).map((l) => ({ ...l, ...levelFactors(D, l) }));
  levels.push({ name: "US airlines (measured)", cost: 1, fare: 1, lf: 0.8, note: "US airlines' own costs and fares, 80% of seats filled" });
  const lvlSel = document.getElementById("mk-lvl");
  lvlSel.innerHTML = levels.map((l, i) => `<option value="${i}">${esc(l.name)}</option>`).join("");
  const aptIn = document.getElementById("mk-apt"), kindSel = document.getElementById("mk-kind");
  const nm = (c) => { const a = G.apt.get(c); return a ? (a.city || a.name) : c; };
  const routes = M.routes.map((r) => Object.fromEntries(M.route_cols.map((c, i) => [c, r[i]])));
  const fresh = M.new.map((r) => Object.fromEntries(M.new_cols.map((c, i) => [c, r[i]])));
  for (const r of fresh) r.domestic = G.apt.get(r.a)?.cc === G.apt.get(r.b)?.cc ? 1 : 0;
  // short-haul airlines' levels stop where their flying does: beyond US transcontinental length a route is
  // long-haul, priced at US airlines' measured international costs and fares (what the model is fitted on)
  const LONG = 2500, SHORT = 300, US = { cost: 1, fare: 1, lf: 0.8 };
  // a new route's cost uses the shorter legal path when a home airline must go around closed airspace
  const plan = (r, lvl) => { const d = r.air?.mi ?? r.dist; const p = bestPlan(D, d, r.pax, d > LONG ? US : lvl); r.plan = p; r.yr = p?.yr ?? null; r.margin = p?.margin ?? null; };
  // † flags short trips only where US airlines' overheads are in use; an airline costed on its own mix
  // (per passenger, per km, per hour) is as reliable there as anywhere
  let usOh = true;
  const mark = (r) => (r.dist > LONG ? "‡" : r.dist < SHORT && usOh ? "†" : "");

  document.getElementById("mk-lede").textContent = key === "in"
    ? "Every route to, from and within India that India's DGCA counts, the likeliest new nonstops, and every Indian airport, with an estimated profit for each route."
    : "Every route in Europe that Eurostat and the UK Civil Aviation Authority count, the likeliest new nonstops, and every European airport, with an estimated profit for each route.";

  const spec = {
    new: { rows: fresh, sort: ["pax", -1], cols: [
      ["Route", (r) => `<b>${esc(r.a)}–${esc(r.b)}</b><br><span class="small">${esc(nm(r.a))} to ${esc(nm(r.b))}</span>`, "a"],
      ["Distance", (r) => fmtMi(r.dist), "dist", 1],
      ["Passengers if flown", (r) => fmtInt(r.pax), "pax", 1],
      ["Comparable pairs with a nonstop", (r) => fmtPct(r.p), "p", 1],
      ["Est. profit a year", (r) => fmtMoney(r.yr), "yr", 1],
      ["Margin", (r) => (r.margin == null ? "–" : `${fmtPct(r.margin)}${mark(r)}`), "margin", 1],
      ["Plane, round trips a week", (r) => (r.plan ? `${esc(r.plan.a.type)}, ${fmtInt(r.plan.weekly)}` : "–"), "dist"]] },
    routes: { rows: routes, sort: ["pax", -1], cols: [
      ["Route", (r) => `<b>${esc(r.a)}–${esc(r.b)}</b><br><span class="small">${esc(nm(r.a))} to ${esc(nm(r.b))}</span>`, "a"],
      ["Passengers a year", (r) => `${fmtInt(r.pax)}${r.through ? "*" : ""}`, "pax", 1],
      ["Distance", (r) => fmtMi(r.dist), "dist", 1],
      ["Est. profit a year", (r) => fmtMoney(r.yr), "yr", 1],
      ["Margin", (r) => (r.margin == null ? "–" : `${fmtPct(r.margin)}${mark(r)}`), "margin", 1],
      ["Status", (r) => { const [t, c] = status(r.margin); return c ? `<span class="act act-${c}">${t}</span>` : t; }, "margin"],
      ["Plane, round trips a week", (r) => (r.plan ? `${esc(r.plan.a.type)}, ${fmtInt(r.plan.weekly)}` : "–"), "dist"]] },
    airports: { rows: [], sort: ["pax", -1], cols: [
      ["Airport", (r) => `<b>${esc(r.apt)}</b> <span class="small">${esc(nm(r.apt))}</span>`, "apt"],
      ["Passengers on counted routes", (r) => fmtInt(r.pax), "pax", 1],
      ["Routes", (r) => fmtInt(r.n), "n", 1],
      ["Est. profit of its routes", (r) => fmtMoney(r.yr), "yr", 1],
      ["Routes estimated to lose money", (r) => fmtInt(r.losing), "losing", 1],
      ["Best new route", (r) => (r.best ? `${esc(r.best.a)}–${esc(r.best.b)}` : "–"), "apt"]] },
  };
  const home = new Set(M.home_cc);
  const inMarket = (c) => home.has(G.apt.get(c)?.cc);
  const buildAirports = () => {
    const by = new Map();
    for (const r of routes) for (const c of [r.a, r.b]) {
      if (!inMarket(c)) continue;
      const x = by.get(c) || { apt: c, pax: 0, n: 0, yr: 0, losing: 0, best: null };
      x.pax += r.pax; x.n += 1; x.yr += r.yr || 0; x.losing += r.margin != null && r.margin < 0 ? 1 : 0; by.set(c, x);
    }
    for (const r of fresh) for (const c of [r.a, r.b]) { const x = by.get(c); if (x && !x.best) x.best = r; }
    spec.airports.rows = [...by.values()];
  };
  const recompute = () => {
    const l = levels[+lvlSel.value];
    usOh = !l.parts;
    const dag = usOh ? `; † under ${fmtInt(SHORT)} miles, least reliable` : "";
    for (const r of routes) plan(r, l);
    for (const r of fresh) plan(r, l);
    buildAirports();
    const n = routes.length, pays = routes.filter((r) => r.margin >= THIN).length, loses = routes.filter((r) => r.margin != null && r.margin < 0).length;
    const tot = routes.reduce((s, r) => s + r.pax, 0);
    document.getElementById("mk-sub").textContent = `${fmtInt(n)} routes with ${fmtInt(M.min_pax)}+ passengers a year (${fmtInt(tot)} passengers in all). With the costs and fares of ${l.name} (US airlines' beyond ${fmtInt(LONG)} miles), about ${fmtInt(pays)} would pay, ${fmtInt(n - pays - loses)} are thin and ${fmtInt(loses)} would lose money.`;
    document.getElementById("mk-new-note").textContent = `No regular nonstop today in a source that would count one, and on no airport's timetable. Ranked by passengers a nonstop would carry; the profit is for the best-fitting plane and schedule. ‡ over ${fmtInt(LONG)} miles, priced at US airlines' long-haul levels${dag}.`;
    document.getElementById("mk-routes-note").textContent = `All airlines on a route together: the source does not split it by airline. Pays: margin of ${fmtPct(THIN)} or more; thin: 0 to ${fmtPct(THIN)}; loses: below zero.${routes.some((r) => r.through) ? " * includes passengers on flights that stop on the way." : ""} ‡ over ${fmtInt(LONG)} miles: priced at US airlines' long-haul costs and fares, since short-haul airlines don't fly that far.${usOh ? ` † under ${fmtInt(SHORT)} miles: least reliable, because the US cost data load each flight and passenger with fixed costs that dominate very short trips.` : ""}`;
    document.getElementById("mk-apt-note").textContent = `Each airport's routes in the table above (a route counts at both ends), and its likeliest new route.`;
    document.getElementById("mk-method").innerHTML = `How the profit is estimated: for each route, the aircraft and weekly schedule that make the most money carrying its passengers, filling at most the chosen airline's own share of seats, ${l.mix ? `costed on ${esc(l.name)}'s own published cost lines (${esc(l.mix.source)}), sorted into what drives them: per passenger ${fmtPct(l.mix.shares.pax)} (airport and handling, selling), per seat-km ${fmtPct(l.mix.shares.km)} (fuel, navigation), per block hour ${fmtPct(l.mix.shares.hour)} (crew, maintenance, aircraft) and per seat ${fmtPct(l.mix.shares.seat)} (the rest), flying ${esc((l.fleet || []).join(', ') || 'its usual type')}, and priced at US airlines' average fare at that trip length scaled to its ${esc(l.note || "")}` : `using US airlines' measured cost per airborne hour and average fare at that trip length (Form 41, ${esc(String(E.year))}), scaled to ${esc(l.name)}: ${esc(l.note || "published cost per seat-km and revenue per passenger-km")}`}. It is one market-wide estimate, not any airline's real result: real airlines share routes, carry connecting passengers and cargo, and price by season. Passengers: ${key === "in" ? `India's DGCA (international: ${esc(G.when("DGCA"))}; domestic: ${esc(G.when("DGCA", "DEL", "BOM"))})` : `Eurostat (avia_par, ${esc(G.when("ESTAT"))}) and the UK CAA (${esc(G.when("CAA"))})`}${routes.some((r) => r.src === "T100I") ? `, and US DOT T-100 for routes to the US` : ""}. Click any row for the full check.`;
    Object.keys(limit).forEach(draw);
  };
  // the download: every filtered row, in the table's order, values unformatted, at the chosen cost level
  const lvlName = () => levels[+lvlSel.value].name;
  const pair = [["from", "a"], ["from_place", (r) => nm(r.a)], ["to", "b"], ["to_place", (r) => nm(r.b)]];
  const planCols = [["plane", (r) => r.plan?.a.type], ["round_trips_a_week", (r) => r.plan?.weekly],
    ["note", (r) => ({ "‡": `over ${LONG} mi: US long-haul costs and fares`, "†": `under ${SHORT} mi: least reliable` })[mark(r)] || ""],
    ["costs_and_fares_of", lvlName]];
  const CSV = {
    new: [...pair, ["domestic", "domestic"], ["distance_mi", "dist"], ["passengers_a_year_if_flown", "pax"], ["comparable_pairs_with_nonstop", "p"],
      ["est_profit_usd_a_year", "yr"], ["margin", "margin"], ...planCols],
    routes: [...pair, ["domestic", "domestic"], ["passengers_a_year", "pax"], ["source", "src"], ["includes_through_passengers", "through"],
      ["distance_mi", "dist"], ["est_profit_usd_a_year", "yr"], ["margin", "margin"], ["status", (r) => (r.margin == null ? "" : status(r.margin)[0])], ...planCols],
    airports: [["airport", "apt"], ["place", (r) => nm(r.apt)], ["passengers_on_counted_routes", "pax"], ["routes", "n"],
      ["est_profit_of_its_routes_usd_a_year", "yr"], ["routes_estimated_to_lose_money", "losing"],
      ["best_new_route", (r) => (r.best ? `${r.best.a}-${r.best.b}` : "")], ["costs_and_fares_of", lvlName]],
  };
  const PAGE = 25, limit = { new: PAGE, routes: PAGE, airports: PAGE };
  const draw = (k) => {
    const s = spec[k], a = aptIn.value.trim().toUpperCase(), kind = kindSel.value;
    let rows = k === "airports" ? s.rows.filter((r) => !a || r.apt === a)
      : s.rows.filter((r) => (!a || r.a === a || r.b === a) && (!kind || (kind === "dom") === !!r.domestic));
    const [f, dir] = s.sort;
    rows = [...rows].sort((x, y) => (typeof x[f] === "string" ? x[f].localeCompare(y[f]) : (x[f] ?? -Infinity) - (y[f] ?? -Infinity)) * dir);
    const shown = rows.slice(0, limit[k]);
    const host = document.getElementById(`mk-${k}`);
    host.innerHTML = `<table><thead><tr>${s.cols.map(([h, , fk, n]) =>
      `<th class="${n ? "n" : ""}" data-k="${fk}" ${fk === f ? `aria-sort="${dir > 0 ? "ascending" : "descending"}"` : ""} tabindex="0">${h}${fk === f ? (dir > 0 ? " ↑" : " ↓") : ""}</th>`).join("")}</tr></thead>
      <tbody>${shown.map((r, i) => `<tr tabindex="0" data-i="${i}">${s.cols.map(([, fn, , n]) => `<td class="${n ? "n" : ""}">${fn(r)}</td>`).join("")}</tr>`).join("")}</tbody></table>
      ${rows.length > shown.length ? `<p class="more-row"><span class="small">Top ${fmtInt(shown.length)} of ${fmtInt(rows.length)}</span> <button type="button" class="ghost more">Show ${fmtInt(Math.min(PAGE * 4, rows.length - shown.length))} more</button> ${CSV_BTN}</p>` : rows.length ? `<p class="more-row">${CSV_BTN}</p>` : `<p class="small">Nothing matches. Clear a filter.</p>`}`;
    bindCSV(host, k === "new" ? "new-routes" : k, CSV[k], rows);
    host.querySelector(".more")?.addEventListener("click", () => { limit[k] += PAGE * 4; draw(k); });
    host.querySelectorAll("th").forEach((th) => {
      const go = () => { const fk = th.dataset.k; s.sort = [fk, s.sort[0] === fk ? -s.sort[1] : (["a", "apt"].includes(fk) ? 1 : -1)]; draw(k); };
      th.addEventListener("click", go);
      th.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    });
    host.querySelectorAll("tbody tr").forEach((tr) => {
      const r = shown[+tr.dataset.i];
      const go = () => (k === "airports" ? onPick(r.apt, null) : onPick(r.a, r.b));
      tr.addEventListener("click", go);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    });
  };
  // filters live in the address, so a link can open the page on one airport and a view can be shared
  const q = new URLSearchParams(location.search);
  if (q.get("apt")) aptIn.value = q.get("apt").toUpperCase().slice(0, 4);
  if (["dom", "intl"].includes(q.get("routes"))) kindSel.value = q.get("routes");
  const sync = () => {
    const p = new URLSearchParams();
    if (aptIn.value.trim()) p.set("apt", aptIn.value.trim().toUpperCase());
    if (kindSel.value) p.set("routes", kindSel.value);
    history.replaceState(null, "", `${location.pathname}${p.toString() ? `?${p}` : ""}`);
  };
  const reset = () => { sync(); Object.keys(limit).forEach((k) => (limit[k] = PAGE)); Object.keys(limit).forEach(draw); };
  aptIn.addEventListener("input", reset);
  kindSel.addEventListener("change", reset);
  lvlSel.addEventListener("change", recompute);
  recompute();
}
