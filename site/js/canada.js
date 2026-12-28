// Canada–US section: traffic by airline, the most likely next routes (with backtest), the biggest
// routes today and the routes lost since before COVID. Every number comes from transborder.json.
import { CSV_BTN, bindCSV, esc, fmtInt, fmtPct } from "./util.js";

const city = (D, code) => {
  const a = D.apt.get(code);
  return a ? (a.c || a.n || code) : code;
};
const chg = (now, before) => (before > 0 ? now / before - 1 : null);
const fmtChg = (x) => (x == null ? "new" : `${x >= 0 ? "+" : "−"}${fmtPct(Math.abs(x))}`);

// how the model did against the rule of thumb in one test, in words
const versus = (f) => f.p_at_20_model > f.p_at_20_baseline ? "the model ahead"
  : f.p_at_20_model < f.p_at_20_baseline ? "the rule of thumb ahead" : "a tie";

export function initCanada(D, onPick) {
  const T = D.tb;
  if (!T) return;
  const host = document.getElementById("canada-body");
  const tot = T.totals, last = T.folds.at(-1), first = T.folds[0];
  const ci = (o) => Object.fromEntries(o.cols.map((c, i) => [c, i]));
  const P = ci(T.picks), R = ci(T.routes), L = ci(T.lost);
  const change = chg(tot.pax_live, tot.pax_before);

  document.getElementById("canada-sub").textContent =
    `Every flight between the two countries, from the reports every airline (Air Canada, WestJet, Porter and Flair included) files with the US Department of Transportation, plus Statistics Canada's counts of trips between city pairs. ${T.windows.live}, compared with ${T.windows.before}, the last year before COVID.`;

  const brands = T.brands.filter((b) => b[3] >= 50000 || b[2] >= 50000).slice(0, 9);
  const maxB = d3.max(brands, (b) => Math.max(b[2], b[3]));
  const brandRows = brands.map(([, name, before, now]) => `<div class="cb-row"><span class="lab">${esc(name)}</span>
      <span class="cb-bars"><span class="cb-bar before" style="width:${(100 * before) / maxB}%"></span><span class="cb-bar now" style="width:${(100 * now) / maxB}%"></span></span>
      <span class="val">${fmtInt(now / 1000)}K <small class="${now >= before ? "up" : "down"}">${fmtChg(chg(now, before))}</small></span></div>`).join("");

  const pickRows = T.picks.rows.slice(0, 15).map((r, i) => `<tr data-a="${esc(r[P.us])}" data-b="${esc(r[P.ca])}">
      <td class="n">${i + 1}</td><td><b>${esc(r[P.us])}–${esc(r[P.ca])}</b><div class="small">${esc(city(D, r[P.us]))} to ${esc(city(D, r[P.ca]))}</div></td>
      <td>${r[P.best] ? esc(r[P.best]) : "–"}</td>
      <td class="n">${r[P.hist_pax] ? fmtInt(r[P.hist_pax]) : "–"}</td>
      <td class="n">${r[P.statcan_2018] ? fmtInt(r[P.statcan_2018]) : "–"}</td></tr>`).join("");

  const routeRows = T.routes.rows.slice(0, 15).map((r) => `<tr data-a="${esc(r[R.us])}" data-b="${esc(r[R.ca])}">
      <td><b>${esc(r[R.us])}–${esc(r[R.ca])}</b></td><td class="n">${fmtInt(r[R.pax])}</td>
      <td class="n ${r[R.pax] >= r[R.pax_before] ? "pos" : "negv"}">${fmtChg(chg(r[R.pax], r[R.pax_before]))}</td>
      <td class="n">${fmtPct(r[R.lf])}</td><td class="small">${r[R.carriers].slice(0, 3).map((c) => esc(c[0])).join(", ")}</td></tr>`).join("");

  const lostRows = T.lost.rows.slice(0, 10).map((r) => `<tr data-a="${esc(r[L.us])}" data-b="${esc(r[L.ca])}">
      <td><b>${esc(r[L.us])}–${esc(r[L.ca])}</b><div class="small">${esc(city(D, r[L.us]))} to ${esc(city(D, r[L.ca]))}</div></td>
      <td class="n">${fmtInt(r[L.pax_before])}</td><td class="n">${r[L.pax_now] ? fmtInt(r[L.pax_now]) : "none"}</td></tr>`).join("");

  host.innerHTML = `
    <div class="cb-top">
      <div class="cb-stat"><span class="big">${(tot.pax_live / 1e6).toFixed(1)}M</span><span>passengers a year between the two countries, <b>${fmtChg(change)}</b> on before COVID (${(tot.pax_before / 1e6).toFixed(1)}M)</span></div>
      <div class="cb-stat"><span class="big">${fmtInt(tot.routes_live)}</span><span>airport pairs flown regularly, against ${fmtInt(tot.routes_before)} before COVID</span></div>
      <div class="cb-stat"><span class="big">${fmtPct(last.p_at_20_model)}</span><span>of the model's top 20 picks launched within two years in the latest test, against ${fmtPct(last.p_at_20_baseline)} for the rule of thumb</span></div>
    </div>
    <div class="cb-grid">
      <div>
        <h3>Passengers by airline</h3>
        <p class="small"><span class="key before"></span>${esc(T.windows.before)} <span class="key now"></span>${esc(T.windows.live)}. Regional partners (Jazz, Encore, SkyWest, Republic) are counted with the airline that sells their seats.</p>
        <div class="cb-brands">${brandRows}</div>
      </div>
      <div>
        <h3>Most likely next routes</h3>
        <p class="small">Airport pairs with no regular flight today, ranked by a model trained on which Canada–US routes airlines actually started. Last flown = passengers a year when it was last flown regularly; 2018 city trips = Statistics Canada's count for the two metro areas, all airports together (the same figure appears on every airport pair in those cities). Click a route for the full check.</p>
        <div class="nat-table"><table><thead><tr><th class="n">#</th><th>Route</th><th>Best placed</th><th class="n">Last flown</th><th class="n">2018 city trips</th></tr></thead><tbody>${pickRows}</tbody></table></div><p class="more-row">${CSV_BTN}</p>
      </div>
      <div>
        <h3>Biggest routes today</h3>
        <div class="nat-table"><table><thead><tr><th>Route</th><th class="n">Passengers</th><th class="n">vs 2019</th><th class="n">Seats filled</th><th>Airlines</th></tr></thead><tbody>${routeRows}</tbody></table></div><p class="more-row">${CSV_BTN}</p>
      </div>
      <div>
        <h3>Routes lost since before COVID</h3>
        <p class="small">Flown regularly in ${esc(T.windows.before)}, not today.</p>
        <div class="nat-table"><table><thead><tr><th>Route</th><th class="n">Passengers then</th><th class="n">Now</th></tr></thead><tbody>${lostRows}</tbody></table></div><p class="more-row">${CSV_BTN}</p>
      </div>
    </div>
    <details class="cb-more"><summary>How the Canada–US picks were tested, and what this section can't tell you</summary>
      <p class="small">Each test froze the data, ranked every unserved Canada–US airport pair and checked which ones any airline was flying regularly two years later. Latest test (data to ${esc(last.test_window.split("– ")[1])}): top 20 picks launched ${fmtPct(last.p_at_20_model)}, against ${fmtPct(last.p_at_20_baseline)} for the rule of thumb (the busiest airports at both ends) and ${fmtPct(last.p_at_20_random, 1)} at random, from ${last.n_launched} launches among ${fmtInt(last.n_test)} pairs. Earlier test (data to ${esc(first.test_window.split("– ")[1])}): ${fmtPct(first.p_at_20_model)} against ${fmtPct(first.p_at_20_baseline)}: ${versus(first)}. That model could only learn from 2020–21, when travel across the border was restricted. With this few launches, both rates are rough.</p>
      <p class="small">No fares, costs or margins: Canadian airlines publish no route costs and the US ticket sample covers US airlines only. Statistics Canada stopped publishing city-pair trips after 2018, so those counts show demand before COVID, not today. Flights within Canada, and from Canada to other countries, get only a partial check in the Route Checker (each airport's traffic and the range check): there is no public route-level data for them.</p>
    </details>`;

  host.querySelectorAll("tr[data-a]").forEach((tr) => tr.addEventListener("click", () => onPick(tr.dataset.a, tr.dataset.b)));

  // downloads: the rows each table shows, values unformatted
  const [, pk, rt, lt] = host.querySelectorAll(".cb-grid > div");
  bindCSV(pk, "likely-next-routes", [["rank", (r) => T.picks.rows.indexOf(r) + 1], ["us_airport", P.us], ["us_city", (r) => city(D, r[P.us])],
    ["canada_airport", P.ca], ["canada_city", (r) => city(D, r[P.ca])], ["best_placed", P.best],
    ["last_flown_passengers_a_year", P.hist_pax], ["statcan_2018_city_trips", P.statcan_2018]], T.picks.rows.slice(0, 15));
  bindCSV(rt, "biggest-routes", [["us_airport", R.us], ["canada_airport", R.ca], ["passengers", R.pax], ["passengers_before_covid", R.pax_before],
    ["change_vs_before", (r) => chg(r[R.pax], r[R.pax_before])], ["seats_filled_share", R.lf],
    ["airlines", (r) => r[R.carriers].slice(0, 3).map((c) => c[0]).join("; ")]], T.routes.rows.slice(0, 15));
  bindCSV(lt, "routes-lost", [["us_airport", L.us], ["us_city", (r) => city(D, r[L.us])], ["canada_airport", L.ca], ["canada_city", (r) => city(D, r[L.ca])],
    ["passengers_then", L.pax_before], ["passengers_now", L.pax_now]], T.lost.rows.slice(0, 10));
}
