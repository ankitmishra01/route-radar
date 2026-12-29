// Shared helpers: formatting, geometry, the in-browser route model.

export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export const fmtInt = (x) => (x == null ? "–" : Math.round(x).toLocaleString("en-US"));
export function fmtMoney(x) {
  if (x == null || !isFinite(x)) return "–";
  const s = x < 0 ? "−" : "";
  const a = Math.abs(x);
  if (a >= 1e9) return `${s}$${(a / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${s}$${(a / 1e6).toFixed(a >= 1e8 ? 0 : 1)}M`;
  if (a >= 1e4) return `${s}$${(a / 1e3).toFixed(0)}K`;
  if (a >= 1e3) return `${s}$${Math.round(a).toLocaleString("en-US")}`;  // fares stay exact
  return `${s}$${a.toFixed(0)}`;
}
export const fmtPct = (x, d = 0) => (x == null || !isFinite(x) ? "–" : `${(x * 100).toFixed(d)}%`);
export const fmtSignedPct = (x) => (x == null || !isFinite(x) ? "–" : `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(0)}%`);
export const fmtMi = (x) => `${fmtInt(x)}\u00a0mi`;

export function haversine(a, b) {
  const r = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * r) / 2) ** 2 +
    Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(((b.lon - a.lon) * r) / 2) ** 2;
  return 3958.8 * 2 * Math.asin(Math.sqrt(h));
}

export const pairKey = (x, y) => (x < y ? `${x}-${y}` : `${y}-${x}`);
export const sigmoid = (z) => 1 / (1 + Math.exp(-z));

export function monthRanges(months) {
  const s = new Set(months);
  if (!s.size) return "";
  if (s.size === 12) return "year-round";
  const prev = (m) => ((m + 10) % 12) + 1;
  const next = (m) => (m % 12) + 1;
  const starts = [...s].sort((a, b) => a - b).filter((m) => !s.has(prev(m)));
  return starts.map((st) => {
    let e = st;
    while (s.has(next(e))) e = next(e);
    return st === e ? MONTHS[st - 1] : `${MONTHS[st - 1]}–${MONTHS[e - 1]}`;
  }).join(", ");
}

/** Possessive of a name: "Delta's", "American Airlines'". */
export const poss = (n) => (n.endsWith("s") ? `${n}'` : `${n}'s`);
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---------- tooltip ----------
const tip = () => document.getElementById("tooltip");
export function showTip(evt, html) {
  const t = tip();
  t.innerHTML = html;
  t.hidden = false;
  const pad = 14;
  const w = t.offsetWidth, h = t.offsetHeight;
  let x = evt.clientX + pad, y = evt.clientY + pad;
  if (x + w > window.innerWidth - 8) x = evt.clientX - w - pad;
  if (y + h > window.innerHeight - 8) y = evt.clientY - h - pad;
  t.style.left = `${x}px`;
  t.style.top = `${y}px`;
}
export const hideTip = () => { tip().hidden = true; };

export const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------- the route model, mirrored from Python (model.py, pipeline.py) ----------
export const LAUNCH_PHRASES = {
  log_od: ["big existing passenger flow", "little passenger demand today"],
  log_mkt_od: ["large city-pair market", "small city-pair market"],
  log_grav: ["demand model expects strong nonstop traffic", "demand model expects weak traffic"],
  brand_od_share: ["airline already carries these passengers via connections", "passengers mostly fly other airlines"],
  log_brand_od: ["airline already sells many tickets here", "airline sells few tickets here"],
  log_dist: ["longer flight", "short flight"],
  dist_ratio: ["long flight for this fleet", "comfortably within the fleet's range"],
  fare_per_mile: ["high fares per mile", "low fares per mile"],
  n_comp_all: ["market already proven by other airlines", "no one else flies it nonstop"],
  log_comp_seats: ["rivals fly lots of seats", "little rival capacity"],
  hub_big: ["anchored at one of the airline's big bases", "no strong base at either end"],
  hub_small: ["airline is strong at both ends", "weak presence at the smaller end"],
  both_stations: ["airline already serves both airports", "would need a new station"],
  prev_served: ["airline flew it recently (resumption)", "not flown recently"],
  brand_growth: ["airline is growing", "airline is shrinking"],
  nonstop_share: ["travellers here already fly nonstop", "travellers mostly connect today"],
};

