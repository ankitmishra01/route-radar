// Ultra-long-haul: every pair of large airports from 7,500 miles to Project Sunrise's reach, ranked
// by how often comparable pairs have a regular nonstop. Click a row to open the full check.
import { esc, fmtInt, fmtMi, fmtPct } from "./util.js";
import { loadGlobal } from "./global.js";

export async function initUltra(D, pickRoute) {
  const body = document.getElementById("ultra-body");
  if (!body) return;
  const [G, U] = await Promise.all([loadGlobal(), fetch("data/global/ulh.json").then((r) => r.json())]);
  const ci = Object.fromEntries(U.cols.map((c, i) => [c, i]));
  // a source would count the pair if it flew: one end in a country whose source lists every route
  // (US, UK, Brazil, India), an international pair with Australia or Taiwan, or both airports reporting
  // to Eurostat (it lists each airport's main partners only)
  const complete = new Set(G.model.complete || ["US", "GB", "BR", "IN"]);
  const sees = (A, B) => complete.has(A.cc) || complete.has(B.cc) ||
    (A.cc !== B.cc && (["AU", "TW"].some((c) => G.model.covered.includes(c) && (A.cc === c || B.cc === c)))) ||
    (G.estat.has(A.iata) && G.estat.has(B.iata));
  const perWeek = (pax) => pax / (U.seats * 2 * 52 * 0.8);
  const rows = U.rows.map((r) => {
    const A = G.apt.get(r[ci.a]), B = G.apt.get(r[ci.b]);
    const k = r[ci.a] < r[ci.b] ? `${r[ci.a]}-${r[ci.b]}` : `${r[ci.b]}-${r[ci.a]}`;
    return { r, A, B, known: sees(A, B), sched: G.sched.get(k), lapsed: G.lapsed.get(k), flown: r[ci.observed] >= 1000 };
  });
  const flownTop = rows.slice(0, 20).filter((x) => x.flown).length;
  const sun = D.meta.aircraft.find((a) => a.cabins?.F);
  const prem = sun ? sun.seats - (sun.cabins.Y || 0) : 0;
  const name = (x) => `${esc(x.city || x.name)}, ${esc(D.countryName[x.cc] || x.cc)}`;
  const status = (x) => x.flown ? `Flown: ${fmtInt(x.r[ci.observed])} passengers in ${G.obsYear}`
    : x.sched ? `On airport timetables now${x.sched.seasonal ? " (seasonal)" : ""}; no ${G.obsYear} count`
    : x.lapsed ? `Counted ${fmtInt(x.lapsed.pax)} in ${x.lapsed.year}; none in ${G.obsYear}`
    : x.known ? `Not flown in ${G.obsYear}` : "No source counts this pair";
  const draw = () => {
    const only = document.getElementById("ul-new").checked;
    const list = rows.filter((x) => !only || (!x.flown && !x.sched)).slice(0, 40);
    document.getElementById("ul-table").innerHTML = `<table class="carrier-table ul"><thead><tr><th>Route</th><th class="n">Distance</th>
      <th class="n">Comparable pairs with a nonstop</th><th class="n">Passengers a year if flown (likely range)</th>
      <th class="n">238-seat round trips a week that fills</th><th>Status</th></tr></thead><tbody>${list.map((x) => {
        const r = x.r, wk = perWeek(r[ci.pax]);
        return `<tr data-pair="${esc(r[ci.a])}-${esc(r[ci.b])}" tabindex="0"><td><b>${esc(r[ci.a])}–${esc(r[ci.b])}</b><br><span class="small">${name(x.A)} to ${name(x.B)}</span></td>
          <td class="n">${fmtMi(r[ci.dist])}</td><td class="n">${fmtPct(r[ci.exists])}</td>
          <td class="n">${fmtInt(r[ci.pax])}<br><span class="small">${fmtInt(r[ci.lo])}–${fmtInt(r[ci.hi])}</span></td>
          <td class="n">${wk >= 7 ? "daily or more" : wk >= 1 ? wk.toFixed(0) : "under 1"}</td><td class="small">${status(x)}</td></tr>`;
      }).join("")}</tbody></table>`;
  };
  document.getElementById("ultra-sub").textContent = `${fmtInt(U.pairs)} pairs of large airports are ${fmtInt(U.min_mi)}–${fmtInt(U.max_mi)} miles apart. Ranked by how often pairs like each one have a regular nonstop.`;
  body.innerHTML = `<p>An ultra-long nonstop pays when enough people will pay premium fares, every day, to save the hours a connection costs. Qantas' Project Sunrise (from October 2027) shows the recipe: an Airbus A350-1000 with ${U.seats} seats instead of about 350, an extra fuel tank, and ${fmtPct(prem / U.seats)} of seats in premium cabins. A daily ${U.seats}-seat flight, 80% full, needs about ${fmtInt(U.need_daily)} passengers a year.</p>
    <p>Of the top 20 pairs below, ${flownTop} were counted in ${G.obsYear} by an official source, which is a check that the ranking finds real routes. The others are the candidates. Pairs touching Oceania, Africa or Asia with no US or European end rank lower than they should: the model has the most route data where one end is in the US or Europe (it misses Perth–London, which is flown). Click a route to see its costs, break-even fares and one-stop alternatives.</p>
    <label class="ul-toggle"><input type="checkbox" id="ul-new"> Show only pairs with no ${G.obsYear} count and no nonstop on airport timetables</label>
    <div id="ul-table" class="table-scroll"></div>
    <p class="small">"Comparable pairs with a nonstop" comes from a model trained on every pair a published source would count (does a regular route with 10,000+ passengers a year exist?). Passengers if flown come from ${fmtInt(G.acc.training_routes)} flown routes. The likely range is set so that, on regions the model never saw, 8 in 10 real routes fell inside it. "Not flown" means a source that would count the pair lists no passengers on it in ${G.obsYear} and no airport timetable (Wikipedia, read ${esc(G.schedRead || "recently")}) lists it. Timetables can include flights that stop on the way under one flight number.</p>`;
  document.getElementById("ul-new").addEventListener("change", draw);
  const go = (e) => { const tr = e.target.closest("tr[data-pair]"); if (!tr) return; const [a, b] = tr.dataset.pair.split("-"); pickRoute(a, b); };
  body.addEventListener("click", go);
  body.addEventListener("keydown", (e) => { if (e.key === "Enter") go(e); });
  draw();
}
