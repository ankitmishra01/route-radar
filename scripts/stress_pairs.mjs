// Stress test: run the site's own route checker (site/js/checker.js) on every pair of airports the
// search offers, in both directions for a sample, and flag any page that throws, takes too long, or
// prints a broken value (undefined, NaN, Infinity, [object ...], a negative passenger count, an
// empty verdict). Usage:
//   node scripts/stress_pairs.mjs                 # every unordered pair, all cores
//   node scripts/stress_pairs.mjs --limit 20000   # first N pairs (timing run)
//   A "slow" flag is wall-clock time: a laptop that sleeps mid-run flags every page open at that
//   moment (~900,000 ms). Re-time failures with --pairs <file of AAA-BBB> before believing them.
//   node scripts/stress_pairs.mjs --sample 50000  # N random pairs spread over the whole list
//   node scripts/stress_pairs.mjs --core          # EVERY pair through the model and coverage logic
//                                                 # (estimate, sources, sanity of every number)
//   node scripts/stress_pairs.mjs --strata        # full pages: each airport x 10 partners, all pairs
//                                                 # of the 300 busiest, one pair per country pair
// Writes a JSON summary to stdout and failures to data/stress_failures.json.
import { readFileSync, writeFileSync } from "node:fs";
import { Worker, isMainThread, parentPort, workerData } from "node:worker_threads";
import { cpus } from "node:os";

const SITE = new URL("../site/", import.meta.url);

