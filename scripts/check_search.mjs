// Checks the Route Checker's airport search (site/js/search.js) on the published data:
// every airport is found by its own code, and common city names give their main airport.
import { readFileSync } from "node:fs";
import { buildIndex, search, resolve } from "../site/js/search.js";

const read = (f) => JSON.parse(readFileSync(new URL(`../site/data/${f}`, import.meta.url)));
const airports = read("airports.json"), g = read("global/airports.json");
const dn = new Intl.DisplayNames(["en"], { type: "region" });
const index = buildIndex(airports, g, (c) => { try { return dn.of(c); } catch { return c; } });

const codes = new Set(airports.map((a) => a.i));
const ci = g.cols.indexOf("iata");
const missing = g.rows.map((r) => r[ci]).filter((c) => !codes.has(c));
const wrong = [...codes].filter((c) => resolve(index, c)?.i !== c);
// [typed, expected top result(s), codes that must also be offered]
const CASES = [
  ["London", ["LHR"], ["LGW"]], ["Paris", ["CDG"], ["ORY"]], ["Hyderabad", ["HYD"], []], ["Delhi", ["DEL"], []],
  ["New Delhi", ["DEL"], []], ["Mumbai", ["BOM"], []], ["Bombay", ["BOM"], []], ["Chennai", ["MAA"], []],
  ["Madras", ["MAA"], []], ["Kolkata", ["CCU"], []], ["Bangalore", ["BLR"], []], ["Bengaluru", ["BLR"], []],
  ["Lagos", ["LOS"], []], ["Bali", ["DPS"], []], ["Nairobi", ["NBO"], []], ["Addis Ababa", ["ADD"], []], ["Johannesburg", ["JNB"], []],
  ["Cape Town", ["CPT"], []], ["Kigali", ["KGL"], []], ["Dar es Salaam", ["DAR"], []], ["Accra", ["ACC"], []],
  ["Cairo", ["CAI"], []], ["Casablanca", ["CMN"], []], ["Sao Paulo", ["GRU"], []], ["São Paulo", ["GRU"], []],
  ["Birmingham", ["BHX", "BHM"], ["BHX", "BHM"]], ["Tokyo", ["HND", "NRT"], ["HND", "NRT"]], ["New York", ["JFK"], ["LGA"]],
  ["Zurich", ["ZRH"], []], ["Dubai", ["DXB"], []], ["Doha", ["DOH"], []], ["Istanbul", ["IST"], ["SAW"]],
  ["Sydney", ["SYD"], []], ["Toronto", ["YYZ"], []], ["Montreal", ["YUL"], []], ["Beijing", ["PEK", "PKX"], []],
  ["Shanghai", ["PVG"], ["SHA"]], ["Singapore", ["SIN"], []], ["Nashville", ["BNA"], []], ["Houston", ["IAH"], ["HOU"]],
  ["Kenya", ["NBO"], []], ["Hyd", ["HYD"], []], ["hyd", ["HYD"], []], ["HYD · Hyderabad", ["HYD"], []],
];
const bad = [];
for (const [q, top, also] of CASES) {
  const r = search(index, q).map((e) => e.code);
  if (!top.includes(r[0]) || also.some((c) => !r.includes(c))) bad.push(`${q} -> ${r.join(",")}`);
}
console.log(JSON.stringify({ airports: codes.size, global_missing: missing.length, code_misses: wrong.length,
  code_miss_examples: wrong.slice(0, 10), cases: CASES.length, case_fails: bad }));
process.exit(missing.length || wrong.length || bad.length ? 1 : 0);
