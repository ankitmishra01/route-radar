// Route Radar: bootstrap, Route Checker wiring, backtest + method sections.
import { MapView } from "./geo.js";
import { bindWhatIf, checkRoute, exploreFrom, exploreHtml, exploreTip, fillDatalist, resolveAirport } from "./checker.js";
import { initAirlines } from "./airlines.js";
import { initNational } from "./national.js";
import { esc, fmtInt, fmtMoney, fmtPct, hideTip, showTip } from "./util.js";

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
    bindWhatIf(panel);
    panel.scrollTop = 0;
    requestAnimationFrame(() => requestAnimationFrame(() => panel.classList.remove("entering")));
  }

  async function run(A, B, { example = false } = {}) {
    const my = ++busy;
    map.gLines.selectAll("*").remove();
    map.dimNetwork(true);
    panel.classList.add("entering");
    let html = checkRoute(D, A, B);
    if (example) html = `<p class="example-note">Example: one of the model's top picks for a route no airline flies today. Pick any two airports to check your own.</p>` + html;
    else history.replaceState(null, "", `#check=${A.i}-${B.i}`);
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
    map.dimNetwork(true);
    const recs = await exploreFrom(D, apt);
    if (my !== busy) return;
    map.fan(apt, recs, "rec-launch", exploreTip(D, apt));
    reveal(exploreHtml(D, apt, recs));
  });

  // Opening view: today's US network, then (unless a route was linked) a worked example.
  const [net, nat] = await Promise.all([d3.json("data/network.json"), d3.json("data/national.json")]);
  await map.fitUS(0);
  const shown = map.network(net.rows, D.apt);
  const m = location.hash.match(/^#check=([A-Z]{3})-([A-Z]{3})$/);
  if (m && D.apt.has(m[1]) && D.apt.has(m[2])) {
    from.value = m[1]; to.value = m[2];
    document.getElementById("route-form").requestSubmit();
    return;
  }
  // the model's most likely launch among those with a strong chance of making money
  const L = nat.launch.map((r) => Object.fromEntries(nat.launch_cols.map((c, i) => [c, r[i]])));
  // a route nobody flies today, so the example shows a full launch verdict
  const open = L.filter((r) => !D.pairs.served[`${r.a}-${r.b}`] && !D.pairs.served[`${r.b}-${r.a}`]);
  const pick = (open.length ? open : L).sort((x, y) => y.p_profit * y.prob - x.p_profit * x.prob)[0];
  if (!pick) return;
  await shown;
  await new Promise((r) => setTimeout(r, 500));
  if (busy === 0) run(D.apt.get(pick.a), D.apt.get(pick.b), { example: true });
}