/** Feature vector for brand b on pair p (mirrors features._common_features). */
// the airline's own O&D ticket revenue on the pair (10% sample scaled), for cannibalization
export function brandOdRev(D, b, A, B) {
  return ((D.pairs.brand_od[pairKey(A, B)] || {})[b] || [0, 0])[1];
}
/** LGA (1,500 mi, Denver excepted) and DCA (1,250 mi) perimeter rules: returns the rule broken, or null. */
export function perimeterBreak(D, A, B, dist) {
  for (const [apt, other] of [[A, B], [B, A]]) {
    const r = D.meta.perimeter?.[apt];
    if (r && dist > r[0] && !r[1].includes(other))
      return `${apt} has a ${r[0].toLocaleString()}-mile federal perimeter rule${r[1].length ? ` (${r[1].join(", ")} excepted)` : ""}`;
  }
  return null;
}
export function launchFeatures(D, b, A, B, dist) {
  const key = pairKey(A, B);
  const p = D.pairIndex.get(key) || {};
  const prof = D.meta.brand_profile[b];
  const apts = D.pairs.brand_apts[b] || {};
  const da = apts[A] || 0, db = apts[B] || 0;
  const od = p.od || 0;
  const bodv = (D.pairs.brand_od[key] || {})[b] || [0, 0];
  const bod = bodv[0];
  const rawFare = p.fare || Math.exp(prof.fare_c + prof.fare_e * Math.log(Math.max(dist, 50)));
  return {
    log_od: Math.log1p(od),
    log_mkt_od: Math.log1p(p.mkt || od),
    log_grav: Math.log1p(p.grav || 0),
    brand_od_share: od > 0 ? bod / od : 0,
    log_brand_od: Math.log1p(bod),
    log_dist: Math.log(dist),
    dist_ratio: dist / prof.max_dist,
    fare_per_mile: Math.log(rawFare / Math.max(dist, 100)),
    n_comp_all: p.nb || 0,
    log_comp_seats: Math.log1p(p.ps || 0),
    hub_big: Math.log1p(Math.max(da, db)),
    hub_small: Math.log1p(Math.min(da, db)),
    both_stations: da > 0 && db > 0 ? 1 : 0,
    prev_served: D.prevSet[b]?.has(key) ? 1 : 0,
    brand_growth: prof.growth,
    nonstop_share: p.ns || 0,
    // for the passenger-sizing model
    n_comp: p.nb || 0,
  };
}

export function scoreLaunch(D, b, f) {
  const m = D.meta.models.launch;
  let z = m.intercept + (m.coef[`brand_${b}`] || 0);
  const contrib = {};
  for (const k of m.features) {
    const sd = m.std[k] || 1;
    let x = (f[k] - m.mean[k]) / sd;
    if (!isFinite(x)) x = 0;
    x = Math.max(-5, Math.min(5, x));
    contrib[k] = { c: m.coef[k] * x, high: x > 0 };
    z += m.coef[k] * x;
  }
  return { prob: sigmoid(z), contrib };
}

/** Passengers, seats, revenue, cost and margin for brand b flying the pair. */
// Annual cost of flying a route. Mirrors costs.new_route_cost in the pipeline:
// direct flying cost (airborne hours x cost per hour for the aircraft size, from Form 41
// P-5.2, times the airline's own factor) + overhead per departure and per seat-mile
// (paid full or empty) + overhead per passenger carried.
export function routeCost(D, prof, dist, seatsPerDep, seatsYear, paxYear) {
  const cc = D.meta.cost_curve, at = D.meta.airtime;
  const hrs = at.c + at.k * dist;
  const depsOw = seatsYear / seatsPerDep;
  const cph = Math.exp(cc.a + cc.b * Math.log(Math.max(seatsPerDep, 5)));
  const seatCost = depsOw * hrs * cph * prof.brand_factor + seatsYear * prof.ind_seat + seatsYear * dist * prof.ind_asm;
  const paxCost = paxYear * prof.ind_pax;
  return { cost: seatCost + paxCost, seatCps: seatCost / seatsYear, paxCost: prof.ind_pax, hrs };
}

// Break-even share of seats for a flown route: seat-driven cost per seat over the fare net of
// per-passenger cost. cps = total cost / seats, lf = load factor, paxCost = brand ind_pax.
// Mirrors economics.route_action.
export function breakEvenLf(cps, fare, lf, paxCost) {
  return (cps - paxCost * lf) / (fare - paxCost);
}

