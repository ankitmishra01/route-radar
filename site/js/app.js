// Route Radar: bootstrap, Route Checker wiring, backtest + method sections.
import { MapView } from "./geo.js";
import { checkRoute, exploreFrom, exploreHtml, exploreTip, fillDatalist, resolveAirport } from "./checker.js";
import { initAirlines } from "./airlines.js";
import { esc, fmtInt, fmtPct } from "./util.js";

const brandCache = new Map();
const loadBrand = (b) => {
  if (!brandCache.has(b)) brandCache.set(b, d3.json(`data/brands/${b}.json`));
  return brandCache.get(b);
};

async function loadData() {
  const [meta, airports, pairs, intl] = await Promise.all([
    d3.json("data/meta.json"), d3.json("data/airports.json"), d3.json("data/pairs.json"), d3.json("data/intl.json"),
  ]);
  const D = { meta, airports, pairs, intl };
  D.apt = new Map(airports.map((a) => [a.i, a]));
  const ci = Object.fromEntries(pairs.cols.map((c, i) => [c, i]));
  D.pairIndex = new Map(pairs.rows.map((r) => [`${r[ci.a]}-${r[ci.b]}`,
    { od: r[ci.od], mkt: r[ci.mkt], ns: r[ci.ns], fare: r[ci.fare], gc: r[ci.gc], grav: r[ci.grav], nb: r[ci.nb], ps: r[ci.ps] }]));
  D.prevSet = Object.fromEntries(Object.entries(pairs.prev).map(([b, v]) => [b, new Set(v)]));
  D.served = new Set(Object.values(pairs.brand_apts).flatMap((o) => Object.keys(o)));
  D.intlApts = new Set(intl.flatMap((r) => [r[0], r[1]]));
  // country names for every ISO code (the BTS names cover only countries with US flights)
  const dn = new Intl.DisplayNames(["en"], { type: "region" });
  D.countryName = new Proxy({}, { get: (_, code) => { try { return dn.of(String(code)); } catch { return String(code); } } });
  return D;
}

async function initChecker(D) {
  const map = await new MapView(document.getElementById("checker-map"), { kind: "world" }).init();
  fillDatalist(D);
  const panel = document.getElementById("verdict");
  const from = document.getElementById("from"), to = document.getElementById("to");
  const exploreBtn = document.getElementById("explore-btn");
  let busy = 0;

  async function reveal(html) {
    panel.hidden = false;
    panel.classList.add("entering");
    panel.innerHTML = html;
    panel.scrollTop = 0;
    requestAnimationFrame(() => requestAnimationFrame(() => panel.classList.remove("entering")));
  }

  async function run(A, B) {
    const my = ++busy;
    map.gLines.selectAll("*").remove();
    panel.classList.add("entering");
    const html = checkRoute(D, A, B);
    history.replaceState(null, "", `#check=${A.i}-${B.i}`);
    exploreBtn.hidden = false;
    document.getElementById("explore-apt").textContent = A.i;
    exploreBtn.dataset.apt = A.i;
    await map.course(A, B);
    if (my === busy) reveal(html);
  }

  document.getElementById("route-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const A = resolveAirport(D, from.value), B = resolveAirport(D, to.value);
    if (!A || !B) {
      reveal(`<div class="route-name">Airport not found</div><p>Type a three-letter code such as JFK, or a city name such as Nashville.${!A ? ` “${esc(from.value)}” did not match.` : ""}${!B ? ` “${esc(to.value)}” did not match.` : ""}</p>`);
      return;
    }
    if (A.i === B.i) { reveal(`<div class="route-name">Pick two different airports</div>`); return; }
    from.value = `${A.i} · ${A.c || ""}`;
    to.value = `${B.i} · ${B.c || ""}`;
    run(A, B);
  });
  document.querySelector(".try").addEventListener("click", (e) => {
    const p = e.target.closest(".chip")?.dataset.pair;
    if (!p) return;
    const [a, b] = p.split("-");
    from.value = a; to.value = b;
    document.getElementById("route-form").requestSubmit();
  });
  exploreBtn.addEventListener("click", async () => {
    const apt = D.apt.get(exploreBtn.dataset.apt);
    const my = ++busy;
    map.gTop.selectAll("*").remove();
    map.gLabels.selectAll("*").remove();
    map.clearRenderers();
    const recs = await exploreFrom(D, apt);
    if (my !== busy) return;
    map.fan(apt, recs, "rec-launch", exploreTip(D, apt));
    reveal(exploreHtml(D, apt, recs));
  });

  const m = location.hash.match(/^#check=([A-Z]{3})-([A-Z]{3})$/);
  if (m && D.apt.has(m[1]) && D.apt.has(m[2])) {
    from.value = m[1]; to.value = m[2];
    document.getElementById("route-form").requestSubmit();
  }
}