/** Three reasons to trust the numbers, all read from the published data, none typed. */
async function initProof(D) {
  const [net, chk] = await Promise.all([d3.json("data/network.json"), d3.json("data/checks.json").catch(() => null)]);
  const L = D.meta.backtest.launch, C = D.meta.backtest.cut;
  const items = [
    [`${fmtPct(L.p_at_20_model, 0)} vs ${fmtPct(L.p_at_20_baseline, 0)}`,
      `of each airline's top 20 launch picks really launched two years later, against a simple baseline (cuts: ${fmtPct(C.p_at_20_model, 0)} vs ${fmtPct(C.p_at_20_baseline, 0)})`, "#backtest"],
    ["To the dollar", "route revenue and costs add up to what each airline reported to the US government", "#method"],
    [fmtInt(net.n_routes), `airport pairs flown by ${fmtInt(Object.keys(D.meta.brand_profile).length)} airlines, priced route by route${chk ? `, with ${fmtInt(chk.n)} automated data checks on every build` : ""}`, "#method"],
  ];
  document.getElementById("proof-list").innerHTML = items.map(([big, txt, href]) =>
    `<li><a href="${href}"><b>${esc(big)}</b><span>${esc(txt)}</span></a></li>`).join("");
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

  const folds = (k) => bt[k].folds || [];
  if (folds("launch").length > 1) {
    const row = (k, f) => `<tr><td>${k === "launch" ? "Launch" : "Cut"}</td><td>${esc(f.test_window)}</td><td>${esc(f.outcome_window)}</td><td class="n">${fmtPct(f.p_at_20_model)}</td><td class="n">${fmtPct(f.p_at_20_baseline)}</td><td class="n">${fmtPct(f.p_at_20_random)}</td><td class="n">${f.model.ap.toFixed(3)}</td><td class="n">${f.model.auc.toFixed(2)}</td></tr>`;
    document.getElementById("bt-folds").innerHTML = `<h3>Every test year</h3>
      <p class="small">Each test froze the data at one date and trained only on outcomes known by then. The headline numbers above are the latest test. ${esc(folds("launch")[0].test_window)} was the COVID recovery year, when networks were rebuilt, so it is the harder test.</p>
      <table class="carrier-table"><thead><tr><th>Picks</th><th>Data frozen at</th><th>Checked against</th><th class="n">Top-20 hit rate</th><th class="n">Baseline</th><th class="n">Random</th><th class="n">Avg. precision</th><th class="n">AUC</th></tr></thead>
      <tbody>${["launch", "cut"].flatMap((k) => folds(k).map((f) => row(k, f))).join("")}</tbody></table>`;
  }
  drawCalibration(bt);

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

// Calibration: does a 10% score mean 10% of such routes really launched (or were cut)?
function drawCalibration(bt) {
  const host = document.getElementById("bt-calib");
  if (!host || !bt.launch.calibration) return;
  host.innerHTML = `<h3>When the model says 10%, is it 10%?</h3>
    <p class="small">Test-year candidates split into ten equal groups by score. Each dot is one group: its average score against the share that really happened. Dots on the dashed line mean the scores can be read as probabilities.</p>
    <div class="calib"><div id="calib-launch"></div><div id="calib-cut"></div></div>`;
  for (const [kind, color, title] of [["launch", "var(--launch)", "Launch picks"], ["cut", "var(--cut)", "Cut picks"]]) {
    const rows = bt[kind].calibration;
    const W = 340, H = 260, m = { t: 26, r: 12, b: 40, l: 46 };
    const max = Math.max(d3.max(rows, (r) => Math.max(r.pred, r.obs)) * 1.08, 0.02);
    const x = d3.scaleLinear([0, max], [m.l, W - m.r]).nice(), y = d3.scaleLinear([0, max], [H - m.b, m.t]).nice();
    const top = Math.min(x.domain()[1], y.domain()[1]);
    const svg = d3.select(`#calib-${kind}`).append("svg").attr("viewBox", `0 0 ${W} ${H}`)
      .attr("role", "img").attr("aria-label", `${title}: predicted vs observed rate by score decile`);
    svg.append("text").attr("x", m.l).attr("y", 14).attr("font-weight", 600).attr("fill", "var(--ink)").text(title);
    svg.append("g").attr("class", "grid").selectAll("line").data(y.ticks(4)).join("line")
      .attr("x1", m.l).attr("x2", W - m.r).attr("y1", y).attr("y2", y);
    svg.append("g").attr("class", "axis").attr("transform", `translate(0,${H - m.b})`)
      .call(d3.axisBottom(x).ticks(4).tickFormat(d3.format(".0%")));
    svg.append("g").attr("class", "axis").attr("transform", `translate(${m.l},0)`)
      .call(d3.axisLeft(y).ticks(4).tickFormat(d3.format(".0%")));
    svg.append("text").attr("class", "axis").attr("x", W - m.r).attr("y", H - 6).attr("text-anchor", "end")
      .attr("font-size", 12).attr("fill", "var(--ink-2)").text("Model score");
    svg.append("text").attr("x", m.l + 4).attr("y", m.t + 2).attr("font-size", 12).attr("fill", "var(--ink-2)").text("Really happened");
    svg.append("line").attr("x1", x(0)).attr("y1", y(0)).attr("x2", x(top)).attr("y2", y(top))
      .attr("stroke", "var(--ink-3)").attr("stroke-dasharray", "4 4").attr("stroke-width", 1.5);
    svg.append("path").datum(rows).attr("fill", "none").attr("stroke", color).attr("stroke-width", 2)
      .attr("d", d3.line((r) => x(r.pred), (r) => y(r.obs)));
    svg.append("g").selectAll("circle").data(rows).join("circle")
      .attr("cx", (r) => x(r.pred)).attr("cy", (r) => y(r.obs)).attr("r", 4.5)
      .attr("fill", color).attr("stroke", "var(--land)").attr("stroke-width", 2);
    svg.append("g").selectAll("circle").data(rows).join("circle")  // larger hit targets
      .attr("cx", (r) => x(r.pred)).attr("cy", (r) => y(r.obs)).attr("r", 12).attr("fill", "transparent")
      .on("mousemove", (ev, r) => showTip(ev, `<b>Group ${r.decile} of 10</b><br>Average score ${fmtPct(r.pred, 1)}<br>Really happened ${fmtPct(r.obs, 1)} (${fmtInt(r.hits)} of ${fmtInt(r.n)})`))
      .on("mouseleave", hideTip);
    const tbl = `<details><summary class="small">Table</summary><table class="carrier-table"><thead><tr><th>Group</th><th class="n">Avg. score</th><th class="n">Happened</th><th class="n">Routes</th></tr></thead><tbody>${rows.map((r) =>
      `<tr><td>${r.decile}</td><td class="n">${fmtPct(r.pred, 1)}</td><td class="n">${fmtPct(r.obs, 1)}</td><td class="n">${fmtInt(r.n)}</td></tr>`).join("")}</tbody></table></details>`;
    document.getElementById(`calib-${kind}`).insertAdjacentHTML("beforeend", tbl);
  }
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
    <li><b>Costs and revenue:</b> each airline's quarterly domestic profit and loss (Form 41 Schedule P-1.2) and its aircraft operating costs and airborne hours by aircraft type (Schedule P-5.2).</li>
    <li><b>Subsidies:</b> the DOT's Essential Air Service reports (November 2026), which list every subsidized small-community contract, its carrier, hub and annual payment.</li>
    <li><b>International:</b> BTS T-100 International Segment (all airlines) for the Route Checker.</li>
    <li><b>Airports:</b> OurAirports.</li>
  </ul>
  <h3>Route economics</h3>
  <p>Revenue per route is passengers × the average fare on that flight leg. Connecting fares are split across legs by distance, and revenue is scaled so each airline's routes add up to the domestic revenue it reported, less any government subsidy (shown separately).</p>
  <p>Cost has two parts. Flying cost is the route's airborne hours, by operator and aircraft type, times what that operator reports it costs to fly that type for an hour (fuel, crew, maintenance and aircraft ownership). Regional partner flights use the regional's own filing. The rest of the airline's reported expenses is split by seats flown (landing fees and ground handling, which scale with aircraft size), passengers (service and sales) and seat-miles (general overhead), using the airline's own expense lines. Route costs therefore add up to the reported total to the dollar, and small planes and short flights cost what their aircraft really cost. For an aircraft size an airline does not fly, cost per hour follows a curve fitted across ${fmtInt(m.cost_curve.n_types)} aircraft types.</p>
  <p>Each route also shows its <b>connecting revenue</b>: the fares its connecting passengers pay for their other flights. Cutting a feeder can lose that too, so Route Radar only recommends a cut when that revenue is smaller than the route's loss. Every margin is an estimate, but the totals tie to each airline's real result:</p>
  <table><thead><tr><th>Airline</th><th>Routes</th><th>Cost per seat-mile</th><th>Reported margin</th><th>Sum of route estimates</th></tr></thead><tbody>${airlines}</tbody></table>
  <p class="small">Small differences come from routes outside the regular-route list (occasional and charter flying). Margins here are before subsidies. Fares lag traffic: BTS publishes the ticket sample about a year late, so today's network (${esc(m.windows.live)}) is priced with fares from Jul 2024 – Jun 2025, the latest available. Market fares shown in the Route Checker are moved to today's price level with the consumer price index for airline fares (×${m.fare_cpi.factor.toFixed(3)}); route revenue needs no such factor because it is matched to what each airline reported for the year.</p>
  <h3>Demand model</h3>
  <p>A Poisson gravity model with airport fixed effects predicts travel between every airport pair from the size of each airport's market and the distance between them. It also asks how much more traffic pairs with nonstop service carry: about ${Math.exp(g.nonstop_share).toFixed(1)} times as much as similar pairs without one. That is an association, not the boost a new flight would create, because airlines put nonstops where demand already is. The launch model therefore treats it as one signal among many and learns how much weight to give it.</p>
  <h3>Launch and cut models</h3>
  <p>Two logistic regressions: one learns which unserved routes airlines start flying within two years, the other which flown routes they drop. They were tested ${m.folds.length} times, each time trained only on what was known at the test date (${m.folds.map((f) => `${esc(f.train.join(", "))} → ${esc(f.test)}`).join("; ")}), and today's picks use every labelled year. Every pick lists the factors that pushed it up, and the same coefficients run in your browser for the Route Checker.</p>
  <h3>What a new route would earn</h3>
  <p>Passengers come from a model fitted on routes flown today. Two effects are then measured from history by comparing pairs that gained service with similar pairs (same distance band and market size) that did not, over ${esc(m.effects.spans.join(", ").replaceAll("->", "→"))}:</p>
  <ul>
    <li>When a pair gets its first nonstop, travel between the two airports grows by about ${fmtPct(Math.expm1(m.effects.stimulation.effect))} more than on similar pairs (90% range ${fmtPct(Math.expm1(m.effects.stimulation.lo))}–${fmtPct(Math.expm1(m.effects.stimulation.hi))}, ${fmtInt(m.effects.stimulation.n_treated)} pairs).</li>
    <li>When one more airline joins a route, travel grows by ${fmtPct(Math.expm1(m.effects.entry_pax_any.effect))} and average fares fall by ${fmtPct(-Math.expm1(m.effects.entry_fares_any.effect))} (${fmtPct(-Math.expm1(m.effects.entry_fares_low_cost.effect))} when the newcomer is a low-cost airline, ${fmtPct(-Math.expm1(m.effects.entry_fares_network.effect))} for a network airline).</li>
  </ul>
  <p>These are associations corrected for size and distance, not experiments: airlines choose where to fly. They were kept because they made the estimates more accurate on real launches. Tested on the ${fmtInt(m.sizing_backtest.plain.n)} routes airlines launched after the ${esc(m.windows.test || "")} window, the plain model put passengers ${fmtPct(-Math.expm1(-m.sizing_backtest.plain.median_log_err))} too low on the median route; with the two effects, ${fmtPct(Math.abs(Math.expm1(-m.sizing_backtest[m.sizing_backtest.chosen].median_log_err)))} ${m.sizing_backtest[m.sizing_backtest.chosen].median_log_err > 0 ? "too low" : "too high"}. Single routes vary a lot: only ${fmtPct(m.sizing_backtest[m.sizing_backtest.chosen].within_1_5x)} of estimates were within 1.5× of what the route carried. Routes estimated to make money did so ${fmtPct(m.sizing_backtest[m.sizing_backtest.chosen].profitable_when_predicted)} of the time, against ${fmtPct(m.sizing_backtest[m.sizing_backtest.chosen].profitable_when_not_predicted)} for routes estimated to lose. The <b>chance it makes money</b> shown for each new route is measured, not simulated: a curve fitted on those launches gives the share of routes with a similar estimated margin that made money (from ${fmtPct(m.profit_calibration.bands[0].made_money)} for the most negative estimates to ${fmtPct(m.profit_calibration.bands.at(-1).made_money)} for the most positive).</p>
  <p>A new nonstop also takes travellers who today connect on the same airline. Their connecting tickets are counted as lost from its other flights, with half of the freed seats assumed resold (${fmtPct(m.recapture_resale)}, an assumption), and the best-new-routes list only keeps routes that still make money after that. Routes are also ranked by <b>margin per airborne hour</b>, because aircraft time, not seats, is what an airline is short of when it chooses where to fly. LaGuardia (1,500 miles, Denver excepted) and Reagan National (1,250 miles) have federal perimeter rules, so routes beyond them are never suggested. JFK, LaGuardia and Reagan National are slot-controlled; the cost of buying or moving slots is not included.</p>
  <h3>Which routes to cut</h3>
  <p>Each flown route gets one action: Keep, Trim (profitable over the year, loses money in some months), Reprice (fills well but the fare is too low), Watch, Cut or EAS (federally subsidized). A route is marked Cut only if it loses money every month it flies, needs far more seats sold than it fills, its connecting revenue does not cover the loss, its cut score is in the airline's top quarter, and all of that still holds under four ways of splitting overhead costs: the airline's own expense lines, everything by seats, everything by passengers and everything by seat-miles. Routes that fail under only some of them are marked Watch.</p>
  <h3>Timing</h3>
  <p>For routes flown today, monthly passengers, seats and costs show which months lose money. For new routes, Route Radar combines the monthly demand pattern at both airports.</p>
  <h3>Limits</h3>
  <ul>
    <li>Flying cost uses each airline's reported cost per hour for each aircraft type; overheads are airline-wide rates. Airport-specific fees and crew bases are not modelled.</li>
    <li>Slot, gate and aircraft-availability limits are not priced (perimeter rules are applied).</li>
    <li>Estimates for a single new route are uncertain: see the backtest above. Use the chance of profit, not the margin alone.</li>
    <li>International checks use observed traffic and aircraft range only.</li>
    <li>Essential Air Service subsidies are matched to the contracted airport and hub. Contracts flown by commuter airlines outside the 13 airlines here (Cape Air under its own contracts, Contour, Southern, the Alaska bush carriers) are not modelled.</li>
    <li>Connecting revenue assumes connecting passengers would be lost with the route. Some would rebook on another flight of the same airline, so it is an upper bound.</li>
    <li>New routes are costed on at least ${D.meta.min_weekly_rt} round trips a week on the airline's average-size aircraft, so thin markets carry the cost of their empty seats.</li>
  </ul>
  <h3>Database</h3>
  <p>Every table behind this site (monthly traffic, route economics, candidates, recommendations, backtest) is in one DuckDB file you can open from Python, R or SQL. See the repository README.</p>`;
}

(async function main() {
  try {
    const D = await loadData();
    await initChecker(D);
    initNational(D, (a, b) => {
      document.getElementById("from").value = a;
      document.getElementById("to").value = b || "";
      document.getElementById("checker").scrollIntoView();
      if (b) document.getElementById("route-form").requestSubmit();
      else document.getElementById("to").focus();  // an airport: pick where to fly
    });
    initProof(D);
    initBacktest(D);
    initMethod(D);
    await initAirlines(D, loadBrand);
  } catch (err) {
    console.error(err);
    document.querySelector(".plotter").insertAdjacentHTML("beforeend",
      `<p class="small">The data didn't load (${esc(err.message)}). Reload the page; if it keeps failing, the data files are missing from this deployment.</p>`);
  }
})();
