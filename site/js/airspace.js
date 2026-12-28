// Closed airspace and terrain: the shortest path an airline may legally fly between two airports.
//
// Rules and outlines come from data/airspace.toml via site/data/global/airspace.json. One rule bars
// airlines registered in some countries (or everyone) from an area: Pakistan to Indian airlines,
// Russia to European and North American ones, the Tibetan plateau to all (terrain, not law). A path
// that clears every outline barred to the airline is found on a visibility graph of corner points set
// just outside the outlines, joined by great circles (A* search). It is a floor on the real distance:
// airways, winds and traffic flow add more.
//
// This is the only implementation: the Python exports call it through scripts/airspace_batch.mjs.

const R_MI = 3958.8;
const RAD = Math.PI / 180;
export const MAX_DETOUR = 2.5;  // beyond this many times the great circle, no airline would fly it

const vec = (lon, lat) => { const a = lat * RAD, o = lon * RAD; return [Math.cos(a) * Math.cos(o), Math.cos(a) * Math.sin(o), Math.sin(a)]; };
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm = (a) => { const l = Math.hypot(a[0], a[1], a[2]); return l ? [a[0] / l, a[1] / l, a[2] / l] : null; };
const ang = (a, b) => Math.atan2(Math.hypot(...cross(a, b)), dot(a, b));
const toLonLat = (v) => [Math.atan2(v[1], v[0]) / RAD, Math.asin(Math.max(-1, Math.min(1, v[2]))) / RAD];

/** Prepare the exported rules once: unit vectors, a bounding cap per outline, corner points. */
export function prepare(json) {
  const rules = json.rules.map((r) => {
    const polys = r.polys.map((ring) => {
      const v = ring.map(([x, y]) => vec(x, y));
      const c = norm(v.reduce((s, p) => [s[0] + p[0], s[1] + p[1], s[2] + p[2]], [0, 0, 0])) || v[0];
      return { ring, v, c, r: Math.max(...v.map((p) => ang(c, p))) };
    });
    const nodes = r.nodes.flatMap((ring) => ring.slice(0, -1).map(([x, y]) => ({ ll: [x, y], v: vec(x, y) })));
    return { ...r, polys, nodeList: nodes };
  });
  return { built: json.built, rules, graphs: new Map() };
}

