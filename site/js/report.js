// The "About this build" page and the model validation report. Every figure is read from the same
// data files the rest of the site uses (meta.json, checks.json, the world network and the ledgers),
// so neither page can drift from the model it describes.
import { esc, fmtInt, fmtPct, getJSON } from "./util.js";

const json = (u) => getJSON(u).catch(() => null);

async function common(D) {
  const [wn, chk, led, gled, hashes] = await Promise.all([json("data/global/network.json"), json("data/checks.json"),
    json("data/ledger/index.json"), json("data/ledger/global-index.json"), json("data/ledger/hashes.json")]);
  const agencies = wn ? new Set(wn.sources.map((s) => (s.startsWith("T100") ? "T100" : s))).size : null;
  return { wn, chk, led, gled, hashes, agencies };
}

/** About this build: four numbers, what the work shows, how it was built. */
export async function initAbout(D) {
  const { wn, chk, agencies } = await common(D);
  const m = D.meta, L = m.backtest.launch.folds.at(-1), e = m.effects;
  const tiles = [];
  if (wn) tiles.push([fmtInt(wn.n_published_all), `routes counted by ${agencies} official sources, matched into one database`, "method.html#m-data"]);
  tiles.push([fmtPct(L.p_at_20_model), `of the top new-route picks came true, against ${fmtPct(L.p_at_20_baseline)} for a rule of thumb, on years the model never saw`, "track-record.html"]);
  tiles.push(["To the dollar", "route-by-route revenue and cost add up to what each US airline reported to the government", "method.html#m-money"]);
  if (chk) tiles.push([fmtInt(chk.n), `automated data checks on every build; ${chk.check ? `${fmtInt(chk.check)} need attention` : "all passing"}`, "validation.html#v-mon"]);
  document.getElementById("about-proof").innerHTML = tiles.map(([big, txt, href]) =>
    `<li><a href="${href}"><b>${esc(big)}</b><span>${esc(txt)}</span></a></li>`).join("");
  if (wn) document.getElementById("ab-data").textContent =
    `Official passenger counts from ${agencies} transport ministries, regulators and Eurostat, plus airport timetables, matched airport by airport into one database of ${fmtInt(wn.n_published_all)} counted routes, with every source's window and freshness checked on each build.`;
  document.getElementById("ab-econ").textContent =
    `Route revenue and cost that add up to what each US airline reported to the government, and market effects measured by difference-in-differences on ${fmtInt(e.stimulation.n_treated)} airport pairs that gained a first nonstop: a first nonstop grows travel about ${fmtPct(Math.expm1(e.stimulation.effect))}, one more airline cuts fares about ${fmtPct(-Math.expm1(e.entry_fares_any.effect), 1)}.`;
  document.getElementById("ab-fcst").textContent =
    `Models scored on years and whole regions they never saw (top launch picks came true ${fmtPct(L.p_at_20_model)} of the time against ${fmtPct(L.p_at_20_baseline)} for a rule of thumb), and new picks frozen in public, with a hash, before airlines decide.`;
  if (chk) document.getElementById("ab-ai").textContent =
    `Written with Claude Code. Nothing ships unless all ${fmtInt(chk.n)} automated data checks and the test suite pass, and no number on the site is typed by hand.`;
}

// data-quality-audit classes: the number each verify check carries, in plain words
const CLASS = {
  "1": "Coverage against each source's own start date", "2": "Gaps and series that stop", "4": "Values at bounds",
  "6": "Date and price-level conventions", "7": "Recomputed by a second route and tied to source totals",
  "8": "Same number on every page, file and the database", "8b": "Same number on every page, file and the database",
  "9": "Freshness of every source", "11": "Source codes and names mapped from metadata",
  "12": "Invariants of the method", "13": "Rules tested across history", "14": "One source per published number, frozen lists unchanged",
  "16": "Ranges and percentages counted, not assumed", "17": "What each filter or match drops", "19": "Numbers inside images",
  "-": "Stated as not verifiable",
};

