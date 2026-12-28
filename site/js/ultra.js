// Ultra-long-haul: every pair of large airports from 7,500 miles to Project Sunrise's reach, ranked
// by how often comparable pairs have a regular nonstop. Click a row to open the full check.
import { CSV_BTN, bindCSV, esc, fmtInt, fmtMi, fmtPct, getJSON } from "./util.js";
import { loadGlobal } from "./global.js";

export async function initUltra(D, pickRoute) {
  const body = document.getElementById("ultra-body");
  if (!body) return;
  const U = await getJSON("data/global/ulh.json");
  // ulh.json names its airports (places) since the export added them; an older file needs the
  // global airport table (and the model files loadGlobal brings with it, about 3.5 MB)
  let apt, trained, schedRead;
  if (U.places) {
    apt = { get: (c) => (U.places[c] ? { city: U.places[c][0], cc: U.places[c][1] } : undefined) };
    trained = D.meta.global?.training_routes;
    schedRead = U.sched_read;
  } else {
    const G = await loadGlobal();
    ({ apt, schedRead } = G);
    trained = G.acc.training_routes;
  }
  const ci = Object.fromEntries(U.cols.map((c, i) => [c, i]));
  const perWeek = (pax) => pax / (U.seats * 2 * 52 * 0.8);
  const rows = U.rows.map((r) => {
    const A = apt.get(r[ci.a]), B = apt.get(r[ci.b]);
    return { r, A, B, flown: r[ci.observed] >= 1000 };
  });
  const flownTop = rows.slice(0, 20).filter((x) => x.flown).length;
  const flownEx = rows.slice(0, 20).filter((x) => x.flown).slice(0, 3).map((x) => `${esc(x.r[ci.a])}–${esc(x.r[ci.b])}`).join(", ");
  const sun = D.meta.aircraft.find((a) => a.cabins?.F);
  const prem = sun ? sun.seats - (sun.cabins.Y || 0) : 0;
  const name = (x) => `${esc(x.city || x.name)}, ${esc(D.countryName[x.cc] || x.cc)}`;
  // only new routes: a pair that flies, is on a timetable, was counted since 2017, that no source
  // would count, or that is already a pick in the region lists is left out (export marks "new")
  const fresh = rows.filter((x) => x.r[ci.new] === 1);
  const draw = () => {
    const list = fresh.slice(0, 40);
    document.getElementById("ul-table").innerHTML = `<table class="carrier-table ul"><thead><tr><th>Route</th><th class="n">Distance</th>
      <th class="n">Comparable pairs with a nonstop</th><th class="n">Passengers a year if flown (likely range)</th>
      <th class="n">238-seat round trips a week that fills</th></tr></thead><tbody>${list.map((x) => {
        const r = x.r, wk = perWeek(r[ci.pax]);
        return `<tr data-pair="${esc(r[ci.a])}-${esc(r[ci.b])}" tabindex="0"><td><b>${esc(r[ci.a])}–${esc(r[ci.b])}</b><br><span class="small">${name(x.A)} to ${name(x.B)}</span></td>
          <td class="n">${fmtMi(r[ci.dist])}</td><td class="n">${fmtPct(r[ci.exists])}</td>
          <td class="n">${fmtInt(r[ci.pax])}<br><span class="small">${fmtInt(r[ci.lo])}–${fmtInt(r[ci.hi])}</span></td>
          <td class="n">${wk >= 7 ? "daily or more" : wk >= 1 ? wk.toFixed(0) : "under 1"}</td></tr>`;
      }).join("")}</tbody></table><p class="more-row">${CSV_BTN}</p>`;
    const place = (x) => x?.city || x?.name;
    bindCSV(document.getElementById("ul-table"), "ultra-long", [
      ["from", (x) => x.r[ci.a]], ["from_place", (x) => place(x.A)], ["from_country", (x) => x.A?.cc],
      ["to", (x) => x.r[ci.b]], ["to_place", (x) => place(x.B)], ["to_country", (x) => x.B?.cc],
      ["distance_mi", (x) => x.r[ci.dist]], ["comparable_pairs_with_nonstop", (x) => x.r[ci.exists]],
      ["passengers_a_year_if_flown", (x) => x.r[ci.pax]], ["passengers_low", (x) => x.r[ci.lo]], ["passengers_high", (x) => x.r[ci.hi]],
      [`round_trips_a_week_${U.seats}_seats_80pct_full`, (x) => perWeek(x.r[ci.pax])]], list);
  };
  document.getElementById("ultra-sub").textContent = `${fmtInt(U.pairs)} pairs of large airports are ${fmtInt(U.min_mi)}–${fmtInt(U.max_mi)} miles apart. The ${fmtInt(Math.min(40, fresh.length))} below have no nonstop today, ranked by how often pairs like each one have one.`;
  body.innerHTML = `<p>An ultra-long nonstop pays when enough people will pay premium fares, every day, to save the hours a connection costs. Qantas' Project Sunrise (from October 2027) shows the recipe: an Airbus A350-1000 with ${U.seats} seats instead of about 350, an extra fuel tank, and ${fmtPct(prem / U.seats)} of seats in premium cabins. A daily ${U.seats}-seat flight, 80% full, needs about ${fmtInt(U.need_daily)} passengers a year.</p>
    <p>As a check that the ranking finds real routes: of the 20 pairs it ranks highest, ${flownTop} already fly, counted in the latest year of an official source (for example ${flownEx}). Those, and every pair on an airport timetable or already in the region lists above, are left out below so each new route is listed once. Pairs touching Oceania, Africa or Asia with no US or European end rank lower than they should: the model has the most route data where one end is in the US or Europe (it misses Perth–London, which is flown). Click a route to see its costs, break-even fares and one-stop alternatives.</p>
    <div id="ul-table" class="table-scroll"></div>
    <p class="small">"Comparable pairs with a nonstop" comes from a model trained on every pair a published source would count (does a regular route with 10,000+ passengers a year exist?). Passengers if flown come from ${fmtInt(trained)} flown routes. The likely range is set so that, on regions the model never saw, 8 in 10 real routes fell inside it. A pair is listed only if a source that would count it lists no passengers in its latest 12 months (and none of 10,000+ since 2017) and no airport timetable (Wikipedia, read ${esc(schedRead || "recently")}) lists it; pairs no source covers are left out, because they may already fly. Timetables can include flights that stop on the way under one flight number.</p>`;
  const go = (e) => { const tr = e.target.closest("tr[data-pair]"); if (!tr) return; const [a, b] = tr.dataset.pair.split("-"); pickRoute(a, b); };
  body.addEventListener("click", go);
  body.addEventListener("keydown", (e) => { if (e.key === "Enter") go(e); });
  draw();
}
