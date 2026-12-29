// Global layer: any pair of the world's large and medium airports. Two models, trained in
// Python on every observed route (each source's latest 12 months) and shipped as decision trees:
// "exists" = how often comparable pairs have a regular nonstop; "pax" = yearly passengers a
// regular nonstop carries on comparable routes. Both evaluated here, bit-for-bit like sklearn.

import { getJSON } from "./util.js";

const R_MI = 3958.8;
let G = null;

export async function loadGlobal() {
  if (G) return G;
  // shared cache: the search box has already fetched airports.json
  const get = (f) => getJSON(`data/global/${f}`);
  const [apts, model, obs, acc, ca] = await Promise.all(
    ["airports.json", "model.json", "observed.json", "accuracy.json", "canada_travel.json"].map(get));
  const apt = new Map();
  for (const r of apts.rows) {
    const o = Object.fromEntries(apts.cols.map((c, i) => [c, r[i]]));
    apt.set(o.iata, o);
  }
  const pairs = new Map(obs.rows.map(([a, b, pax, src]) => [`${a}-${b}`, { pax, src }]));
  const through = new Map((obs.through || []).map(([a, b, pax]) => [`${a}-${b}`, pax]));
  const throughSrc = new Map((obs.through || []).map(([a, b, , src]) => [`${a}-${b}`, src || "BITRE"]));
  const sources = [...new Set(obs.rows.map((r) => r[3]))];
  // airports with any counted route in the year: in a country whose source lists every route,
  // an airport missing here had no regular flights (not open yet, or closed)
  const active = new Set(obs.rows.flatMap((r) => [r[0], r[1]]));
  // airports with counted flights, for "is a neighbouring airport already served?" (80 km)
  const activeList = [...active].map((c) => apt.get(c)).filter(Boolean);
  // nonstops scheduled now (Wikipedia airport pages; no passenger figure) and pairs counted before
  // the data year but not in it
  const sched = new Map((obs.scheduled || []).map(([a, b, s]) => [`${a}-${b}`, { seasonal: !!s }]));
  // announced and on sale, not flying yet: { airline, start, note, src }
  const announced = new Map((obs.announced || []).map(([a, b, airline, start, note, src]) => [`${a}-${b}`, { airline, start, note, src }]));
  const lapsed = new Map((obs.lapsed || []).map(([a, b, year, pax, src]) => [`${a}-${b}`, { year, pax, src }]));
  const estat = new Set(model.estat_airports || []);
  const win = obs.windows || {};
  // the months behind a source's figure: "2024", or "the 12 months to Oct 2026"; India has separate
  // international and domestic windows (a, b: the pair, to tell which applies)
  const when = (src, a, b) => {
    let w = win[src];
    if (w && !("start" in w)) w = a && b && apt.get(a)?.cc === "IN" && apt.get(b)?.cc === "IN" ? w.dom : w.intl;
    return periodText(w, obs.year);
  };
  const near = nearIndex(apt, obs.scheduled || [], model.near_r_km);
  G = { apt, model, pairs, near, through, throughSrc, activeList, sources, active, obsYear: obs.year, acc, ca,
    sched, announced, lapsed, schedRead: obs.scheduled_read, estat, windows: win, when,
    latest: "the latest 12 months each source has published" };
  return G;
}

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const fmtYm = (ym) => `${MON[(ym % 100) - 1]} ${Math.floor(ym / 100)}`;

/** A source window as words: a calendar year as "2024", else "the 12 months to Oct 2026". */
export function periodText(w, fallback) {
  if (!w) return String(fallback);
  const y0 = Math.floor(w.start / 100), y1 = Math.floor(w.end / 100);
  if (w.start % 100 === 1 && w.end % 100 === 12 && y0 === y1) return String(y1);
  if (w.scaled) return `${fmtYm(w.start)}–${fmtYm(w.end)} (scaled to a year)`;
  return `the ${w.months} months to ${fmtYm(w.end)}`;
}

export function distMi(A, B) {
  const r = Math.PI / 180, p1 = A.lat * r, p2 = B.lat * r, dl = (B.lon - A.lon) * r;
  const h = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return R_MI * 2 * Math.asin(Math.sqrt(h));
}

const CITY_MI = 80 / 1.609344;

