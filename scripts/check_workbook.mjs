// The route workbook's formulas must give the page's numbers. Builds the Route sheet for several routes,
// evaluates every formula with a small evaluator (EXP, LN, MAX, MIN, IF, ISBLANK, + - * / and comparisons),
// and compares with econ.js compute(): first at the page's own inputs (the cached values), then after
// changing the fare, schedule, seats aimed for and travellers (blank = no limit, and blank fare =
// break-even), so a formula that only matches its cached value fails.
// Usage: node scripts/check_workbook.mjs   (exit 1 on any mismatch)
import { installShims, buildD } from "./stress_pairs.mjs";

installShims();
const { compute, fareEstimate } = await import("../site/js/econ.js");
const { globalRows } = await import("../site/js/workbook.js");
const { usable } = await import("../site/js/util.js");
const D = await buildD();
if (!D.meta.global?.econ) { console.log("FAIL: meta.json has no global economics (run route-radar export first)"); process.exit(1); }

function evaluate(rows, at, inputs) {
  const byAddr = {};
  for (const [k, a] of Object.entries(at)) byAddr[a] = k;
  const cell = (a) => rows[+a.slice(1) - 1][1];
  const memo = {};
  const val = (a) => {
    if (a in memo) return memo[a];
    const k = byAddr[a];
    let c = k in inputs ? inputs[k] : cell(a);
    if (c && typeof c === "object") {
      const js = c.f.replace(/\bB(\d+)\b/g, (_, n) => `V("B${n}")`)
        .replace(/ISBLANK\(/g, "BL(").replace(/\bEXP\(/g, "Math.exp(").replace(/\bLN\(/g, "Math.log(")
        .replace(/\bMAX\(/g, "Math.max(").replace(/\bMIN\(/g, "Math.min(").replace(/\bIF\(/g, "IFF(");
      c = Function("V", "BL", "IFF", `return (${js});`)(val, (x) => x === "" || x == null, (t, x, y) => (t ? x : y));
    }
    return (memo[a] = c);
  };
  return Object.fromEntries(Object.entries(at).map(([k, a]) => [k, val(a)]));
}

const fails = [];
const close = (a, b) => (typeof a === "string" ? a === b : Math.abs(a - b) <= 1e-6 * Math.max(1, Math.abs(b)));
const MAP = { seats: "seats", hrs: "hrs", cph: "cph", ulr: "ulr", fly: "fly", seatOh: "seatOh", paxCost: "paxCost", flights: "flights",
  seatsYr: "seatsYr", wanted: "wanted", paxYr: "paxYr", lfEff: "lfEff", paxFl: "paxFl", costFl: "costFl", W: "W", beY: "beY", Y: "Y",
  revFl: "revFl", profitFl: "profitFl", beLf: "beLf", revYr: "revYr", costYr: "costYr", avgFare: "avgFare" };
let n = 0;
const air = D.meta.global.econ.airlines || [];
for (const dist of [450, 1800, 3500, 6200, 9400]) {
  const fe = fareEstimate(D, dist);
  const planes = D.meta.aircraft.filter((a) => usable(a) >= dist);
  for (const a of [planes[0], planes.find((p) => p.cabins && Object.keys(p.cabins).length > 1)].filter(Boolean)) {
    const multi = a.cabins && Object.keys(a.cabins).length > 1;
    const fare = Math.round((multi ? fe.econ : fe.avg) / 10) * 10;
    for (const who of [null, air[0]].filter((w) => w !== undefined)) {
      const x = { dist, seats: a.seats, cabins: a.cabins, hull: a.hull_seats, weekly: 7, lf: 0.8, demand: 120_000, fareY: fare, ulrExtra: 0.1, costFactor: who ? who.factor : 1 };
      const r = compute(D, x);
      const { rows, at } = globalRows({ a: "AAA", b: "BBB", from: "A", to: "B", dist, plane: a.type, x, r, isEst: true, airtime: D.meta.airtime, curve: D.meta.cost_curve });
      // the cached values (what a preview shows) and the formulas at the page's inputs both equal compute()
      const got = evaluate(rows, at, {});
      for (const [k, rk] of Object.entries(MAP)) {
        const cached = rows[+at[k].slice(1) - 1][1];
        if (!close(got[k], r[rk])) fails.push(`${dist} mi ${a.type}${who ? " " + who.name : ""}: ${k} formula ${got[k]} vs page ${r[rk]}`);
        if (cached && typeof cached === "object" && !close(cached.v, r[rk])) fails.push(`${dist} mi ${a.type}: ${k} cached ${cached.v} vs page ${r[rk]}`);
      }
      // change inputs: the formulas must follow compute() off the defaults too
      for (const ch of [{ fare: fare * 1.3, weekly: 3 }, { fare: "", lfAim: 0.65 }, { demand: "", weekly: 14 }, { demand: 20_000, fare: fare * 0.8 }]) {
        const x2 = { ...x, fareY: ch.fare === "" ? null : ch.fare ?? x.fareY, weekly: ch.weekly ?? x.weekly, lf: ch.lfAim ?? x.lf,
          demand: ch.demand === "" ? null : ch.demand ?? x.demand };
        const r2 = compute(D, x2);
        const g2 = evaluate(rows, at, ch);
        for (const [k, rk] of Object.entries(MAP)) if (!close(g2[k], r2[rk])) fails.push(`${dist} mi ${a.type} ${JSON.stringify(ch)}: ${k} ${g2[k]} vs ${r2[rk]}`);
      }
      n++;
    }
  }
}
if (n < 10) fails.push(`only ${n} workbooks tested (want 10+)`);
if (fails.length) { console.log(`FAIL ${fails.length}:\n- ${fails.slice(0, 15).join("\n- ")}`); process.exit(1); }
console.log(`OK: ${n} route workbooks; every formula equals the page's sums at its inputs and at 4 changed sets of inputs`);
