// Checks the browser's tree evaluator against sklearn's own predictions (accuracy.json samples).
import { readFileSync } from "node:fs";
import { nearIndex, predict, travelToday } from "../site/js/global.js";
import { compute } from "../site/js/econ.js";
const dir = new URL("../site/data/global/", import.meta.url);
const J = (f) => JSON.parse(readFileSync(new URL(f, dir)));
const apts = J("airports.json"), model = J("model.json"), acc = J("accuracy.json"), obs = J("observed.json");
const pairs = new Map(obs.rows.map(([a, b, pax]) => [`${a}-${b}`, { pax }]));
const apt = new Map(apts.rows.map((r) => [r[0], Object.fromEntries(apts.cols.map((c, i) => [c, r[i]]))]));
const ctx = { near: nearIndex(apt, obs.scheduled || [], model.near_r_km) };
let worstP = 0, worstE = 0, off = 0;
for (const [a, b, p, e] of acc.samples) {
  const q = predict(model, apt.get(a), apt.get(b), ctx);
  worstP = Math.max(worstP, Math.abs(q.pax / p - 1));
  if (Math.abs(q.pax / p - 1) > 0.005) off++;
  worstE = Math.max(worstE, Math.abs(q.exists - e));
}
// A pair whose distance sits on a tree split can flip on the last floating-point digit (JS vs numpy
// trig), so allow up to 2% of samples off by under 5%; anything more means the export broke.
// The economics sums close: at the break-even fare revenue equals cost; at the break-even share of
// seats filled (for a typed fare), revenue equals cost too.
const meta = JSON.parse(readFileSync(new URL("../meta.json", dir)));
const D = { meta };
const sun = meta.aircraft.find((a) => a.cabins?.F);
let econOk = true;
for (const dist of [3000, 7852, 10576]) {
  for (const a of [sun, meta.aircraft.find((x) => x.type === "Boeing 787-9")]) {
    const x = { dist, seats: a.seats, cabins: a.cabins, hull: a.hull_seats, weekly: 7, lf: 0.8, demand: null, ulrExtra: 0.1 };
    const r = compute(D, x);
    if (Math.abs(r.revFl / r.costFl - 1) > 1e-9) econOk = false;
    const t = compute(D, { ...x, fareY: r.beY * 1.3 });
    const atBe = compute(D, { ...x, fareY: r.beY * 1.3, lf: t.beLf });
    if (Math.abs(atBe.revFl / atBe.costFl - 1) > 1e-9) econOk = false;
  }
}
// Travel today = nonstop estimate / (1 + measured first-nonstop growth); tied to meta.effects.
const tt = travelToday(176000, meta.effects), ttOk = Math.abs(tt * Math.exp(meta.effects.stimulation.effect) - 176000) < 1e-6 && tt < 176000;
econOk = econOk && ttOk;
console.log(JSON.stringify({ travel_today_ok: ttOk, n: acc.samples.length, off, worst_pax_rel: worstP, worst_exists_abs: worstE, economics_close: econOk }));
process.exit(off <= acc.samples.length * 0.02 && worstP < 0.05 && worstE < 0.01 && econOk ? 0 : 1);