// Size and price a new route for one airline. opts (what-if): fare, weekly, seatsPerDep,
// elasticity. Passengers respond to a fare change with the price elasticity and are capped
// at the seats flown.
export function sizeRoute(D, b, f, dist, opts = {}) {
  const pm = D.meta.pax_model;
  const prof = D.meta.brand_profile[b];
  const eff = D.meta.effects, variant = D.meta.sizing_backtest?.chosen || "plain";
  const served = (f.n_comp_all || 0) > 0;
  // Mirrors pipeline.py size(): travel after the launch grows by the measured effect of a
  // first nonstop (or of one more airline), and one more airline lowers fares (measured).
  const demandAdj = variant !== "plain" && eff ? (served ? eff.entry_pax_any.effect : eff.stimulation.effect) : 0;
  const fareAdj = variant === "demand_fare_adj" && eff && served ? Math.exp(eff.entry_fares_any.effect) : 1;
  let z = pm.intercept + (pm.brand[b] || 0);
  for (const k of pm.features) z += pm.coef[k] * (k === "log_od" ? f[k] + demandAdj : f[k]);
  const basePax = Math.exp(z);
  const baseFare = Math.exp(prof.fare_c + prof.fare_e * Math.log(Math.max(dist, 50))) * prof.k_rev * fareAdj;
  const fare = opts.fare ?? baseFare;
  const elasticity = opts.elasticity ?? -1.2;
  let pax = basePax * Math.pow(fare / baseFare, elasticity);
  // Mirrors pipeline.py: the airline's typical aircraft on a real schedule, never fewer
  // than MIN_WEEKLY_RT round trips a week, so thin markets pay for their empty seats.
  const gauge = opts.seatsPerDep ?? prof.gauge;
  const weekly = opts.weekly ?? Math.max(pax / (2 * 52 * gauge * prof.med_lf), D.meta.min_weekly_rt);
  const seats = weekly * 52 * 2 * gauge;
  pax = Math.min(pax, seats);
  const c = routeCost(D, prof, dist, gauge, seats, pax);
  const rev = pax * fare;
  // the airline's own connecting tickets on this pair move onto the new flight; half of the
  // freed seats are assumed resold (config RECAPTURE_RESALE)
  const cann = (opts.brandOdRev || 0) * prof.k_rev;
  const netMargin = rev - c.cost - (1 - (D.meta.recapture_resale ?? 0.5)) * cann;
  // chance of making money: share of past launches with a similar estimated margin that made money
  // 80% split-conformal range on passengers (pipeline.py pax_interval): estimate x exp(quantiles of
  // past log errors), before the seat cap
  const pi = D.meta.pax_interval?.live;
  const uncapped = basePax * Math.pow(fare / baseFare, elasticity);
  const paxLo = pi ? uncapped * Math.exp(pi.lo) : null, paxHi = pi ? uncapped * Math.exp(pi.hi) : null;
  const pc = D.meta.profit_calibration;
  const mpct = (rev - c.cost) / rev;
  const pProfit = pc ? 1 / (1 + Math.exp(-(pc.a + pc.b * Math.min(Math.max(mpct, pc.clip[0]), pc.clip[1])))) : null;
  return {
    cann, netMargin, pProfit, paxLo, paxHi, mph: (rev - c.cost) / (c.hrs * seats / gauge), demandAdj, fareAdj,
    pax, seats, fare, baseFare, basePax, rev, cost: c.cost, margin: rev - c.cost, mpct: (rev - c.cost) / rev,
    weekly, gauge, lf: pax / seats, cps: c.cost / seats, seatCps: c.seatCps, paxCost: c.paxCost, hrs: c.hrs,
    beLf: c.seatCps / (fare - c.paxCost),            // share of seats that must sell at this fare
    beFare: c.seatCps / prof.med_lf + c.paxCost,     // fare needed at the airline's usual load factor
    bePax: c.seatCps * seats / (fare - c.paxCost),   // passengers a year needed on this schedule
  };
}