function initBacktest(D) {
  const bt = D.meta.backtest, pk = D.meta.p_at_20 || {};
  document.getElementById("bt-sub").textContent =
    `We froze the data at ${bt.launch.test_window}, asked the model for each airline's picks, then checked what each airline was actually flying in ${bt.launch.outcome_window}. The model never saw anything after ${bt.launch.test_window.split("– ")[1]}.`;
  const chart = (kind, title, desc, baseName) => {
    const rows = [
      ["Route Radar model", pk[kind]?.model, "model"],
      [baseName, pk[kind]?.baseline, "base"],
      ["Random pick", pk[kind]?.random, "rand"],
    ];
    const max = Math.max(...rows.map((r) => r[1] || 0), 0.05);
    return `<div class="bt-chart"><h3>${esc(title)}</h3><p>${esc(desc)}</p>
      ${rows.map(([lab, v, cls]) => `<div class="bt-row ${cls}"><span class="lab">${esc(lab)}</span>
        <span class="track"><span class="fill" style="display:block;width:${(100 * (v || 0)) / max}%"></span></span>
        <span class="val">${fmtPct(v)}</span></div>`).join("")}
      <p class="small">Ranking quality across all ${fmtInt(bt[kind].n_test)} candidates: average precision ${bt[kind].model.ap.toFixed(3)} for the model vs ${bt[kind].baseline.ap.toFixed(3)} for the baseline and ${bt[kind].random.ap.toFixed(3)} at random. ${bt[kind].gbm.ap > bt[kind].model.ap
        ? `A gradient-boosted tree model scored slightly higher (${bt[kind].gbm.ap.toFixed(3)}). Route Radar keeps the logistic model because every pick can be explained and the same model runs in your browser.`
        : `A gradient-boosted tree model scored ${bt[kind].gbm.ap.toFixed(3)}, no better, so the simpler, explainable model was kept.`}</p></div>`;
  };
  document.getElementById("bt-charts").innerHTML =
    chart("launch", "Launch picks that really launched", "Share of each airline's top 20 launch picks it was flying regularly two years later.", "Biggest unserved markets") +
    chart("cut", "Cut picks that really were cut", "Share of each airline's top 20 cut picks it had dropped two years later.", "Emptiest routes");

  Promise.all(D.meta.airlines.map((a) => loadBrand(a.brand))).then((files) => {
    const blocks = files.map((f) => {
      const hits = f.backtest.launch.filter((x) => x.rank <= 10);
      const n = hits.filter((x) => x.hit).length;
      return { name: f.summary.name, n, hits };
    }).sort((a, b) => b.n - a.n).slice(0, 6);
    document.getElementById("bt-hits").innerHTML = `<div style="grid-column:1/-1"><h3>Top 10 launch picks from ${esc(bt.launch.test_window)}, and what happened</h3><p class="small">✓ = the airline was flying it regularly by ${esc(bt.launch.outcome_window)}.</p></div>` +
      blocks.map((b) => `<div><h3>${esc(b.name)}: ${b.n} of 10</h3><ol>${b.hits.map((h) =>
        `<li>${esc(h.a)}–${esc(h.b)} ${h.hit ? '<span class="hitmark">✓ launched</span>' : '<span class="missmark">not yet</span>'}</li>`).join("")}</ol></div>`).join("");
  });
}

