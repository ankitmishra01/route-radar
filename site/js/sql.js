// SQL console: DuckDB-WASM over the published JSON. Tables are built in the browser from the same
// files every other page reads, so a query here returns the numbers the site shows.
import * as duckdb from "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.32.0/+esm";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const BRANDS = { AA: "American Airlines", DL: "Delta Air Lines", UA: "United Airlines", WN: "Southwest Airlines",
  AS: "Alaska Airlines", B6: "JetBlue", NK: "Spirit Airlines", F9: "Frontier Airlines", G4: "Allegiant Air",
  HA: "Hawaiian Airlines", SY: "Sun Country Airlines", MX: "Breeze Airways", XP: "Avelo Airlines" };

// name, source file, description, builder(json) -> row objects
const TABLES = [
  ["launch_ideas", "national.json", "US routes an airline is likeliest to launch next (live window): chance, estimated margin, fare, schedule.",
    (N) => N.launch.map((r) => { const o = Object.fromEntries(N.launch_cols.map((k, i) => [k, r[i]]));
      return { airline: BRANDS[o.brand] || o.brand, code: o.brand, origin: o.a, dest: o.b, launch_chance: o.prob,
        profit_chance: o.p_profit, est_margin_usd: o.margin, margin_pct: o.mpct, fare_usd: o.fare,
        breakeven_load_factor: o.be_lf, weekly_round_trips: o.weekly, miles: o.dist }; })],
  ["route_actions", "national.json", "Every route US airlines fly today, with the model's action (keep, grow, reprice, cut) and its economics.",
    (N) => N.actions.map((r) => { const o = Object.fromEntries(N.action_cols.map((k, i) => [k, r[i]]));
      return { airline: BRANDS[o.brand] || o.brand, code: o.brand, origin: o.a, dest: o.b, action: o.action,
        margin_usd: o.margin, load_factor: o.lf, breakeven_load_factor: o.be_lf, passengers: o.pax,
        subsidy_usd: o.sub, margin_per_block_hour: o.mph }; })],
  ["us_airports", "national.json", "US airports: routes, airlines, passengers, estimated margin, and the share of the airport's own travellers (starting or ending their trip there) who must change planes somewhere because no nonstop serves their trip.",
    (N) => N.airports.map((r) => { const o = Object.fromEntries(N.airport_cols.map((k, i) => [k, r[i]]));
      return { airport: o.apt, routes: o.routes, airlines: o.airlines, passengers: o.pax, margin_usd: o.margin,
        local_passengers: o.od, local_must_connect_share: o.conn_share }; })],
  ["canada_us_ideas", "transborder.json", "Canada–US airport pairs with no nonstop today, likeliest first, and the airline best placed to fly them.",
    (T) => T.picks.rows.map((r) => { const o = Object.fromEntries(T.picks.cols.map((k, i) => [k, r[i]]));
      return { us_airport: o.us, canada_airport: o.ca, cities: o.city_pair, chance: o.p, best_airline: o.best,
        last_flown_passengers: o.hist_pax, miles: o.dist }; })],
  ["world_ideas", "global/ideas.json", "The likeliest new nonstops worldwide, by region: travellers a year and the share of comparable pairs with a nonstop.",
    (I) => I.regions.flatMap((g) => g.rows.map((x) => ({ region: g.name, origin: x[0], dest: x[1],
      travellers_a_year: x[2], chance: x[3], miles: x[4] })))],
];
const EXAMPLES = [
  ["Cuts by airline", "SELECT airline, count(*) FILTER (WHERE action = 'cut') AS cut, count(*) AS routes\nFROM route_actions GROUP BY airline ORDER BY cut DESC;"],
  ["Montreal ideas", "SELECT * FROM canada_us_ideas WHERE canada_airport = 'YUL' ORDER BY chance DESC LIMIT 10;"],
  ["Best region", "SELECT region, count(*) AS ideas, sum(travellers_a_year) AS travellers\nFROM world_ideas GROUP BY region ORDER BY travellers DESC;"],
  ["Who must connect", "SELECT airport, local_passengers, round(100 * local_must_connect_share) AS must_connect_pct\nFROM us_airports WHERE local_passengers > 1000000\nORDER BY must_connect_pct DESC LIMIT 15;"],
];

function fmt(v) {
  if (v == null) return '<span class="small">null</span>';
  if (typeof v === "bigint") v = Number(v);
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("en-US") : v.toLocaleString("en-US", { maximumFractionDigits: 4 });
  return esc(v);
}

async function boot() {
  const bundle = await duckdb.selectBundle(duckdb.getJsDelivrBundles());
  const workerUrl = URL.createObjectURL(new Blob([`importScripts("${bundle.mainWorker}");`], { type: "text/javascript" }));
  const db = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), new Worker(workerUrl));
  await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
  URL.revokeObjectURL(workerUrl);
  const con = await db.connect();
  const files = {};
  for (const [, f] of TABLES) files[f] ??= fetch(`data/${f}`).then((r) => r.json());
  const meta = [];
  for (const [name, f, desc, build] of TABLES) {
    const rows = build(await files[f]);
    await db.registerFileText(`${name}.json`, JSON.stringify(rows));
    await con.query(`CREATE TABLE ${name} AS SELECT * FROM read_json_auto('${name}.json')`);
    const cols = (await con.query(`DESCRIBE ${name}`)).toArray().map((r) => `${r.column_name} <span class="small">${esc(r.column_type)}</span>`);
    meta.push(`<h3><code>${name}</code> <span class="small">${rows.length.toLocaleString("en-US")} rows, from ${esc(f)}</span></h3><p>${esc(desc)}</p><p class="small">${cols.join(", ")}</p>`);
  }
  $("sql-tables").innerHTML = meta.join("");
  return con;
}

async function run(con) {
  const t0 = performance.now();
  $("sql-status").textContent = "Running…";
  try {
    const res = await con.query($("sql-text").value);
    const names = res.schema.fields.map((f) => f.name);
    const rows = res.toArray();
    const shown = rows.slice(0, 500);
    $("sql-out").innerHTML = `<div class="table-wrap"><table><thead><tr>${names.map((n) => `<th>${esc(n)}</th>`).join("")}</tr></thead><tbody>${
      shown.map((r) => `<tr>${names.map((n) => `<td>${fmt(r[n])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    $("sql-status").textContent = `${rows.length.toLocaleString("en-US")} row${rows.length === 1 ? "" : "s"} in ${Math.round(performance.now() - t0)} ms${rows.length > 500 ? " (first 500 shown)" : ""}.`;
  } catch (e) {
    $("sql-out").innerHTML = `<p class="load-error">${esc(e.message)}</p>`;
    $("sql-status").textContent = "The query failed: fix it and run again.";
  }
}

$("sql-examples").innerHTML = EXAMPLES.map(([l], i) => `<button type="button" class="linkish" data-ex="${i}">${esc(l)}</button>`).join(", ");
boot().then((con) => {
  $("sql-run").disabled = false;
  $("sql-status").textContent = "Ready.";
  $("sql-form").addEventListener("submit", (e) => { e.preventDefault(); run(con); });
  $("sql-text").addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); run(con); } });
  $("sql-examples").addEventListener("click", (e) => {
    const b = e.target.closest("[data-ex]"); if (!b) return;
    $("sql-text").value = EXAMPLES[+b.dataset.ex][1]; run(con);
  });
  run(con);
}).catch((e) => { $("sql-status").textContent = `DuckDB did not load (${e.message}). The tables are also downloadable as JSON from the data folder.`; });
