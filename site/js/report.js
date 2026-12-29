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
    <li><b>Why logistic regression for launch and cut.</b> Gradient-boosted trees scored higher on average precision in ${fmtInt(gbmWins)} of ${fmtInt(BL.length + BC.length)} tests (table below). A tree model with the same direction rules as the explanations is run as a formal challenger every build, under a rule fixed in advance: it replaces the regression only if its whole 95% interval for the top-20 hit rate sits above the regression's. It has not met that rule (see <a href="#v-unc">Uncertainty and model selection</a>), and the regression keeps two advantages: every pick can be explained by its inputs in plain words, and the same coefficients run in the browser.</li>
    <li><b>Why trees for world passengers.</b> Outside the US there are fewer inputs per airport and the effects interact (distance with income, connections with population). The trees are judged only on whole regions they never saw (section 5); they are exported to run in the browser, and a check confirms browser and Python give the same numbers.</li>
    <li><b>Market effects are associations.</b> Airlines choose where to fly, so the difference-in-differences effects are not experiments. They are used because adding them made estimates closer to what launched routes really carried.</li>
    <li><b>Cuts must survive the cost split.</b> A route is marked Cut only if it fails every test under four ways of sharing out overhead cost, so the verdict does not hang on one allocation choice.</li>
  </ul>

  <h3 id="v-out">5. Outcomes analysis</h3>
  <p><b>Launch and cut models</b>, each trained only on data available at the test date and scored against what airlines did two years later:</p>
  <table><thead><tr><th></th><th>Test window</th><th>Candidates</th><th>Real events</th><th>Top-20 hit rate</th><th>Baseline</th><th>Avg precision</th><th>Baseline</th><th>Trees</th><th>AUC</th></tr></thead>
  <tbody>${foldRows("Launches", BL)}${foldRows("Cuts", BC)}</tbody></table>
  <p class="small">Baselines: launches, ${esc(L.baseline_name)}; cuts, ${esc(C.baseline_name)}.</p>
  ${m.evaluation ? uncertainty(m.evaluation) : ""}
  <p><b>Sizing.</b> The ${fmtInt(sb.n)} routes airlines launched after ${esc(m.windows.test)} were sized with that window's data and compared with what they carried: the median estimate was ${fmtPct(Math.abs(Math.expm1(-sb.median_log_err)))} ${sb.median_log_err > 0 ? "below" : "above"} the real figure, but only ${fmtPct(sb.within_1_5x)} landed within 1.5 times of it. Routes estimated to make money did so ${fmtPct(sb.profitable_when_predicted)} of the time, against ${fmtPct(sb.profitable_when_not_predicted)} for routes estimated to lose.</p>
  ${m.pax_interval ? (() => { const pi = m.pax_interval; return `<p><b>Passenger ranges.</b> Every US new-route estimate on the site carries an 80% range from split conformal prediction: the past errors of the same sizing method, log(carried ÷ estimated), set the range's width. Calibrated on the ${fmtInt(pi.calibration.n)} routes launched after ${esc(yr(pi.calibration.window))} and then checked on the ${fmtInt(pi.test.n)} launched after ${esc(yr(pi.test.window))}, which the calibration never saw, the range held the real figure for <b>${fmtPct(pi.test.coverage)}</b> of them (target 80%). The live range pools both sets: from ${Math.exp(pi.live.lo).toFixed(2)} to ${Math.exp(pi.live.hi).toFixed(2)} times the estimate.</p>`; })() : ""}
  ${m.effects_diagnostics ? causal(m.effects_diagnostics, m.effects) : ""}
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


// ---------- section 5b: intervals, calibration, ablations, challenger (meta.evaluation) ----------
const yr = (y) => `Oct ${y - 1} – Sep ${y}`;
const pct = (x) => fmtPct(x, 1);
const ci = (c) => `${pct(c.value)} <span class="small">(${pct(c.lo)} to ${pct(c.hi)})</span>`;
const pts = (c) => `${c.value >= 0 ? "+" : ""}${(c.value * 100).toFixed(1)} pts <span class="small">(${(c.lo * 100).toFixed(1)} to ${(c.hi * 100).toFixed(1)})</span>`;
const NAMES = { launch: "Launches", cut: "Cuts" };