// +1: a high value should help a launch; -1: should hurt; 0: either way reads fine.
// Correlated features can carry "backwards" coefficients inside the model (e.g. a high
// value of one demand measure offsetting another); those are left out of the reasons.
export const LAUNCH_INTUITION = {
  log_od: 1, log_mkt_od: 1, log_grav: 1, brand_od_share: 1, log_brand_od: 1, log_dist: 0,
  dist_ratio: -1, fare_per_mile: 1, n_comp_all: 0, log_comp_seats: 0, hub_big: 1, hub_small: 1,
  both_stations: 1, prev_served: 1, brand_growth: 1, nonstop_share: 0,
};
function reads(intuition, k, v) {
  const d = intuition[k] ?? 0;
  if (d === 0) return true;
  const helps = v.c > 0;
  return (v.high ? d > 0 : d < 0) === helps;
}
export function topReasons(contrib, phrases, n = 3, intuition = LAUNCH_INTUITION) {
  const arr = Object.entries(contrib).filter(([k, v]) => reads(intuition, k, v)).sort((a, b) => b[1].c - a[1].c);
  const pros = arr.filter(([, v]) => v.c > 0.05).slice(0, n).map(([k, v]) => phrases[k]?.[v.high ? 0 : 1] || k);
  const cons = arr.filter(([, v]) => v.c < -0.05).sort((a, b) => a[1].c - b[1].c).slice(0, n)
    .map(([k, v]) => phrases[k]?.[v.high ? 0 : 1] || k);
  return { pros, cons };
}

/** Seasonality for a pair from the two airports' monthly passenger index. */
export function pairSeason(apA, apB) {
  if (!apA?.s || !apB?.s) return null;
  let idx = apA.s.map((v, i) => Math.sqrt(Math.max(v, 0.05) * Math.max(apB.s[i], 0.05)));
  const mean = idx.reduce((s, v) => s + v, 0) / 12;
  idx = idx.map((v) => v / mean);
  const min = Math.min(...idx);
  const strong = idx.map((v, i) => (v >= 0.95 ? i + 1 : 0)).filter(Boolean);
  const peak = idx.map((v, i) => (v >= 1.0 ? i + 1 : 0)).filter(Boolean);
  return { idx, yearRound: min >= 0.8, strong: monthRanges(strong), peak: monthRanges(peak) };
}

/** d3.json, fetched once per URL: several sections read the same file. */
const jsonCache = new Map();
export function getJSON(url) {
  if (!jsonCache.has(url)) jsonCache.set(url, d3.json(url));
  return jsonCache.get(url);
}

// ---------- CSV download ----------
/** The button every data table carries, beside "Show more". */
export const CSV_BTN = `<button type="button" class="ghost csv" title="Download every row this table holds with the current filters, as a CSV file">Download CSV</button>`;

/** CSV text: a header row, then one line per row. cols: [[header, key or (row) => value], ...].
 * Values go out raw (numbers unformatted, shares as fractions); text is quoted when it needs it. */
