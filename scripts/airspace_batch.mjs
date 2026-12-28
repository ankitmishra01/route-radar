// Flown distances for many pairs at once, for the Python exports (src/route_radar/airspace.py).
// stdin: [{a, b, A:{lat,lon,cc}, B:{lat,lon,cc}}]; argv[2]: airspace.json. stdout: one result per pair.
import { readFileSync } from "node:fs";
import { prepare, homeSides } from "../site/js/airspace.js";

const S = prepare(JSON.parse(readFileSync(process.argv[2], "utf8")));
const rows = JSON.parse(readFileSync(0, "utf8"));
const r1 = (x) => (x == null ? null : Math.round(x));
const out = rows.map(({ a, b, A, B }) => {
  const h = homeSides(S, A, B);
  return { a, b, gc: r1(h.gc), mi: r1(h.best?.mi), cc: h.best?.cc ?? null, blocked: !h.best,
    sides: h.sides.map((s) => ({ cc: s.cc, mi: r1(s.mi), blocked: s.blocked, avoid: s.avoid })) };
});
process.stdout.write(JSON.stringify(out));