/** Nearby hubs, as global_model.init_near: for a pair (A, B), the airports within r km of A (not A,
 * not in B's city) with a timetable nonstop to an airport within 80 km of B, and the nearest one's
 * miles. links: timetable pairs [a, b, seasonal] (observed.json "scheduled", the same list the model used). */
export function nearIndex(apt, links, rKm = 400) {
  const list = [...apt.values()], rMi = rKm / 1.609344;
  const partners = new Map(), yearRound = new Map();
  const add = (m, a, b) => { (m.get(a) || m.set(a, new Set()).get(a)).add(b); (m.get(b) || m.set(b, new Set()).get(b)).add(a); };
  for (const [a, b, seasonal] of links) {
    if (a === b || !apt.has(a) || !apt.has(b)) continue;
    add(partners, a, b);
    if (!seasonal && apt.get(a).cc !== apt.get(b).cc) add(yearRound, a, b);  // as global_model: abroad only
  }
  const cityCache = new Map(), linkCache = new Map();
  const city = (B) => {
    let c = cityCache.get(B.iata);
    if (!c) { c = new Set(list.filter((X) => Math.abs(X.lat - B.lat) < 1.5 && distMi(B, X) <= CITY_MI).map((X) => X.iata)); cityCache.set(B.iata, c); }
    return c;
  };
  // airports with a nonstop into B's city, outside it
  const linked = (B) => {
    let s = linkCache.get(B.iata);
    if (!s) {
      const c = city(B); s = new Set();
      for (const x of c) for (const k of partners.get(x) || []) if (!c.has(k)) s.add(k);
      linkCache.set(B.iata, s);
    }
    return s;
  };
  /** { n, mi, hubs: [{ iata, mi, to }] }: A's neighbours flying to B's city */
  const side = (A, B) => {
    const hubs = [];
    for (const k of linked(B)) {
      const K = apt.get(k);
      // same country and at least as well connected abroad, as global_model.nearby_hubs
      if (k === A.iata || K.cc !== A.cc || (yearRound.get(k)?.size ?? 0) < (yearRound.get(A.iata)?.size ?? 0)) continue;
      const d = distMi(A, K);
      if (d <= rMi) hubs.push({ iata: k, mi: d, to: [...(partners.get(k) || [])].filter((x) => city(B).has(x)) });
    }
    hubs.sort((x, y) => x.mi - y.mi);
    return { n: hubs.length, mi: hubs.length ? hubs[0].mi : Infinity, hubs };
  };
  /** A's country's long-haul gateways beyond the ring (any distance) that fly to B's city, best
   * connected first: Frankfurt and Munich for Berlin-Delhi. Display only, not a model input. */
  const gateways = (A, B) => {
    if (A.cc === B.cc) return [];
    const out = [], own = yearRound.get(A.iata)?.size ?? 0;
    for (const k of linked(B)) {
      const K = apt.get(k);
      if (k === A.iata || K.cc !== A.cc || city(A).has(k) || (yearRound.get(k)?.size ?? 0) < own) continue;
      const d = distMi(A, K);
      if (d > rMi) out.push({ iata: k, mi: d, deg: yearRound.get(k)?.size ?? 0, to: [...(partners.get(k) || [])].filter((x) => city(B).has(x)) });
    }
    return out.sort((x, y) => y.deg - x.deg);
  };
  // year-round international timetable nonstop destinations of a, not counting b (as global_model.degree)
  const degree = (a, b) => { const p = yearRound.get(a); return p ? p.size - (p.has(b) ? 1 : 0) : 0; };
  // every airport outside B's city with a timetable nonstop into it (second_city.py's "flies into b's city")
  const into = (B) => [...linked(B)];
  return { side, city, rKm, partners, degree, gateways, into };
}

/** The same features as global_model.pair_features, in model.features order. ctx: anything with
 * .near (a nearIndex), such as the loaded global layer. */