function reliabilitySvg(R, label) {
  const W = 300, H = 210, P = 34, max = Math.max(...R.flatMap((r) => [r.predicted, r.observed])) * 1.08 || 1;
  const x = (v) => P + (v / max) * (W - P - 10), y = (v) => H - P - (v / max) * (H - P - 10);
  const tick = [0, max / 2, max].map((v) => `<text x="${x(v)}" y="${H - P + 14}" text-anchor="middle">${fmtPct(v, 1)}</text>
    <text x="${P - 4}" y="${y(v) + 3}" text-anchor="end">${fmtPct(v, 1)}</text>`).join("");
  const dots = R.map((r) => `<circle cx="${x(r.predicted).toFixed(1)}" cy="${y(r.observed).toFixed(1)}" r="4" fill="var(--launch)" stroke="var(--paper)" stroke-width="2"><title>Predicted ${fmtPct(r.predicted, 2)}, happened ${fmtPct(r.observed, 2)} (${fmtInt(r.n)} routes)</title></circle>`).join("");
  return `<figure class="rel"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}: predicted versus observed rate in ten equal-size groups" style="max-width:${W}px;width:100%;font-size:10px;fill:var(--ink-2)">
    <line x1="${x(0)}" y1="${y(0)}" x2="${x(max)}" y2="${y(max)}" stroke="var(--rule)" stroke-width="1.5" stroke-dasharray="4 3"/>
    <line x1="${P}" y1="${H - P}" x2="${W - 10}" y2="${H - P}" stroke="var(--rule)"/><line x1="${P}" y1="10" x2="${P}" y2="${H - P}" stroke="var(--rule)"/>
    ${tick}${dots}
    <text x="${(W + P) / 2}" y="${H - 4}" text-anchor="middle">predicted chance</text>
    <text x="10" y="${(H - P) / 2}" transform="rotate(-90 10 ${(H - P) / 2})" text-anchor="middle">share that happened</text>
  </svg><figcaption class="small">${esc(label)}. Each dot is a tenth of the candidates, sorted by predicted chance; dots on the dashed line are perfectly calibrated.</figcaption></figure>`;
}