export async function initValidation(D) {
  const { wn, chk, led, gled, hashes, agencies } = await common(D);
  const m = D.meta, BL = m.backtest.launch.folds, BC = m.backtest.cut.folds, e = m.effects;
  const sb = m.sizing_backtest[m.sizing_backtest.chosen], pc = m.profit_calibration, g = m.global;
  const L = BL.at(-1), C = BC.at(-1);
  const foldRows = (label, F) => F.map((f, i) => `<tr><td>${i ? "" : label}</td><td>${esc(f.test_window)}</td><td>${fmtInt(f.n_test)}</td><td>${fmtInt(f.positives_test)}</td>
    <td><b>${fmtPct(f.p_at_20_model, 1)}</b></td><td>${fmtPct(f.p_at_20_baseline, 1)}</td><td>${f.model.ap.toFixed(3)}</td><td>${f.baseline.ap.toFixed(3)}</td><td>${f.gbm.ap.toFixed(3)}</td><td>${f.model.auc.toFixed(2)}</td></tr>`).join("");
  const band = (b) => `${fmtInt(b.n)} routes, ${fmtPct(b.within_band)} inside (range ${b.p10.toFixed(2)}× to ${b.p90.toFixed(2)}× the estimate)`;
  const pcRows = pc.bands.map((b, i) => `<tr><td>${i + 1}</td><td>${fmtInt(b.n)}</td><td>${fmtPct(b.made_money)}</td><td>${fmtPct(b.curve)}</td></tr>`).join("");

  // monitoring: every verify check, grouped by the class of error it guards against
  let monRows = "", monNote = "";
  if (chk?.items) {
    const by = new Map();
    for (const [cls, , st] of chk.items) {
      const k = CLASS[cls] || "Other";
      const r = by.get(k) || { n: 0, PASS: 0, INFO: 0, CHECK: 0 };
      r.n++; r[st] = (r[st] || 0) + 1; by.set(k, r);
    }
    monRows = [...by].sort((a, b) => b[1].n - a[1].n).map(([k, r]) =>
      `<tr><td>${esc(k)}</td><td>${fmtInt(r.n)}</td><td>${fmtInt(r.PASS)}</td><td>${fmtInt(r.INFO)}</td><td>${fmtInt(r.CHECK)}</td></tr>`).join("");
    monNote = `<details><summary>All ${fmtInt(chk.n)} checks by name</summary><ul class="small">${chk.items.map(([, name, st]) =>
      `<li>${esc(name)}: <b>${esc(st)}</b></li>`).join("")}</ul></details>`;
  }
  const usBook = led?.books?.[0], gBook = gled?.books?.[0];
  const ledRows = [
    usBook && `<tr><td>Airline launch picks, US and Canada–US (data to ${esc(usBook.data_through_label)})</td><td>${esc(usBook.published)}</td><td>${fmtInt((usBook.us?.length ?? usBook.us) + (usBook.canada?.length ?? usBook.canada) - usBook.n_withdrawn)} (${fmtInt(usBook.n_withdrawn)} withdrawn)</td><td>${esc(usBook.rule)}</td><td><code>${esc((hashes?.sha256?.[usBook.file] || "").slice(0, 12))}…</code></td></tr>`,
    gBook && `<tr><td>World region picks, from ${esc(gBook.data_year)} counts</td><td>${esc(gBook.published)}</td><td>${fmtInt(gBook.n)} (${fmtInt(gBook.n_withdrawn)} withdrawn)</td><td>${esc(gBook.rule)}</td><td><code>${esc((hashes?.sha256?.[gBook.file] || "").slice(0, 12))}…</code></td></tr>`,
  ].filter(Boolean).join("");
  const gbmWins = BL.filter((f) => f.gbm.ap > f.model.ap).length + BC.filter((f) => f.gbm.ap > f.model.ap).length;

  document.getElementById("validation-body").innerHTML = `
  <h3 id="v-use">1. Purpose and intended use</h3>
  <p><b>For:</b> showing which airline routes deserve a closer look and why: the passengers a nonstop could carry, what it would earn and cost, and how likely an airline in a given position is to start or drop it. Users are airport route-development teams, analysts, investors, journalists and students.</p>
  <p><b>Not for:</b> deciding to launch or cut a route, pricing, or any financial commitment. Airlines decide with private booking, fare and network data that this model does not have. Every page says the figures are estimates.</p>

  <h3 id="v-inv">2. Model inventory</h3>
  <table><thead><tr><th>Model</th><th>Type</th><th>Output</th><th>Where it is used</th></tr></thead><tbody>
    <tr><td>Launch</td><td>Logistic regression, airline fixed effects, ${fmtInt(m.models.launch.features.length)} standardized inputs</td><td>Chance an airline starts a route within two years</td><td>Airline plans, new routes, route checker</td></tr>
    <tr><td>Cut</td><td>Logistic regression, airline fixed effects</td><td>Chance an airline drops a route it flies</td><td>Route actions</td></tr>
    <tr><td>US demand</td><td>Poisson gravity model with airport fixed effects</td><td>Travellers between two US airports</td><td>New-route sizing</td></tr>
    <tr><td>World passengers</td><td>Gradient-boosted trees on gravity inputs (population, income, distance, connections), trained on ${fmtInt(g.training_routes)} counted routes</td><td>Yearly passengers if a nonstop ran, with an 80% range</td><td>World map, route checker, world and region lists</td></tr>
    <tr><td>Market effects</td><td>Difference-in-differences, bootstrap 90% ranges, over ${esc(e.spans.join(", ").replaceAll("->", "→"))}</td><td>What a first nonstop and one more airline do to traffic and fares</td><td>New-route sizing</td></tr>
    <tr><td>Route economics</td><td>Accounting allocation (not statistical), tied to each airline's filed Form 41 totals</td><td>Revenue, cost and margin of every US route</td><td>Every US page</td></tr>
    <tr><td>Chance of making money</td><td>Calibration curve read off ${fmtInt(pc.n)} real launches</td><td>Probability a new route makes money</td><td>New routes, route checker</td></tr>
  </tbody></table>

  <h3 id="v-data">3. Data and lineage</h3>
  <p>All inputs are public: the US Department of Transportation (T-100 flights, the DB1B 10% ticket sample, Form 41 airline accounts, Essential Air Service contracts), Statistics Canada and, for the world view, passenger counts from ${agencies ? fmtInt(agencies) : "seven"} official sources (the US DOT, the UK CAA, Eurostat, India's DGCA, Brazil's ANAC, Australia's BITRE and Taiwan's CAA), plus airport timetables. Each source's file, period and refresh are listed under <a href="method.html#m-data">Data sources</a>. Ingestion keeps the raw files; every transform is code in the public repository, and the database is published as a download so any figure can be traced back to its rows.</p>
  <p>Source quirks found and fixed are kept as named rules in the code (airport codes that changed, a regulator filing a city under a different airport, an agency listing only each airport's main partners), each with a check that fails if it recurs.</p>

  <h3 id="v-sound">4. Conceptual soundness</h3>
  <ul>
    <li><b>Why logistic regression for launch and cut.</b> Gradient-boosted trees scored higher on average precision in ${fmtInt(gbmWins)} of ${fmtInt(BL.length + BC.length)} tests (table below). The regression is kept because every pick can be explained by its inputs in plain words, the same coefficients run in the browser, and its top-20 picks beat the baseline in every test.</li>
    <li><b>Why trees for world passengers.</b> Outside the US there are fewer inputs per airport and the effects interact (distance with income, connections with population). The trees are judged only on whole regions they never saw (section 5); they are exported to run in the browser, and a check confirms browser and Python give the same numbers.</li>
    <li><b>Market effects are associations.</b> Airlines choose where to fly, so the difference-in-differences effects are not experiments. They are used because adding them made estimates closer to what launched routes really carried.</li>
    <li><b>Cuts must survive the cost split.</b> A route is marked Cut only if it fails every test under four ways of sharing out overhead cost, so the verdict does not hang on one allocation choice.</li>
  </ul>

  <h3 id="v-out">5. Outcomes analysis</h3>
  <p><b>Launch and cut models</b>, each trained only on data available at the test date and scored against what airlines did two years later:</p>
  <table><thead><tr><th></th><th>Test window</th><th>Candidates</th><th>Real events</th><th>Top-20 hit rate</th><th>Baseline</th><th>Avg precision</th><th>Baseline</th><th>Trees</th><th>AUC</th></tr></thead>
  <tbody>${foldRows("Launches", BL)}${foldRows("Cuts", BC)}</tbody></table>
  <p class="small">Baselines: launches, ${esc(L.baseline_name)}; cuts, ${esc(C.baseline_name)}.</p>
  <p><b>Sizing.</b> The ${fmtInt(sb.n)} routes airlines launched after ${esc(m.windows.test)} were sized with that window's data and compared with what they carried: the median estimate was ${fmtPct(Math.abs(Math.expm1(-sb.median_log_err)))} ${sb.median_log_err > 0 ? "below" : "above"} the real figure, but only ${fmtPct(sb.within_1_5x)} landed within 1.5 times of it. Routes estimated to make money did so ${fmtPct(sb.profitable_when_predicted)} of the time, against ${fmtPct(sb.profitable_when_not_predicted)} for routes estimated to lose.</p>
  <p><b>Chance of making money</b>, by band of estimated margin (lowest first): the share that really made money, and the fitted curve the site shows.</p>
  <table><thead><tr><th>Band</th><th>Routes</th><th>Made money</th><th>Curve</th></tr></thead><tbody>${pcRows}</tbody></table>
  <p><b>World passenger model</b>, tested by hiding whole regions (${esc(g.regions.join("; "))}) and predicting them: near regions ${band(g.bands.near)}; far regions ${band(g.bands.far)}.</p>

  <h3 id="v-mon">6. Ongoing monitoring</h3>
  <p>${chk ? `${fmtInt(chk.n)} automated checks run before every build is published: ${fmtInt(chk.pass)} pass, ${fmtInt(chk.info)} report a figure for a person to read, ${fmtInt(chk.check)} need attention.` : "Automated checks run before every build is published."} The monthly refresh publishes nothing unless every check and test passes; a source older than its own release cadence fails the build, and so does any closed-airspace rule not re-checked within 45 days.</p>
  ${monRows ? `<table><thead><tr><th>What the checks guard against</th><th>Checks</th><th>Pass</th><th>Report</th><th>Need attention</th></tr></thead><tbody>${monRows}</tbody></table>${monNote}` : ""}

  <h3 id="v-pre">7. Pre-registered forecasts</h3>
  <p>Backtests can be tuned after the fact, so picks are also frozen before the outcome exists. Each list is committed, attached to a GitHub release with its SHA-256 hash, and a check fails if the list ever changes. Withdrawals go in a separate file with the date and reason.</p>
  ${ledRows ? `<table><thead><tr><th>List</th><th>Published</th><th>Picks</th><th>Counts as a hit when</th><th>SHA-256</th></tr></thead><tbody>${ledRows}</tbody></table>` : ""}
  <p>Results appear on <a href="track-record.html">Track record</a> as new data arrives.</p>

  <h3 id="v-lim">8. Limitations</h3>
  <ul>
    <li>Single-route sizes are uncertain: only ${fmtPct(sb.within_1_5x)} of launched routes landed within 1.5 times of the estimate. The site leads with the chance of making money rather than the dollar figure for that reason.</li>
    <li>Launch picks are rare-event predictions: even the model's best launch fold hit ${fmtPct(Math.max(...BL.map((f) => f.p_at_20_model)))} in the top 20.</li>
    <li>Ticket fares are published about a year late; outside the US there is no public fare data, so fares and costs are estimated and labelled.</li>
    <li>No route-level data for airport fees, slots, crew bases or aircraft availability.</li>
    <li>Regions far from any counted data (much of Africa and Asia) rest on comparisons with routes elsewhere; their ranges are wider.</li>
    <li>The builder is also the validator. The code, data and checks are open so that anyone can repeat the tests.</li>
  </ul>

  <h3 id="v-chg">9. Change control</h3>
  <p>Every change is a commit in the <a href="https://github.com/ankitmishra01/route-radar">public repository</a>; the test suite runs in CI on each push, the monthly refresh runs every check before it publishes, and the database is published as a release download. Builds are deterministic: the same data gives the same numbers on the same machine. Method changes are recorded with the test results that justified them in the README and commit history.</p>
  <p class="small">Report generated from data dated ${esc(m.generated)}.</p>`;
}
