// Regression checks for the route checker's money and gateway logic (audit 2026-12-29). Each one
// failed before its fix:
//  1. "Could it pay?": its first row is the best plane and schedule for today's estimate, so if that
//     row makes money the panel must say so, not list break-even levers as if nothing pays.
//  2. Gateways: the second-city note lists one end's gateways only (YVR-BOM mixed Canada's and India's).
//  3. Turboprop-only airports (Toronto Billy Bishop, YTZ): every plan uses turboprops.
//  4. Market-level names survive the factor spread (no "IndiGo, before currency losses's").
//  5. A losing US domestic launch carries the "Could it pay?" panel.
// Usage: node scripts/check_checker.mjs   (exit 1 on any failure)
import { installShims, buildD, inspect } from "./stress_pairs.mjs";

installShims();
const { checkRoute, pathsToProfit, domesticPaths } = await import("../site/js/checker.js");
const { bestSchedule, headlinePL } = await import("../site/js/econ.js");
const D = await buildD();
const fails = [];
const ok = (cond, msg) => { if (!cond) fails.push(msg); };
const apt = (c) => D.apt.get(c) || D.airports.find((a) => a.i === c);

if (!D.meta.global?.econ) { console.log("FAIL: site/data/meta.json has no global economics (run route-radar export first)"); process.exit(1); }
let tested = 0;
// 1. the first case is what bestSchedule picks for the estimate; levers only when it loses
const T = D.meta.turboprops || [];
// cases that lose on the smallest standard plane (short, medium, long haul), plus a busy one that pays
for (const [dist, pax] of [[800, 15_000], [1500, 15_000], [2500, 30_000], [4000, 30_000], [6000, 30_000], [1500, 60_000]]) {
  const small = D.meta.aircraft.filter((a) => a.kind !== "ultra-long-haul" && (a.usable ?? a.range) >= dist).sort((a, b) => a.seats - b.seats)[0];
  if (!small) continue;
  const pl = headlinePL(D, small, dist, pax);
  if (!pl || pl.r.profitFl >= 0) continue;
  const e = { pax, lo: pax * 0.7, hi: pax * 1.4 };
  const P = pathsToProfit(D, dist, e, pl, null);
  if (!P) { fails.push(`paths ${dist} mi: no result`); continue; }
  tested++;
  const b = bestSchedule(D, dist, pax);
  ok(Math.abs(P.cases[0][1].yr - b.yr) < 1, `paths ${dist} mi: first row ${P.cases[0][1].yr} != best schedule ${b.yr}`);
  ok(P.paysNow === b.yr >= 0, `paths ${dist} mi: paysNow ${P.paysNow} but best schedule makes ${b.yr}`);
  if (P.paysNow) ok(P.need == null, `paths ${dist} mi: pays now yet asks for more travellers`);
  for (const [name] of P.cases) ok(!/'s'|\bbefore currency losses's\b/.test(name), `paths ${dist} mi: mangled name "${name}"`);
}

ok(tested >= 2, `paths: only ${tested} losing cases were tested (want 2+)`);

// 3. turboprop-only: a plan limited to turboprops never returns a jet
if (T.length) {
  const b = bestSchedule(D, 300, 80_000, { planes: T });
  ok(b && T.some((t) => t.type === b.a.type), `turboprop-only: picked ${b?.a.type}`);
}

// 2 + 3 + 5: whole pages
const pages = [["YVR", "BOM"], ["BOM", "ICN"], ["YTZ", "BOS"], ["AUS", "PVD"], ["MCO", "PVD"], ["DEL", "LHR"]];
for (const [a, b] of pages) {
  const A = apt(a), B = apt(b);
  if (!A || !B) { fails.push(`${a}-${b}: airport missing`); continue; }
  let html;
  try { html = await checkRoute(D, A, B); } catch (e) { fails.push(`${a}-${b}: throws ${e.message}`); continue; }
  const bad = inspect(html);
  ok(!bad, `${a}-${b}: ${bad}`);
  const gw = html.match(/<b>([^<]*)'s gateways already fly to/);
  if (gw) {
    const listed = [...html.slice(html.indexOf(gw[0])).split("</p>")[0].matchAll(/\(\d[\d,]* km from ([A-Z0-9]{3})/g)].map((m) => m[1]);
    ok(new Set(listed).size <= 1, `${a}-${b}: gateways from both ends (${[...new Set(listed)].join(", ")})`);
  }
  if (a === "YTZ") ok(!/(Airbus A[23]|Boeing 7|Embraer E1)/.test(html.replace(/<details[\s\S]*<\/details>/g, "")), "YTZ-BOS: a jet named outside the aircraft list");
  ok(html.indexOf("Workings and sources") === -1 || html.indexOf("Workings and sources") > html.indexOf("class=\"figs"),
    `${a}-${b}: workings come before the figures`);
}

// 5. domestic: a losing best option gets levers that close the gap
const fake = { margin: -2e6, rev: 10e6, cost: 12e6, pax: 100_000, fare: 100, beLf: 0.9, bePax: 120_000, paxLo: 70_000, paxHi: 140_000, weekly: 7, prof: { name: "X" } };
const P = domesticPaths(fake, [fake, { ...fake, margin: 5e5, prof: { name: "Y" } }]);
ok(P && Math.abs(P.fareUp - 0.2) < 1e-9 && Math.abs(P.costCut - 1 / 6) < 1e-9, "domestic levers: fare +20%, cost −16.7% expected");
ok(P?.other?.prof.name === "Y", "domestic: a profitable other airline is named");
ok(P && P.chance > 0 && P.chance < 0.5, `domestic: chance of 120k from 70k–140k should be under 50%, got ${P?.chance}`);

if (fails.length) { console.log(`FAIL ${fails.length}:\n- ${fails.join("\n- ")}`); process.exit(1); }
console.log(`OK: route checker regressions (${pages.length} pages, paths, gateways, turboprops, domestic)`);