function initMethod(D) {
  const m = D.meta, g = m.gravity[Object.keys(m.gravity).pop()];
  const airlines = m.airlines.map((a) => {
    const est = a.rev - a.cost, rep = a.reported_rev - a.reported_exp;
    return `<tr><td>${esc(a.name)}</td><td>${fmtInt(a.routes)}</td><td>${(a.casm).toFixed(1)}¢</td><td>${fmtPct(rep / a.reported_rev, 1)}</td><td>${fmtPct(est / a.rev, 1)}</td></tr>`;
  }).join("");
  document.getElementById("method-body").innerHTML = `
  <p>Route Radar is an open model of the US domestic airline network. It reads public US Department of Transportation data, estimates what every route earns, and learns from history which routes airlines launch and which they drop.</p>
  <h3>Data</h3>
  <ul>
    <li><b>Flights:</b> BTS T-100 Domestic Segment, every month since January 2019: seats, passengers and departures for every airline and airport pair. Regional partners such as SkyWest are credited to the airline that sells their seats.</li>
    <li><b>Tickets and fares:</b> BTS DB1B, a 10% sample of all domestic tickets, giving true origin-to-destination demand (including travellers who connect today) and fares.</li>
    <li><b>Costs and revenue:</b> each airline's quarterly domestic profit and loss filed on Form 41 Schedule P-1.2.</li>
    <li><b>International:</b> BTS T-100 International Segment (all airlines) for the Route Checker.</li>
    <li><b>Airports:</b> OurAirports.</li>
  </ul>
  <h3>Route economics</h3>
  <p>Revenue per route is passengers × the average fare on that flight leg. Connecting fares are split across legs by distance. Cost is seat-miles × the airline's cost per seat-mile, adjusted because short flights cost more per mile (cost per mile ∝ distance<sup>${m.stage_elasticity}</sup>). Both are scaled so each airline's routes add up to the domestic revenue and operating expenses it reported. Every route margin is therefore an estimate, but the total ties to the airline's real result:</p>
  <table><thead><tr><th>Airline</th><th>Routes</th><th>Cost per seat-mile</th><th>Reported margin</th><th>Sum of route estimates</th></tr></thead><tbody>${airlines}</tbody></table>
  <p class="small">Small differences come from routes outside the regular-route list (occasional and charter flying). Fares lag traffic: BTS publishes the ticket sample about a year late, so today's network (${esc(m.windows.live)}) is priced with fares from Jul 2024 – Jun 2025, the latest available.</p>
  <h3>Demand model</h3>
  <p>A Poisson gravity model with airport fixed effects predicts travel between every airport pair from the size of each airport's market and the distance between them. It also asks how much more traffic pairs with nonstop service carry: about ${Math.exp(g.nonstop_share).toFixed(1)} times as much as similar pairs without one. That is an association, not the boost a new flight would create, because airlines put nonstops where demand already is. The launch model therefore treats it as one signal among many and learns how much weight to give it.</p>
  <h3>Launch and cut models</h3>
  <p>Two logistic regressions: one learns which unserved routes airlines start flying within two years, the other which flown routes they drop. Training uses ${esc(m.windows.train.join(", "))}, testing uses ${esc(m.windows.test)}, and today's picks use all of it. Every pick lists the factors that pushed it up, and the same coefficients run in your browser for the Route Checker.</p>
  <h3>Timing</h3>
  <p>For routes flown today, monthly passengers, seats and costs show which months lose money. For new routes, Route Radar combines the monthly demand pattern at both airports.</p>
  <h3>Limits</h3>
  <ul>
    <li>Costs are airline averages adjusted for distance, not each route's real costs (airport fees, aircraft type and crew bases vary).</li>
    <li>No airport slot, gate or aircraft-availability limits.</li>
    <li>Revenue for connecting passengers is credited only to the flight leg they ride; the network value of feeding a hub is not counted.</li>
    <li>International checks use observed traffic and aircraft range only.</li>
    <li>Federal subsidies are not counted. Routes to small communities under the Essential Air Service program (for example Adak, Alaska, and Waterloo, Iowa) receive a DOT payment that is not in ticket revenue, so they look worse here than they are.</li>
    <li>New routes are costed on at least ${D.meta.min_weekly_rt} round trips a week on the airline's average-size aircraft, so thin markets carry the cost of their empty seats.</li>
  </ul>
  <h3>Database</h3>
  <p>Every table behind this site (monthly traffic, route economics, candidates, recommendations, backtest) is in one DuckDB file you can open from Python, R or SQL. See the repository README.</p>`;
}

(async function main() {
  try {
    const D = await loadData();
    await initChecker(D);
    initBacktest(D);
    initMethod(D);
    await initAirlines(D, loadBrand);
  } catch (err) {
    console.error(err);
    document.querySelector(".plotter").insertAdjacentHTML("beforeend",
      `<p class="small">The data didn't load (${esc(err.message)}). Reload the page; if it keeps failing, the data files are missing from this deployment.</p>`);
  }
})();