export function features(model, A, B, ctx) {
  const lp = (x) => Math.log1p(x ?? 0);
  const lg = (x) => Math.log(x ?? model.gdp_default);
  const lw = (x) => (x == null ? NaN : Math.log1p(x));
  const fmin = (x, y) => (Number.isNaN(x) ? y : Number.isNaN(y) ? x : Math.min(x, y));
  const fmax = (x, y) => (Number.isNaN(x) ? y : Number.isNaN(y) ? x : Math.max(x, y));
  const pa = lp(A.pop), pb = lp(B.pop), ga = lg(A.gdp), gb = lg(B.gdp), wa = lw(A.wd), wb = lw(B.wd);
  const d = distMi(A, B);
  // reporting countries each airport links to, other than the pair's own two countries
  const conn = (X, Y) => {
    const ps = X.partners ? X.partners.split(",") : [];
    const own = (ps.includes(X.cc) ? 1 : 0) + (Y.cc !== X.cc && ps.includes(Y.cc) ? 1 : 0);
    return Math.log1p(Math.max((X.conn ?? 0) - own, 0));
  };
  const ca = conn(A, B), cb = conn(B, A);
  const ra = Math.log1p(A.reach ?? 0), rb = Math.log1p(B.reach ?? 0);
  const f = {
    lreach_lo: Math.min(ra, rb), lreach_hi: Math.max(ra, rb),
    lconn_lo: Math.min(ca, cb), lconn_hi: Math.max(ca, cb),
    lpop_lo: Math.min(pa, pb), lpop_hi: Math.max(pa, pb), lgdp_lo: Math.min(ga, gb), lgdp_hi: Math.max(ga, gb),
    lwd_lo: fmin(wa, wb), lwd_hi: fmax(wa, wb), large_n: A.large + B.large,
    ldist: Math.log(Math.max(d, 50)), same_country: A.cc === B.cc ? 1 : 0,
    lnat: A.cc === B.cc ? Math.log1p((model.nat || {})[A.cc] ?? 0) : 0,
  };
  if (model.features.includes("lnear_n_lo")) {
    const sa = ctx.near.side(A, B), sb = ctx.near.side(B, A);
    const lk = (m) => (Number.isFinite(m) ? Math.log(Math.max(m, 1)) : NaN);
    Object.assign(f, { lnear_n_lo: Math.log1p(Math.min(sa.n, sb.n)), lnear_n_hi: Math.log1p(Math.max(sa.n, sb.n)),
      lnear_mi_lo: fmin(lk(sa.mi), lk(sb.mi)), lnear_mi_hi: fmax(lk(sa.mi), lk(sb.mi)) });
  }
  if (model.features.includes("ldeg_lo")) {
    const da = ctx.near.degree(A.iata, B.iata), db = ctx.near.degree(B.iata, A.iata);
    Object.assign(f, { ldeg_lo: Math.log1p(Math.min(da, db)), ldeg_hi: Math.log1p(Math.max(da, db)) });
  }
  return { x: model.features.map((k) => f[k]), dist: d };
}

function raw(m, x) {
  let s = m.baseline;
  for (const t of m.trees) {
    let i = 0;
    while (!t[i][6]) {
      const [fi, thr, missLeft, l, r] = t[i];
      const v = x[fi];
      i = Number.isNaN(v) ? (missLeft ? l : r) : v <= thr ? l : r;
    }
    s += t[i][5];
  }
  return s;
}

export function predict(model, A, B, ctx) {
  const { x, dist } = features(model, A, B, ctx);
  return { dist, pax: Math.exp(raw(model.pax, x)), exists: 1 / (1 + Math.exp(-raw(model.exists, x))) };
}

/** Everything the verdict needs for one pair. */
export function estimate(G, a, b) {
  const A = G.apt.get(a), B = G.apt.get(b);
  if (!A || !B) return null;
  const key = a < b ? `${a}-${b}` : `${b}-${a}`;
  const p = predict(G.model, A, B, G);
  const far = new Set(["AS", "AF", "SA", "OC"]);
  const bandKey = far.has(A.cont) || far.has(B.cont) ? "far" : "near";
  const band = G.acc.bands[bandKey];
  const covered = G.model.covered.includes(A.cc) || G.model.covered.includes(B.cc);
  // No source on either end, at least one on a far continent: the route odds were never trained
  // on such pairs and, tested on hidden regions, ran low; shift them by the far hold-out's measure.
  const remote = !covered && (far.has(A.cont) || far.has(B.cont)) && G.model.remote_shift;
  if (remote) { const l = Math.log(p.exists / (1 - p.exists)) + G.model.remote_shift; p.exists = 1 / (1 + Math.exp(-l)); }
  return { A, B, key, ...p, remote: !!remote, observed: G.pairs.get(key) || null, band, bandKey, covered,
    lo: p.pax * band.p10, hi: p.pax * band.p90 };
}