export function installShims() {
  const sum = (v, f = (x) => x) => v.reduce((s, x) => s + (+f(x) || 0), 0);
  const d3 = {
    json: async (u) => JSON.parse(readFileSync(new URL(u.replace(/^\.?\//, ""), SITE))),
    sum, mean: (v, f = (x) => x) => (v.length ? sum(v, f) / v.length : undefined),
    group: (v, key) => { const m = new Map(); for (const x of v) { const k = key(x); m.has(k) ? m.get(k).push(x) : m.set(k, [x]); } return m; },
    rollups: (v, red, key) => { const m = new Map(); for (const x of v) { const k = key(x); m.has(k) ? m.get(k).push(x) : m.set(k, [x]); } return [...m].map(([k, g]) => [k, red(g)]); },
  };
  globalThis.d3 = new Proxy(d3, { get: (t, k) => { if (!(k in t)) throw new Error(`d3.${String(k)} not shimmed`); return t[k]; } });
  globalThis.window = { innerWidth: 1440, innerHeight: 900, matchMedia: () => ({ matches: false }) };
  globalThis.document = { getElementById: () => null, querySelector: () => null };
}

export async function buildD() {
  const J = (f) => JSON.parse(readFileSync(new URL(f, SITE)));
  const meta = J("data/meta.json"), airports = J("data/airports.json");
  const D = { meta, airports, served: new Set() };
  D.apt = new Map(airports.map((a) => [a.i, a]));
  const dn = new Intl.DisplayNames(["en"], { type: "region" });
  D.countryName = new Proxy({}, { get: (_, code) => { try { return dn.of(String(code)); } catch { return String(code); } } });
  // the same tables app.js loads (D.ready), loaded up front
  const pairs = J("data/pairs.json"), intl = J("data/intl.json"), tb = J("data/transborder.json"), caApts = J("data/canada_airports.json");
  Object.assign(D, { pairs, intl, tb, caApts });
  const ci = Object.fromEntries(pairs.cols.map((c, i) => [c, i]));
  D.pairIndex = new Map(pairs.rows.map((r) => [`${r[ci.a]}-${r[ci.b]}`,
    { od: r[ci.od], mkt: r[ci.mkt], ns: r[ci.ns], fare: r[ci.fare], gc: r[ci.gc], grav: r[ci.grav], nb: r[ci.nb], ps: r[ci.ps] }]));
  D.prevSet = Object.fromEntries(Object.entries(pairs.prev).map(([b, v]) => [b, new Set(v)]));
  D.served = new Set(Object.values(pairs.brand_apts).flatMap((o) => Object.keys(o)));
  D.intlApts = new Set(intl.flatMap((r) => [r[0], r[1]]));
  D.tbRoutes = new Map(tb.routes.rows.map((r) => [`${r[0]}-${r[1]}`, r]));
  D.tbRank = new Map(Object.entries(tb.scores).sort((x, y) => y[1][0] - x[1][0] || (x[0] < y[0] ? -1 : 1)).map(([k], i) => [k, i + 1]));
  D.ready = Promise.resolve(D);
  D.needsUS = () => true;
  return D;
}

// text a visitor would see, with tags and attribute values removed
const visible = (html) => html.replace(/<(script|style)[\s\S]*?<\/\1>/g, " ").replace(/<[^>]*>/g, " ").replace(/&nbsp;|&#160;/g, " ");
const BAD = [
  ["undefined", /\bundefined\b/], ["NaN", /\bNaN\b/], ["Infinity", /Infinity/], ["[object", /\[object /],
  ["null", /\bnull\b/], ["negative passengers", /[−-]\d[\d,]*\s+passengers/], ["empty name", /\(\s*\)|–\s*–/],
  ["year 1970", /\b1970\b/], ["placeholder", /\$\{|\{\w+\}/],
];

export function inspect(html) {
  if (typeof html !== "string" || html.length < 200) return "empty or tiny page";
  if (!/class="(badge|verdict|route-name)/.test(html) && !/<h2|route-name/.test(html)) return "no verdict header";
  const t = visible(html);
  for (const [name, re] of BAD) { const m = t.match(re); if (m) { const i = t.indexOf(m[0]); return `${name}: …${t.slice(Math.max(0, i - 70), i + 50).replace(/\s+/g, " ")}…`; } }
  // every href must be absolute http(s), a hash or a relative site path, never "undefined"
  const bad = [...html.matchAll(/href="([^"]*)"/g)].map((m) => m[1]).find((h) => !h || /undefined|null|NaN/.test(h));
  if (bad !== undefined) return `bad link: ${bad}`;
  return null;
}

async function work({ start, step, limit, reverseEvery, sample, core, strata, pairs }) {
  installShims();
  const { checkRoute } = await import("../site/js/checker.js");
  const D = await buildD();
  const codes = D.airports.map((a) => a.i).sort();
  const n = codes.length;
  const fails = [], kinds = {};
  let done = 0, slowest = [0, ""], k = 0;
  const t0 = Date.now();
  const run = async (A, B) => {
    const t = performance.now();
    let err = null;
    try { err = inspect(await checkRoute(D, A, B)); } catch (e) { err = `throws: ${String(e && e.stack || e).split("\n").slice(0, 2).join(" | ")}`; }
    const ms = performance.now() - t;
    if (ms > slowest[0]) slowest = [ms, `${A.i}-${B.i}`];
    if (ms > 2000 && !err) err = `slow: ${ms.toFixed(0)} ms`;
    if (err) {
      const kind = err.split(":")[0];
      kinds[kind] = (kinds[kind] || 0) + 1;
      if (fails.length < 4000) fails.push([A.i, B.i, err]);
    }
    done++;
  };
  if (core) {  // every unordered pair through the model: finite, in range, consistent
    const g = await import("../site/js/global.js");
    const { coveringSource } = await import("../site/js/checker.js");
    const G = await g.loadGlobal();
    const gc = [...G.apt.keys()].sort(), m = gc.length;
    let k2 = 0;
    for (let i = 0; i < m; i++) for (let j = i + 1; j < m; j++, k2++) {
      if (k2 % step !== start) continue;
      const e = g.estimate(G, gc[i], gc[j]);
      let err = null;
      if (!e) err = "no estimate";
      else if (![e.pax, e.lo, e.hi, e.exists, e.dist].every(Number.isFinite)) err = `non-finite: pax ${e.pax} exists ${e.exists} dist ${e.dist}`;
      else if (e.exists < 0 || e.exists > 1 || e.pax < 0 || !(e.lo <= e.pax && e.pax <= e.hi)) err = `out of range: pax ${e.pax} [${e.lo}, ${e.hi}] exists ${e.exists}`;
      else { try { coveringSource(G, e.A, e.B); } catch (x) { err = `coveringSource throws: ${x}`; } }
      if (err) { const kind = err.split(":")[0]; kinds[kind] = (kinds[kind] || 0) + 1; if (fails.length < 4000) fails.push([gc[i], gc[j], err]); }
      done++;
      if (done % 500000 === 0) parentPort.postMessage({ progress: done, sec: (Date.now() - t0) / 1000 });
    }
    parentPort.postMessage({ result: { done, fails, kinds, slowest } });
    return;
  }
  if (strata) {  // full pages on a designed set: every airport, every busy pair, every country pair
    const g = await import("../site/js/global.js");
    const G = await g.loadGlobal();
    const size = (c) => { const x = G.apt.get(c); return x ? (x.wd || 0) + (x.conn || 0) * 1e5 : 0; };
    const top = [...codes].sort((x, y) => size(y) - size(x)).slice(0, 300);
    const set = new Set();
    const add = (x, y) => { if (x !== y) set.add(x < y ? `${x}|${y}` : `${y}|${x}`); };
    for (let i = 0; i < top.length; i++) for (let j = i + 1; j < top.length; j++) add(top[i], top[j]);
    let seed = 99991;
    const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
    for (const c of codes) for (let r = 0; r < 10; r++) add(c, codes[Math.floor(rnd() * n)]);
    const byCc = new Map();
    for (const c of codes) { const cc = D.apt.get(c).co; if (!byCc.has(cc)) byCc.set(cc, c); }
    const reps = [...byCc.values()];
    for (let i = 0; i < reps.length; i++) for (let j = i + 1; j < reps.length; j++) add(reps[i], reps[j]);
    const all = [...set].sort();
    let k3 = 0;
    for (const pr of all) {
      if (k3++ % step !== start) continue;
      const [x, y] = pr.split("|");
      await run(D.apt.get(x), D.apt.get(y));
      if (k3 % 11 === 0) await run(D.apt.get(y), D.apt.get(x));
      if (done % 5000 === 0) parentPort.postMessage({ progress: done, sec: (Date.now() - t0) / 1000, of: Math.round(all.length / step) });
    }
    parentPort.postMessage({ result: { done, fails, kinds, slowest, total: all.length } });
    return;
  }
  if (pairs) {  // a given list, e.g. last run's failures: node scripts/stress_pairs.mjs --pairs file.txt
    const list = pairs.trim().split(/\s+/);
    for (let k = start; k < list.length; k += step) { const [x, y] = list[k].split("-"); await run(D.apt.get(x), D.apt.get(y)); }
    parentPort.postMessage({ result: { done, fails, kinds, slowest } });
    return;
  }
  if (sample) {  // seeded random pairs: every region and kind of pair, in a fixed reproducible set
    let seed = 1234567 + start * 7919;
    const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
    for (let s = 0; s < sample; s++) {
      const i = Math.floor(rnd() * n), j = Math.floor(rnd() * n);
      if (i === j) continue;
      await run(D.apt.get(codes[i]), D.apt.get(codes[j]));
    }
    parentPort.postMessage({ result: { done, fails, kinds, slowest, ms: Date.now() - t0 } });
    return;
  }
  outer: for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++, k++) {
      if (k % step !== start) continue;
      if (limit && done >= limit) break outer;
      const A = D.apt.get(codes[i]), B = D.apt.get(codes[j]);
      await run(A, B);
      if (reverseEvery && k % reverseEvery === 0) await run(B, A);
      if (done % 50000 === 0) parentPort.postMessage({ progress: done, sec: (Date.now() - t0) / 1000 });
    }
  }
  parentPort.postMessage({ result: { done, fails, kinds, slowest } });
}

if (isMainThread && process.argv[1]?.endsWith("stress_pairs.mjs")) {
  const args = process.argv.slice(2);
  const limit = args.includes("--limit") ? +args[args.indexOf("--limit") + 1] : 0;
  const sample = args.includes("--sample") ? +args[args.indexOf("--sample") + 1] : 0;
  const core = args.includes("--core"), strata = args.includes("--strata");
  const pairs = args.includes("--pairs") ? (await import("node:fs")).readFileSync(args[args.indexOf("--pairs") + 1], "utf8") : null;
  const W = Math.max(1, cpus().length - 1);
  const t0 = Date.now();
  const res = await Promise.all(Array.from({ length: W }, (_, w) => new Promise((ok, bad) => {
    const wk = new Worker(new URL(import.meta.url), { workerData: { start: w, step: W, limit: limit ? Math.ceil(limit / W) : 0, reverseEvery: 97, sample: sample ? Math.ceil(sample / W) : 0, core, strata, pairs } });
    wk.on("message", (m) => { if (m.result) ok(m.result); else if (w === 0) process.stderr.write(`worker0 ${m.progress}${m.of ? ` of ~${m.of}` : ""} pairs, ${m.sec.toFixed(0)}s\n`); });
    wk.on("error", bad);
  })));
  const done = res.reduce((s, r) => s + r.done, 0), kinds = {};
  for (const r of res) for (const [k, v] of Object.entries(r.kinds)) kinds[k] = (kinds[k] || 0) + v;
  const fails = res.flatMap((r) => r.fails);
  const slowest = res.map((r) => r.slowest).sort((a, b) => b[0] - a[0])[0];
  writeFileSync(new URL("../data/stress_failures.json", import.meta.url), JSON.stringify({ kinds, fails }, null, 1));
  console.log(JSON.stringify({ checks: done, failed: fails.length, kinds, slowest_ms: Math.round(slowest[0]), slowest_pair: slowest[1],
    minutes: +((Date.now() - t0) / 60000).toFixed(1), examples: fails.slice(0, 12) }, null, 1));
  process.exit(fails.length ? 1 : 0);
} else if (!isMainThread) {
  work(workerData).catch((e) => { parentPort.postMessage({ result: { done: 0, fails: [["-", "-", `worker crashed: ${e.stack}`]], kinds: { crash: 1 }, slowest: [0, ""] } }); });
}