function uncertainty(EV) {
  const kinds = ["launch", "cut"];
  const head = kinds.map((k) => EV[k].spec_folds.map((f, i) => `<tr><td>${i ? "" : NAMES[k]}</td><td>${esc(yr(f.test))}</td>
    <td>${ci(f.p_at_20.model)}</td><td>${ci(f.p_at_20.baseline)}</td><td>${pts(f.p_at_20.model_minus_baseline)}</td><td>${f.p_at_20.model_minus_baseline.p_one_sided.toFixed(3)}</td></tr>`).join("")).join("");
  const roll = kinds.map((k) => EV[k].folds.map((f, i) => `<tr><td>${i ? "" : NAMES[k]}</td><td>${esc(f.train.map(yr).join("; "))}</td><td>${esc(yr(f.test))}</td>
    <td>${ci(f.p_at_20.model)}</td><td>${ci(f.p_at_20.challenger)}</td><td>${pts(f.challenger_vs_model_p_at_20)}</td>
    <td>${f.ap.model.value.toFixed(3)}</td><td>${f.ap.challenger.value.toFixed(3)}</td></tr>`).join("")).join("");
  const cal = kinds.map((k) => EV[k].folds.map((f, i) => { const c = f.calibration; return `<tr><td>${i ? "" : NAMES[k]}</td><td>${esc(yr(f.test))}</td>
    <td>${pct(c.base_rate)}</td><td>${pct(c.mean_predicted)}</td><td>${c.brier.value.toFixed(4)}</td><td>${c.log_loss.value.toFixed(4)}</td><td>${(c.ece.value * 100).toFixed(2)} pts <span class="small">(${(c.ece.lo * 100).toFixed(2)} to ${(c.ece.hi * 100).toFixed(2)})</span></td></tr>`; }).join("")).join("");
  const recal = kinds.map((k) => { const r = EV[k].recalibration; return r ? `${NAMES[k]}: calibration error ${(r.ece_before * 100).toFixed(2)} pts before, ${(r.ece_after * 100).toFixed(2)} after (${r.adopted ? "adopted" : "not adopted"})` : ""; }).filter(Boolean).join("; ");
  const abl = kinds.map((k) => EV[k].ablation.map((a, i) => `<tr><td>${i ? "" : NAMES[k]}</td><td>${esc(a.dropped)}</td><td>${pct(a.p_at_20)}</td><td>${a.ap.toFixed(3)}</td>
    <td>${a.delta_ap == null ? "" : `${a.delta_ap >= 0 ? "+" : ""}${a.delta_ap.toFixed(3)}`}</td></tr>`).join("")).join("");
  const alpha = kinds.map((k) => { const s = EV[k].alpha_search; if (!s) return "";
    const r = s.grid.map((g) => g.ap_report), inUse = s.in_use ?? 2, cur = s.grid.find((g) => g.alpha === inUse), ch = s.grid.find((g) => g.alpha === s.chosen_alpha);
    return `${NAMES[k]}: chosen on ${esc(yr(s.selected_on))}, strength ${s.chosen_alpha}; on ${esc(yr(s.reported_on))} it gives average precision ${ch.ap_report.toFixed(3)} against ${cur.ap_report.toFixed(3)} for the strength in use (${inUse}), and every strength tried lands between ${Math.min(...r).toFixed(3)} and ${Math.max(...r).toFixed(3)}`; }).filter(Boolean).join(". ");
  const lastL = EV.launch.folds.at(-1), lastC = EV.cut.folds.at(-1);
  const imp = Object.entries(lastL.challenger_importance || {}).slice(0, 5).map(([f, v]) => `${esc(f)} (${v.toFixed(3)})`).join(", ");
  return `
  <h4 id="v-unc">Uncertainty and model selection</h4>
  <p>Each hit rate above is one number from one test. The intervals below come from ${fmtInt(EV.bootstrap_draws)} bootstrap resamples (fixed seed): for the top-20 hit rate the airlines are resampled, then the picks within each airline, so an interval reflects both which airlines happened to be in the test and which picks came good. Differences are paired: model and baseline are scored on the same resampled airlines, and the interval is on the gap itself. Ranges are 95%.</p>
  <table><thead><tr><th></th><th>Test window</th><th>Model top-20 hit rate</th><th>Baseline</th><th>Model minus baseline</th><th>One-sided p</th></tr></thead><tbody>${head}</tbody></table>
  <p><b>Rolling training windows and the challenger.</b> The site's folds train on one window each. As a check, every model is also trained on every window whose outcome was known in time (an expanding window), and a gradient-boosted challenger with the same direction rules as the explanations is scored on the same tests:</p>
  <table><thead><tr><th></th><th>Trained on</th><th>Tested on</th><th>Regression</th><th>Challenger</th><th>Challenger minus regression</th><th>Avg precision, regression</th><th>Challenger</th></tr></thead><tbody>${roll}</tbody></table>
  <p>Result: the challenger ${EV.launch.champion === "model" && EV.cut.champion === "model" ? "does not clear the rule on either model, so the regression stays" : "clears the rule"}. It ranks better on average precision, but its lead in the top-20 hit rate sits inside the noise. With the expanding window the launch hit rate in the latest test is ${pct(lastL.p_at_20.model.value)} rather than the site's ${pct(EV.launch.spec_folds.at(-1).p_at_20.model.value)}: adding the 2021 recovery year to the training data does not improve it. The challenger's most important inputs on held-out data (drop in average precision when the input is shuffled): ${imp}.</p>
  <p><b>Calibration.</b> Whether a 5% chance means 5%:</p>
  <table><thead><tr><th></th><th>Test window</th><th>Real rate</th><th>Mean predicted</th><th>Brier score</th><th>Log loss</th><th>Calibration error</th></tr></thead><tbody>${cal}</tbody></table>
  <div class="rel-row">${reliabilitySvg(lastL.calibration.reliability, `Launches, ${yr(lastL.test)}`)}${reliabilitySvg(lastC.calibration.reliability, `Cuts, ${yr(lastC.test)}`)}</div>
  <p>A recalibration step (isotonic regression fitted on the earlier test and applied to the later one) was tried and is adopted only if it lowers both the calibration error and the Brier score on the later test. ${esc(recal)}. In the earlier launch test the model trained on the 2021 recovery year predicted ${pct(EV.launch.folds[0].calibration.mean_predicted)} on average against ${pct(EV.launch.folds[0].calibration.base_rate)} that happened.</p>
  <p><b>What each group of inputs adds</b> (latest test, one group removed and the model refitted):</p>
  <table><thead><tr><th></th><th>Inputs removed</th><th>Top-20 hit rate</th><th>Avg precision</th><th>Change in avg precision</th></tr></thead><tbody>${abl}</tbody></table>
  <p class="small">Single-test hit rates move by several points from noise alone (see the intervals above), so the change in average precision is the steadier guide. ${kinds.map((k) => `${NAMES[k]} lean most on ${EV[k].ablation.slice(1).sort((a, b) => a.delta_ap - b.delta_ap).slice(0, 2).map((a) => esc(a.dropped)).join(" and ")}`).join("; ")}.</p>
  <p><b>Regularization.</b> A sensitivity check of the L2 penalty: each strength scored on the earlier test and checked on the later one. It is not a choice made at forecast time, because the earlier test's outcomes arrive after the later forecast is made, so the strength stays fixed. ${alpha}. The difference is within noise.</p>`;
}