/** The chance comparable pairs have a nonstop, as estimate() gives it, without the passenger model
 * (a one-stop search scores hundreds of legs and needs only this). Cached per pair. */
const legCache = new Map();
function legExists(G, a, b) {
  const k = a < b ? `${a}-${b}` : `${b}-${a}`;
  let v = legCache.get(k);
  if (v === undefined) {
    const A = G.apt.get(a), B = G.apt.get(b);
    const { x } = features(G.model, A, B, G);
    v = 1 / (1 + Math.exp(-raw(G.model.exists, x)));
    const far = new Set(["AS", "AF", "SA", "OC"]);
    const covered = G.model.covered.includes(A.cc) || G.model.covered.includes(B.cc);
    if (!covered && (far.has(A.cont) || far.has(B.cont)) && G.model.remote_shift) {
      v = 1 / (1 + Math.exp(-(Math.log(v / (1 - v)) + G.model.remote_shift)));
    }
    if (legCache.size > 200000) legCache.clear();
    legCache.set(k, v);
  }
  return v;
}

/** One-stop ways to make the trip: hubs where both legs fit an aircraft's range and the detour is
 * under 40%. A leg counts as flown when a source reports it (1,000+ passengers in the year);
 * otherwise it carries the model's chance that comparable pairs have a nonstop. */
export function oneStop(G, a, b, maxMi, hoursFor, n = 4) {
  const A = G.apt.get(a), B = G.apt.get(b);
  if (!A || !B) return [];
  const direct = distMi(A, B), out = [];
  const key = (x, y) => (x < y ? `${x}-${y}` : `${y}-${x}`);
  for (const C of G.apt.values()) {
    if (!C.large || C.iata === a || C.iata === b) continue;
    const d1 = distMi(A, C), d2 = distMi(C, B);
    if (d1 > maxMi || d2 > maxMi || d1 + d2 > direct * 1.4) continue;
    const legs = [[a, C.iata, d1], [C.iata, b, d2]].map(([x, y, d]) => {
      // a leg is flown when a source counts a regular route on it (10,000+ a year, the site's floor:
      // Delhi-Boston's 1,628 are occasional flights, not a way to make the trip) or a timetable lists it
      const c = G.pairs.get(key(x, y)), o = c && c.pax >= (G.model.min_pax ?? 10000) ? c : null;
      const sched = !o && !!G.near?.partners.get(x)?.has(y);
      return { from: x, to: y, dist: d, observed: o ? o.pax : null, sched, p: o || sched ? 1 : legExists(G, x, y) };
    });
    // the thinner leg's counted traffic: among hubs where both legs fly, the busier connection first
    const thin = Math.min(...legs.map((l) => l.observed ?? (l.sched ? 1 : 0)));
    out.push({ hub: C, legs, dist: d1 + d2, score: legs[0].p * legs[1].p, thin, hours: hoursFor(d1) + hoursFor(d2) });
  }
  out.sort((x, y) => y.score - x.score || y.thin - x.thin || x.dist - y.dist);
  return out.slice(0, n);
}

/** Airports with counted flights within km of X (X included when it has flights). */
export function nearActive(G, X, km = 80) {
  const mi = km / 1.609344;
  return G.activeList.filter((Y) => Math.abs(Y.lat - X.lat) < 1.2 && distMi(X, Y) <= mi);
}

/** The busiest regular route counted between the neighbourhoods of A and B (80 km), if any:
 * the city pair is already served even when this exact airport pair is not. */
export function servedNearby(G, A, B, minPax = 10000) {
  const na = nearActive(G, A), nb = nearActive(G, B);
  let best = null;
  for (const x of na) for (const y of nb) {
    if (x.iata === y.iata) continue;
    const k = x.iata < y.iata ? `${x.iata}-${y.iata}` : `${y.iata}-${x.iata}`;
    const o = G.pairs.get(k);
    if (o && o.pax >= minPax && (!best || o.pax > best.pax)) best = { a: x.iata, b: y.iata, ...o };
  }
  return best;
}

/** People travelling the pair today with a connection: the nonstop estimate with the measured
 * first-nonstop effect taken out (passengers grow by e^effect when a first nonstop starts; the
 * effect is a difference-in-differences on real US launches, meta.effects.stimulation). */
export function travelToday(pax, effects) {
  return pax / Math.exp(effects.stimulation.effect);
}