function inside(poly, ll) {
  const [x, y] = ll, R = poly.ring;
  let inn = false;
  for (let i = 0, j = R.length - 1; i < R.length; j = i++) {
    const [xi, yi] = R[i], [xj, yj] = R[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inn = !inn;
  }
  return inn;
}

// angular distance from point c to the arc p-q
function distToArc(c, p, q, n) {
  const s = dot(c, n);
  const x = norm([c[0] - s * n[0], c[1] - s * n[1], c[2] - s * n[2]]);
  if (x && dot(cross(p, x), n) >= 0 && dot(cross(x, q), n) >= 0) return Math.asin(Math.min(1, Math.abs(s)));
  return Math.min(ang(c, p), ang(c, q));
}

function arcsCross(p, q, n1, c, d) {
  const n2 = cross(c, d);
  const t = norm(cross(n1, n2));
  if (!t) return false;
  for (const x of [t, [-t[0], -t[1], -t[2]]]) {
    if (dot(cross(p, x), n1) >= 0 && dot(cross(x, q), n1) >= 0 && dot(cross(c, x), n2) >= 0 && dot(cross(x, d), n2) >= 0) return true;
  }
  return false;
}

/** Does the great circle p->q (unit vectors, lon/lat) touch this outline? */
function hits(poly, p, q, pll, qll) {
  const n = norm(cross(p, q));
  if (!n) return inside(poly, pll);
  if (distToArc(poly.c, p, q, n) > poly.r + 1e-4) return false;
  if (inside(poly, pll) || inside(poly, qll)) return true;
  const V = poly.v;
  for (let i = 0; i < V.length - 1; i++) if (arcsCross(p, q, n, V[i], V[i + 1])) return true;
  return false;
}

const miles = (a, b) => ang(a, b) * R_MI;
const regOf = (X) => X.cc || X.co;

/** The rules that bar this airline on this pair, and whether either airport is shut to it outright. */
export function activeRules(S, cc, A, B) {
  const all = [];
  let shut = null;
  for (const r of S.rules) {
    if (r.barred !== "all" && !r.barred.includes(cc)) continue;
    const endIn = [A, B].some((X) => r.polys.some((p) => inside(p, [X.lon, X.lat])));
    if (r.except_inside && endIn) continue;  // terrain: flights to airports on the plateau still go
    if (r.kind !== "terrain" && [A, B].some((X) => r.area.includes(regOf(X)))) shut = shut || r;
    all.push(r);
  }
  return { rules: all, shut };
}

/** Shortest legal path for an airline registered in `cc` from A to B ({lat, lon, cc}). */
export function legalPath(S, cc, A, B) {
  const pa = vec(A.lon, A.lat), pb = vec(B.lon, B.lat);
  const gc = miles(pa, pb);
  const { rules, shut } = activeRules(S, cc, A, B);
  if (shut) return { cc, gc, mi: null, blocked: true, shut: shut.id, avoid: [shut.id], path: [] };
  const polys = rules.flatMap((r) => r.polys.map((p) => ({ p, id: r.id })));
  const hitBy = (u, v) => polys.filter(({ p }) => hits(p, u.v, v.v, u.ll, v.ll));
  const a = { v: pa, ll: [A.lon, A.lat] }, b = { v: pb, ll: [B.lon, B.lat] };
  const onGc = [...new Set(hitBy(a, b).map((h) => h.id))];
  if (!onGc.length) return { cc, gc, mi: gc, blocked: false, avoid: [], path: [a.ll, b.ll] };

  // corner points outside every barred outline, then A* with visibility tested as edges are needed;
  // corner-to-corner visibility depends only on the rule set, so it is kept between pairs
  const key = rules.map((r) => r.id).join("|");
  let G = S.graphs.get(key);
  if (!G) {
    const corners = rules.flatMap((r) => r.nodeList).filter((n) => !polys.some(({ p }) => inside(p, n.ll)));
    G = { corners, vis: new Uint8Array(corners.length * corners.length) };
    S.graphs.set(key, G);
  }
  const nodes = [a, b, ...G.corners], M = G.corners.length;
  const test = (i, j) => !polys.some(({ p }) => hits(p, nodes[i].v, nodes[j].v, nodes[i].ll, nodes[j].ll));
  const clear = (i, j) => {
    if (i < 2 || j < 2) return test(i, j);
    const k = (i - 2) * M + (j - 2);
    if (!G.vis[k]) { const c = test(i, j) ? 1 : 2; G.vis[k] = c; G.vis[(j - 2) * M + (i - 2)] = c; }
    return G.vis[k] === 1;
  };
  const N = nodes.length, g = new Float64Array(N).fill(Infinity), prev = new Int32Array(N).fill(-1), done = new Uint8Array(N);
  const h = (i) => miles(nodes[i].v, pb);
  g[0] = 0;
  const open = new Set([0]);
  while (open.size) {
    let u = -1, best = Infinity;
    for (const i of open) { const f = g[i] + h(i); if (f < best) { best = f; u = i; } }
    if (u === 1) break;
    if (best > MAX_DETOUR * gc) break;
    open.delete(u); done[u] = 1;
    for (let v = 1; v < N; v++) {
      if (done[v]) continue;
      const w = g[u] + miles(nodes[u].v, nodes[v].v);
      if (w >= g[v] || w + h(v) > MAX_DETOUR * gc) continue;
      if (!clear(u, v)) continue;
      g[v] = w; prev[v] = u; open.add(v);
    }
  }
  if (!isFinite(g[1]) || g[1] > MAX_DETOUR * gc) return { cc, gc, mi: null, blocked: true, avoid: onGc, path: [] };
  const path = [];
  for (let i = 1; i !== -1; i = prev[i]) path.unshift(nodes[i].ll);
  return { cc, gc, mi: g[1], blocked: false, avoid: onGc, path };
}

/** Both ends' own airlines (one side for a domestic pair); `best` is the shorter legal path. */
export function homeSides(S, A, B) {
  const ccs = [...new Set([regOf(A), regOf(B)])];
  const sides = ccs.map((cc) => legalPath(S, cc, A, B));
  const ok = sides.filter((s) => !s.blocked).sort((x, y) => x.mi - y.mi);
  return { sides, best: ok[0] || null, gc: sides[0].gc };
}

export const ruleById = (S, id) => S.rules.find((r) => r.id === id);

let loaded;
/** Browser: load and prepare once. */
export function loadAirspace(url = "data/global/airspace.json") {
  loaded ||= fetch(url).then((r) => r.json()).then(prepare);
  return loaded;
}

/** One line for a list row from an export's air note ({mi, cc, sides: [[cc, mi|null, [rule ids]]]}):
 * who cannot fly it, who flies notably farther, else how far the best path goes around. "" if nothing applies. */
export function airLine(air, S, countryName) {
  if (!air) return "";
  const THE = /^(United |Netherlands|Philippines|Bahamas|Gambia|Maldives|Czech Republic|Dominican Republic|Central African|Comoros)/;
  const nm = (cc) => { const n = countryName(cc); return THE.test(n) ? `the ${n}` : n; };
  const names = (ids) => ids.map((id) => (S?.rules.find((r) => r.id === id)?.name || id).split(",")[0].replace(/^The /, "the "));
  const area = (ids) => {
    const n = names(ids), air = n.filter((x) => / airspace$/.test(x)).map((x) => x.replace(/ airspace$/, "")), other = n.filter((x) => !/ airspace$/.test(x));
    const and = (xs) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
    return and([...(air.length ? [`${and(air)} airspace`] : []), ...other]);
  };
  const mi = (x) => (Math.round(x / 10) * 10).toLocaleString("en-US");
  const parts = [];
  for (const [cc, m, ids] of air.sides) {
    if (m == null) parts.push(`airlines from ${nm(cc)} cannot fly it (${area(ids)})`);
    else if (air.mi != null && m > air.mi * 1.02) parts.push(`airlines from ${nm(cc)} fly about ${mi(m)} mi around ${area(ids)}`);
  }
  const best = air.sides.find(([cc]) => cc === air.cc);
  if (!parts.length && best && best[2].length) parts.push(`flown about ${mi(air.mi)} mi, around ${area(best[2])}`);
  const t = parts.join("; ");
  return t ? t[0].toUpperCase() + t.slice(1) : "";
}

export { toLonLat };