export function toCSV(cols, rows) {
  const cell = (v) => {
    if (v == null || (typeof v === "number" && !isFinite(v))) return "";
    const s = String(v);
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const val = (r, f) => (typeof f === "function" ? f(r) : r[f]);
  return [cols.map(([h]) => cell(h)).join(","), ...rows.map((r) => cols.map(([, f]) => cell(val(r, f))).join(","))].join("\r\n") + "\r\n";
}

/** Save rows as route-radar-<page>-<table>.csv. */
export function downloadCSV(table, cols, rows) {
  const page = document.body.dataset.page || "site";
  const url = URL.createObjectURL(new Blob(["﻿" + toCSV(cols, rows)], { type: "text/csv;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: `route-radar-${page}-${table}.csv` });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/** Wire the .csv button inside host to download rows (an array, or a function giving one). */
export function bindCSV(host, table, cols, rows) {
  host?.querySelector(".csv")?.addEventListener("click", (e) => {
    e.stopPropagation();
    downloadCSV(table, cols, typeof rows === "function" ? rows() : rows);
  });
}

/** Distance an aircraft can fly in service: published range less a 10% reserve, or, for an
 * aircraft whose figure is its planned mission (Project Sunrise), that mission. */
export function usable(a) {
  return a.usable ?? a.range * 0.9;
}

// The city a traveller would name. The airport table's town is often a suburb or district
// ("Ingliston, Edinburgh", "Kuta, Badung", "Sydney (Mascot)"); known cases are named here,
// the rest drop "(district)" and anything after the first comma.
export const CITY_NAME = {
  EWR: "New York", JFK: "New York", LGA: "New York", NRT: "Tokyo", HND: "Tokyo", KIX: "Osaka", ICN: "Seoul", GMP: "Seoul",
  CGK: "Jakarta", TPE: "Taipei", TSA: "Taipei", GIG: "Rio de Janeiro", GRU: "São Paulo", EZE: "Buenos Aires",
  LGW: "London", STN: "London", LTN: "London", LCY: "London", BVA: "Paris", CDG: "Paris", ORY: "Paris", CRL: "Brussels",
  MXP: "Milan", BGY: "Milan", DWC: "Dubai", YYZ: "Toronto", YUL: "Montreal", IAD: "Washington", DCA: "Washington",
  BWI: "Washington", KUL: "Kuala Lumpur", PKX: "Beijing", PEK: "Beijing", PVG: "Shanghai", SVO: "Moscow", DME: "Moscow",
  VKO: "Moscow", DPS: "Bali", EDI: "Edinburgh", EMA: "East Midlands", ACE: "Lanzarote", ADB: "Izmir", ATH: "Athens",
  DJE: "Djerba", FEZ: "Fez", GOI: "Goa", GOX: "Goa", MCT: "Muscat", MFM: "Macau", NAP: "Naples", PTY: "Panama City",
  CAN: "Guangzhou", TFU: "Chengdu", KHH: "Kaohsiung", MNL: "Manila", SYD: "Sydney", NQZ: "Astana",
  MRS: "Marseille", LYS: "Lyon", NCE: "Nice", TLS: "Toulouse", BSL: "Basel", MUC: "Munich", FRA: "Frankfurt",
  AMS: "Amsterdam", RTM: "Rotterdam", MAN: "Manchester", BHX: "Birmingham", BRS: "Bristol", NBE: "Enfidha",
  RAK: "Marrakesh", RBA: "Rabat", CMN: "Casablanca", ALG: "Algiers", ORN: "Oran", COV: "Adana", ASR: "Kayseri",
  ESB: "Ankara", SAW: "Istanbul", IST: "Istanbul", COK: "Kochi", CCJ: "Kozhikode", IXC: "Chandigarh", ATQ: "Amritsar",
  PUJ: "Punta Cana", SDQ: "Santo Domingo", REC: "Recife", NAT: "Natal", BEL: "Belém", SSA: "Salvador",
  NKG: "Nanjing", HFE: "Hefei", HGH: "Hangzhou", SZX: "Shenzhen", ECN: "Nicosia (Ercan)", PFO: "Paphos",
};
export const cityName = (code, raw) =>
  CITY_NAME[code] || String(raw || code).replace(/\s*\(.*?\)/g, "").split(/[,/]/)[0].trim() || code;
// "34 in 100" with a short bar, for a probability column
export const chanceCell = (p) => {
  const t = p >= 0.995 ? "99+ in 100" : p >= 0.01 ? `${Math.round(p * 100)} in 100` : "under 1 in 100";
  return `<td class="n chance"><span class="chance-bar" aria-hidden="true"><i style="width:${Math.max(2, Math.min(100, p * 100)).toFixed(0)}%"></i></span>${t}</td>`;
};

/** Long tables (more than 14 rows) show their first 10 and a button for the rest. Watches the page,
 * since most tables are drawn after the data loads; tables with their own paging (.no-clip, or a
 * "more" control beside them) and the route-check panel are left alone. */
export function clipLongTables(root = document.querySelector("main")) {
  if (!root) return;
  const clip = (t) => {
    if (t.dataset.clipped === "open" || t.classList.contains("no-clip") || t.closest(".verdict, .no-clip, .sql-out")) return;
    const n = t.tBodies[0]?.rows.length || 0;
    let b = t.nextElementSibling?.classList.contains("show-all") ? t.nextElementSibling : null;
    // re-filtered or re-sorted tables redraw their rows: keep the button's count honest
    if (n <= 14 || t.parentElement?.querySelector(".more-row, .ul-more")) { t.classList.remove("clip"); b?.remove(); return; }
    t.classList.add("clip");
    if (!b) {
      b = document.createElement("button");
      b.type = "button"; b.className = "show-all";
      b.addEventListener("click", () => { t.classList.remove("clip"); t.dataset.clipped = "open"; b.remove(); });
      t.after(b);
    }
    const label = `Show all ${n} rows`;
    if (b.textContent !== label) b.textContent = label;
  };
  const scan = () => root.querySelectorAll("table").forEach(clip);
  scan();
  let queued = false;
  new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; scan(); }); } })
    .observe(root, { childList: true, subtree: true });
}