// ---------- causal checks on the difference-in-differences (meta.effects_diagnostics) ----------
function causal(X, EF) {
  const pc = (v) => (v == null || !isFinite(v.effect) ? "–" : `${v.effect >= 0 ? "+" : ""}${(Math.expm1(v.effect) * 100).toFixed(1)}%${v.lo != null ? ` <span class="small">(${(Math.expm1(v.lo) * 100).toFixed(1)} to ${(Math.expm1(v.hi) * 100).toFixed(1)})</span>` : ""}`);
  const spans = Object.entries(X.by_span).map(([k, v]) => `<tr><td>${esc(k.replace("->", " → "))}</td><td>${pc(v.stimulation)}</td><td>${fmtInt(v.stimulation.n_treated)}</td><td>${pc(v.entry_fares_any)}</td><td>${fmtInt(v.entry_fares_any.n_treated)}</td></tr>`).join("");
  const p = X.pre_trend;
  const flat = (v) => v && isFinite(v.effect) && v.lo <= 0 && v.hi >= 0;
  const pre = p ? `<p><b>Pre-trends.</b> The pairs that gained a first nonstop (or one more airline) over ${esc(p.span.replace("->", "–"))} were compared with their controls over the two years before, ${esc(p.lead_span.replace("->", "–"))}, when none of them had changed. Travel growth before the nonstop: ${pc(p.stimulation_lead)}, against ${pc(p.stimulation_effect)} after it. Fare change before the new airline: ${pc(p.entry_fares_lead)}, against ${pc(p.entry_fares_effect)} after. ${flat(p.stimulation_lead) && flat(p.entry_fares_lead) ? "Both leads are indistinguishable from zero, which supports reading the effects as the change service brought." : `${!flat(p.stimulation_lead) ? "Pairs that gained a nonstop were already growing differently before it started: airlines pick markets that are moving, so the travel effect is partly selection and overstates what a nonstop alone does." : ""} ${!flat(p.entry_fares_lead) ? "Fares on pairs that gained an airline were already moving differently before entry, so the fare effect is partly selection." : ""}`}</p>` : "";
  const perm = X.permutation_p && Object.keys(X.permutation_p).length ? `<p class="small">Randomization check: shuffling which pairs count as treated inside each distance and size cell, 500 times, gives an effect as far from zero as the real one with probability ${X.permutation_p.stimulation.toFixed(3)} for travel and ${X.permutation_p.entry_fares_any.toFixed(3)} for fares.</p>` : "";
  // say in words when the pooled effect leans on some periods more than others (intervals that do not overlap)
  const sp = Object.entries(X.by_span);
  const drift = (k, label) => {
    const v = sp.map(([s, e]) => [s, e[k]]).filter(([, e]) => e && isFinite(e.effect));
    if (v.length < 2 || !EF?.[k]) return "";
    const lo = v.reduce((a, b) => (b[1].effect < a[1].effect ? b : a)), hi = v.reduce((a, b) => (b[1].effect > a[1].effect ? b : a));
    if (lo[1].hi >= hi[1].lo) return "";
    const last = v[v.length - 1];
    return `${label} differs by period: from ${pc(lo[1])} (${esc(lo[0].replace("->", "–"))}) to ${pc(hi[1])} (${esc(hi[0].replace("->", "–"))}), against ${pc(EF[k])} pooled; the latest period, ${esc(last[0].replace("->", "–"))}, gives ${pc(last[1])}. `;
  };
  const het = drift("stimulation", "The travel effect") + drift("entry_fares_any", "The fare effect");
  const hetP = het ? `<p><b>Effects change over time.</b> ${het}The earliest periods start in the 2020–21 collapse in travel and include the rebound after it, so the pooled figures the site uses to size new routes are probably above what a launch adds in a normal year. They are kept because they made passenger estimates more accurate on routes that really launched.</p>` : "";
  return `<p><b>Market effects, period by period</b> (difference-in-differences, 90% bootstrap ranges):</p>
  <table><thead><tr><th>Period</th><th>Travel after a first nonstop</th><th>Pairs</th><th>Fares after one more airline</th><th>Pairs</th></tr></thead><tbody>${spans}</tbody></table>
  ${hetP}${pre}${perm}`;
}
