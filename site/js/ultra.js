// Ultra-long-haul: every pair of large airports from 7,500 miles to Project Sunrise's reach, ranked
// by how often comparable pairs have a regular nonstop. Click a row to open the full check.
import { esc, fmtInt, fmtMi, fmtPct } from "./util.js";
import { loadGlobal } from "./global.js";

export async function initUltra(D, pickRoute) {
  const body = document.getElementById("ultra-body");
  if (!body) return;
  const [G, U] = await Promise.all([loadGlobal(), fetch("data/global/ulh.json").then((r) => r.json())]);
  const ci = Object.fromEntries(U.cols.map((c, i) => [c, i]));
  const covered = new Set(G.model.covered);
  const perWeek = (pax) => pax / (U.seats * 2 * 52 * 0.8);
  const rows = U.rows.map((r) => {
    const A = G.apt.get(r[ci.a]), B = G.apt.get(r[ci.b]);
    const known = covered.has(A.cc) || covered.has(B.cc);
    return { r, A, B, known, flown: r[ci.observed] >= 1000 };
  });
  const flownTop = rows.slice(0, 20).filter((x) => x.flown).length;
  const sun = D.meta.aircraft.find((a) => a.cabins?.F);
  const prem = sun ? sun.seats - (sun.cabins.Y || 0) : 0;
  const name = (x) => `${esc(x.city || x.name)}, ${esc(D.countryName[x.cc] || x.cc)}`;
  const status = (x) => x.flown ? `Flown: ${fmtInt(x.r[ci.observed])} passengers in ${G.obsYear}`
    : x.known ? `Not flown in ${G.obsYear}` : "No source covers this pair";
  const draw = () => {
    const only = document.getElementById("ul-new").checked;
    const list = rows.filter((x) => !only || !x.flown).slice(0, 40);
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
    <p>Of the top 20 pairs below, ${flownTop} are flown today according to the US, UK or EU statistics, which is a check that the ranking finds real routes. The others are the candidates. Pairs touching Oceania, Africa or Asia with no US or European end rank lower than they should: the model has the most route data where one end is in the US or Europe (it misses Perth–London, which is flown). Click a route to see its costs, break-even fares and one-stop alternatives.</p>
    <label class="ul-toggle"><input type="checkbox" id="ul-new"> Show only pairs not flown in ${G.obsYear} by the sources' count</label>
    <div id="ul-table" class="table-scroll"></div>
    <p class="small">"Comparable pairs with a nonstop" comes from a model trained on every pair touching a US, UK or EU airport (does a regular route with 10,000+ passengers a year exist?). Passengers if flown come from ${fmtInt(G.acc.training_routes)} flown routes. Tested on regions it never saw, 8 in 10 real routes fell inside the likely range. "Not flown" means the US, UK or EU statistics list no passengers on that pair in ${G.obsYear}.</p>`;
  document.getElementById("ul-new").addEventListener("change", draw);
  const go = (e) => { const tr = e.target.closest("tr[data-pair]"); if (!tr) return; const [a, b] = tr.dataset.pair.split("-"); pickRoute(a, b); };
  body.addEventListener("click", go);
  body.addEventListener("keydown", (e) => { if (e.key === "Enter") go(e); });
  draw();
}
