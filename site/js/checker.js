// Route Checker: pick two airports, get a verdict with reasons.
import {
  esc, fmtInt, fmtMi, fmtMoney, fmtPct, haversine, hideTip, LAUNCH_PHRASES, launchFeatures, pairKey,
  pairSeason, scoreLaunch, showTip, sizeRoute, topReasons, MONTHS,
} from "./util.js";

const US_CODES = new Set(["US", "PR", "VI", "GU", "AS", "MP"]);
const ICON = {
  good: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".15"/><path d="M5.5 10.5l3 3 6-7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  warn: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2l8.5 15h-17z" fill="currentColor" opacity=".15"/><path d="M10 7.5v4.5M10 14.6v.2" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
  bad: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".15"/><path d="M6.5 6.5l7 7M13.5 6.5l-7 7" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
  info: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".15"/><path d="M10 9v5M10 6v.2" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
};
const badge = (kind, text) => `<span class="badge ${kind}">${ICON[kind]}${esc(text)}</span>`;

export function resolveAirport(D, raw) {
  const v = (raw || "").trim();
  if (!v) return null;
  const code = v.slice(0, 3).toUpperCase();
  if (/^[A-Za-z]{3}(\b|$|\s)/.test(v) && D.apt.has(code)) return D.apt.get(code);
  const q = v.toLowerCase();
  const score = (a) => (D.served.has(a.i) ? 0 : D.intlApts.has(a.i) ? 1 : a.x ? 3 : 2);
  const hits = D.airports.filter((a) =>
    (a.c || "").toLowerCase().includes(q) || (a.n || "").toLowerCase().includes(q) ||
    (D.countryName[a.co] || "").toLowerCase().includes(q));
  hits.sort((a, b) => score(a) - score(b));
  return hits[0] || null;
}

export function fillDatalist(D) {
  const dl = document.getElementById("airport-list");
  const rows = D.airports.filter((a) => !a.x).map((a) =>
    `<option value="${esc(a.i)} · ${esc(a.c || "")}${a.co && a.co !== "US" ? ", " + esc(D.countryName[a.co] || a.co) : ""}">`);
  dl.innerHTML = rows.join("");
}

/** Domestic verdict: the full model, run here in the browser. */
function checkDomestic(D, A, B, dist) {
  const key = pairKey(A.i, B.i);
  const p = D.pairIndex.get(key);
  const served = (D.pairs.served[key] || []).map(([brand, deps, pax, lf, mpct, season, fare, cps, gauge]) =>
    ({ brand, deps, pax, lf, mpct, season, fare, cps, gauge }));
  const servedSet = new Set(served.map((s) => s.brand));
  const T = D.meta.thresholds;
  const options = [];
  const outOfRange = [];
  for (const b of Object.keys(D.meta.brand_profile)) {
    if (servedSet.has(b)) continue;
    const prof = D.meta.brand_profile[b];
    if (dist > prof.max_dist * 1.05) { outOfRange.push(b); continue; }
    const f = launchFeatures(D, b, A.i, B.i, dist);
    const s = scoreLaunch(D, b, f);
    const size = sizeRoute(D, b, f, dist);
    options.push({ b, prof, f, ...s, ...size });
  }
  options.sort((x, y) => y.prob - x.prob);
  const best = options[0];
  const pct = best ? percentile(T.quantiles, best.prob) : 0;
  let kind = "bad", label = "Not viable";
  if (best && best.prob >= T.launch_p90 && best.margin > 0) { kind = "good"; label = "Viable"; }
  else if (best && (best.prob >= T.launch_p75 || (best.margin > 0 && best.prob >= T.launch_mean))) {
    kind = "warn"; label = "Marginal";
  }
  const season = pairSeason(A, B);
  const r = best ? topReasons(best.contrib, LAUNCH_PHRASES, 4) : { pros: [], cons: [] };
  if (best && best.margin < 0) r.cons.unshift(`estimated to lose ${fmtMoney(-best.margin)} a year at ${best.prof.name} cost levels`);
  if (best && best.margin > 0) r.pros.unshift(`estimated operating profit of ${fmtMoney(best.margin)} a year`);
  if (!p || !p.od) {
    r.pros = r.pros.filter((x) => x !== LAUNCH_PHRASES.nonstop_share[1]);
    r.cons.unshift("almost no one buys tickets between these airports today");
  }
  if (best && best.weekly <= D.meta.min_weekly_rt + 1e-9 && best.lf < 0.5) {
    const perFlight = best.pax / (2 * 52 * best.weekly);
    r.cons.unshift(`even ${D.meta.min_weekly_rt} round trips a week would carry about ${perFlightText(perFlight)} on a ${fmtInt(best.gauge)}-seat jet`);
  }

  let html = header(A, B, dist);
  if (served.length) {
    html += `${badge("info", `Already flown by ${served.map((s) => D.meta.brand_profile[s.brand]?.name || s.brand).join(", ")}`)}`;
    html += `<p class="confidence">Below: how the route does today, and whether one more airline should join.</p>`;
    html += `<h3>Flown today</h3><table class="carrier-table"><thead><tr><th>Airline</th><th class="n">Round trips / wk</th><th class="n">Seats filled</th><th class="n">Break-even</th><th class="n">Est. margin</th></tr></thead><tbody>`;
    for (const s of served) {
      const be = s.cps && s.fare ? s.cps / s.fare : null;
      html += `<tr><td>${esc(D.meta.brand_profile[s.brand]?.name || s.brand)}</td><td class="n">${(s.deps / 52).toFixed(1)}</td><td class="n">${fmtPct(s.lf)}</td><td class="n">${be == null ? "–" : fmtPct(be)}</td><td class="n ${s.mpct >= 0 ? "pos" : "negv"}">${fmtPct(s.mpct)}</td></tr>`;
    }
    html += `</tbody></table><p class="small">Break-even = share of seats that must sell at the airline's average fare on this route to cover its costs.</p>`;
    html += `<dl class="kv">` + served.filter((s) => s.fare && s.cps).map((s) =>
      `<dt>${esc(D.meta.brand_profile[s.brand]?.name || s.brand)}, per seat one way</dt><dd>fare ${fmtMoney(s.fare)} · cost ${fmtMoney(s.cps)} · ${fmtInt(s.gauge)}-seat average aircraft</dd>`).join("") + `</dl>`;
    for (const s of served) if (s.season) html += `<p class="small">Timing for ${esc(D.meta.brand_profile[s.brand]?.name || s.brand)}: ${esc(s.season)}.</p>`;
    html += `<h3>Should another airline join?</h3>`;
  }
  html += `<div>${badge(kind, label)}</div>`;
  if (best) {
    html += `<p class="confidence">Best fit: <b>${esc(best.prof.name)}</b>. This route scores higher than ${pct}% of the ${fmtInt(T.n_candidates)} routes US airlines could launch today. Confidence: high (full US ticket and cost data).</p>`;
    html += list("Why it could work", r.pros, "pros") + list("Why it might not", r.cons, "cons");
    html += economicsBlock(D, best, p);
  } else {
    html += `<p class="confidence">No US airline's current fleet flies this far within its network.</p>`;
  }
  if (season) {
    html += `<h3>When to fly</h3><p>${season.yearRound ? `Year-round. Demand peaks ${esc(season.peak)}.` : `Seasonal: strongest ${esc(season.strong)}.`}</p>${seasonBars(season.idx)}`;
  }
  html += `<h3>Market today</h3><dl class="kv">
    <dt>Travellers a day, both ways</dt><dd>${fmtInt((p?.od || 0) / 365)}</dd>
    <dt>Already fly nonstop</dt><dd>${fmtPct(p?.ns || 0)}</dd>
    <dt>Average one-way fare</dt><dd>${p?.fare ? fmtMoney(p.fare) : "–"}</dd>
    <dt>Airlines flying it nonstop</dt><dd>${fmtInt(p?.nb || 0)}</dd></dl>`;
  if (options.length > 1) {
    html += `<h3>Every airline, ranked</h3><table class="carrier-table"><thead><tr><th>Airline</th><th class="n">Fit</th><th class="n">Fare</th><th class="n">Must fill</th><th class="n">Est. margin</th></tr></thead><tbody>`;
    const maxp = options[0].prob;
    for (const o of options.slice(0, 8)) {
      html += `<tr><td>${esc(o.prof.name)}</td><td class="n" style="width:22%"><span class="bar-mini" style="width:${(100 * o.prob) / maxp}%"></span></td><td class="n">${fmtMoney(o.fare)}</td><td class="n">${o.beLf > 1 ? "&gt;100%" : fmtPct(o.beLf)}</td><td class="n ${o.margin >= 0 ? "pos" : "negv"}">${fmtMoney(o.margin)}</td></tr>`;
    }
    html += `</tbody></table><p class="small">Fit = how closely the airline's position matches routes airlines really launched. Fare = its estimated average one-way fare at this distance. Must fill = share of seats it must sell at that fare to cover costs. A better-margin airline can rank below the best fit: margin is one input, the launch record is another.</p>`;
  }
  if (outOfRange.length) html += `<p class="small">Out of range for ${outOfRange.map((b) => esc(D.meta.brand_profile[b].name)).join(", ")} on today's network.</p>`;
  html += aircraftBlock(D, dist);
  html += `<p class="small">Estimates from public BTS data (${esc(D.meta.windows.live)}). Revenue and costs are calibrated to each airline's reported domestic results. Not airline guidance.</p>`;
  return html;
}

/** International verdict: observed US-international traffic + range. */
function checkInternational(D, A, B, dist) {
  const us = US_CODES.has(A.co) ? A : B;
  const fx = us === A ? B : A;
  const rows = D.intl.filter((r) => r[2] === fx.co);
  const countryName = D.countryName[fx.co] || fx.co;
  const countryPax = rows.reduce((s, r) => s + r[4], 0);
  const exact = rows.filter((r) => r[0] === us.i && r[1] === fx.i);
  const fromUs = rows.filter((r) => r[0] === us.i);
  const planes = D.meta.aircraft.filter((a) => a.range * 0.9 >= dist);
  // size the need on the smallest-range airliner that can fly it (its typical seat count)
  const narrow = (p) => p.kind === "narrowbody" || p.kind === "regional";
  const wide = planes.length > 0 && !planes.some(narrow);
  const sized = [...planes].sort((x, y) => x.range - y.range)[0];
  const seats = sized ? sized.seats : 290;
  const needDaily = 2 * seats * 0.8 * 365;
  const need3x = needDaily * 3 / 7;
  let kind, label;
  const pros = [], cons = [];
  if (!planes.length) {
    kind = "bad"; label = "Not viable";
    cons.push(`${fmtMi(dist)} is beyond the range of every airliner in service`);
  } else if (exact.length) {
    kind = "info"; label = "Already flown";
  } else if (countryPax === 0) {
    kind = "bad"; label = "Not viable";
    cons.push(`no nonstop flights connect the US and ${countryName} today, so there is no proven demand to build on`);
    cons.push(`a flight 3 times a week needs about ${fmtInt(need3x)} passengers a year`);
  } else if (countryPax >= 4 * needDaily && fromUs.length) {
    kind = "good"; label = "Worth a closer look";
    pros.push(`${fmtInt(countryPax)} passengers a year already fly nonstop between the US and ${countryName}`);
    pros.push(`${us.i} already has nonstop flights to ${countryName}`);
  } else if (countryPax >= need3x) {
    kind = "warn"; label = "Marginal";
    pros.push(`${fmtInt(countryPax)} passengers a year fly nonstop between the US and ${countryName}`);
    cons.push(`a new route would split that traffic with existing flights`);
  } else {
    kind = "bad"; label = "Not viable";
    cons.push(`only ${fmtInt(countryPax)} passengers a year fly nonstop between the US and ${countryName}, short of the ~${fmtInt(need3x)} a 3-times-weekly flight needs`);
  }
  if (planes.length && wide) cons.push(`needs a long-haul widebody (${planes.filter((p) => !narrow(p)).slice(0, 3).map((p) => p.type).join(", ")}): costly to fill`);
  if (planes.length && !wide) pros.push(`short enough for a single-aisle jet such as the ${(planes.find((p) => p.kind === "narrowbody") || planes.find(narrow))?.type || planes[0].type}`);

  let html = header(A, B, dist) + `<div>${badge(kind, label)}</div>`;
  html += `<p class="confidence">Confidence: lower. Public data covers flights to and from the US but not international ticket sales or fares, so costs below are a rough guide and there is no revenue or margin estimate.</p>`;
  html += list("Why it could work", pros, "pros") + list("Why it might not", cons, "cons");
  if (planes.length && !exact.length) html += intlSeatBlock(D, dist, sized, seats, need3x);
  if (exact.length) {
    const e = exact[0];
    html += `<h3>Flown today</h3><dl class="kv"><dt>Airlines</dt><dd>${esc(e[8])}</dd><dt>Passengers a year</dt><dd>${fmtInt(e[4])}</dd><dt>Seats filled</dt><dd>${fmtPct(e[4] / e[5])}</dd><dt>Round trips a year</dt><dd>${fmtInt(e[6])}</dd></dl>`;
  }
  const gateways = d3.rollups(rows, (v) => d3.sum(v, (r) => r[4]), (r) => r[0]).sort((a, b) => b[1] - a[1]).slice(0, 5);
  if (gateways.length) {
    html += `<h3>US airports with nonstops to ${esc(countryName)}</h3><table class="carrier-table"><tbody>${gateways.map(([g, pax]) => `<tr><td>${esc(g)} · ${esc(D.apt.get(g)?.c || "")}</td><td class="n">${fmtInt(pax)} passengers</td></tr>`).join("")}</tbody></table>`;
  }
  html += aircraftBlock(D, dist);
  html += `<p class="small">Source: BTS T-100 International Segment, all airlines, ${esc(D.meta.windows.live)}. Seat needs assume 80% of seats filled on ${sized ? `the shortest-range airliner that can fly it (${esc(sized.type)}, ${seats} seats)` : `a ${seats}-seat aircraft`}.</p>`;
  return html;
}

function checkOutside(D, A, B, dist) {
  const planes = D.meta.aircraft.filter((a) => a.range * 0.9 >= dist);
  let html = header(A, B, dist) + `<div>${badge("info", "Outside Route Radar's coverage")}</div>`;
  html += `<p class="confidence">Route Radar uses US government flight data, which only covers flights that start or end in the US. Here is the range check only.</p>`;
  html += aircraftBlock(D, dist);
  if (!planes.length) html += `<p>${fmtMi(dist)} is beyond the range of every airliner in service.</p>`;
  return html;
}

let countryOf = (a) => a.co;
function place(a) {
  const city = a.c || a.n;
  if (a.co === "US") return a.r && a.r.startsWith("US-") ? `${city}, ${a.r.slice(3)}` : city;
  return US_CODES.has(a.co) ? city : `${city}, ${countryOf(a)}`;
}
function header(A, B, dist) {
  return `<div class="route-name">${esc(A.i)} – ${esc(B.i)}</div>
    <div class="route-sub">${esc(place(A))} to ${esc(place(B))} · ${fmtMi(dist)} great-circle</div>`;
}
function list(title, items, cls) {
  if (!items.length) return "";
  return `<h3>${esc(title)}</h3><ul class="${cls}">${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
}

/** Schedule, per-seat economics and pricing for one airline flying a new route. */
function perFlightText(n) {
  if (n < 0.95) return `1 passenger every ${Math.round(1 / n)} flights`;
  const k = Math.round(n);
  return `${fmtInt(k)} passenger${k === 1 ? "" : "s"} a flight`;
}
function economicsBlock(D, o, p) {
  const name = esc(o.prof.name);
  const minWk = D.meta.min_weekly_rt;
  const floor = o.weekly <= minWk + 1e-9;
  const sched = o.weekly >= 7 ? `${(o.weekly / 7).toFixed(1)} round trips a day` : `${o.weekly.toFixed(1)} round trips a week`;
  const needFare = o.cost / Math.max(o.pax, 1);           // fare that covers costs with expected demand
  const cover = o.pax / o.bePax;
  const usual = o.prof.med_lf;
  let h = `<h3>If ${name} flew it</h3><dl class="kv">
    <dt>Schedule</dt><dd>${sched}${floor ? ` (the minimum Route Radar costs; demand is about ${perFlightText(o.pax / (2 * 52 * o.weekly))})` : ""}</dd>
    <dt>Aircraft</dt><dd>${fmtInt(o.gauge)} seats (average for ${name})</dd>
    <dt>Seats a year</dt><dd>${fmtInt(o.seats)}</dd>
    <dt>Passengers a year</dt><dd>${fmtInt(o.pax)}</dd>
    <dt>Seats filled</dt><dd>${fmtPct(o.lf)} <span class="small">(${name} usually fills ${fmtPct(usual)})</span></dd>
    <dt>Revenue a year</dt><dd>${fmtMoney(o.rev)}</dd>
    <dt>Operating cost a year</dt><dd>${fmtMoney(o.cost)}</dd>
    <dt>Operating margin</dt><dd class="${o.margin >= 0 ? "pos" : "negv"}">${fmtMoney(o.margin)} (${o.mpct < -1 ? `costs are ${fmtInt(o.cost / o.rev)}× revenue` : fmtPct(o.mpct)})</dd></dl>`;
  h += `<h3>Per seat, one way</h3><dl class="kv">
    <dt>Cost to fly one seat</dt><dd>${fmtMoney(o.cps)}</dd>
    <dt>Expected average fare</dt><dd>${fmtMoney(o.fare)}${p?.fare ? ` <span class="small">(travellers pay ${fmtMoney(p.fare)} on average today; ${fmtPct(p.ns || 0)} fly nonstop)</span>` : ""}</dd>
    <dt>Break-even seats sold at that fare</dt><dd>${o.beLf > 1 ? "more than every seat" : fmtPct(o.beLf)}</dd>
    <dt>Break-even fare at ${fmtPct(usual)} full</dt><dd>${fmtMoney(o.beFare)}</dd>
    <dt>Fare that covers costs with expected demand</dt><dd>${fmtMoney(needFare)}</dd>
    <dt>Passengers needed a year on this schedule</dt><dd>${fmtInt(o.bePax)} <span class="small">(demand covers ${cover >= 10 ? "over 1,000%" : fmtPct(cover)})</span></dd></dl>`;
  let verdict;
  if (o.margin > 0) verdict = `Works on paper: at ${fmtMoney(o.fare)} a seat, ${name} needs ${fmtPct(o.beLf)} of seats sold and should fill about ${fmtPct(o.lf)}.`;
  else if (o.beFare <= o.fare * 1.15 && cover >= 0.8) verdict = `Close: a fare about ${fmtMoney(needFare - o.fare)} higher, or ${fmtInt(Math.max(o.bePax - o.pax, 0))} more passengers a year, would cover costs.`;
  else if (cover < 0.25) verdict = `Pricing cannot fix this: expected demand covers ${fmtPct(cover)} of the passengers needed, so the average fare would have to be ${fmtMoney(needFare)} instead of ${fmtMoney(o.fare)}.`;
  else verdict = `Needs a fare of about ${fmtMoney(needFare)} (vs ${fmtMoney(o.fare)} expected) or ${fmtInt(o.bePax - o.pax)} more passengers a year to break even.`;
  return h + `<p class="callout">${verdict}</p><p class="small">Cost per seat = the cost per seat-mile ${name} reported, scaled for flight length (short flights cost more per mile). Fares = the average fare ${name} charges at this distance, from the ticket sample.</p>`;
}

/** Rough per-seat cost of an international route: the big three US network airlines'
 * calibrated cost per seat-mile, scaled for distance. Their reported costs are domestic,
 * so this is a guide to the order of magnitude, not a quote. */
function intlSeatBlock(D, dist, sized, seats, need3x) {
  const big = ["AA", "DL", "UA"].map((b) => D.meta.brand_profile[b]).filter(Boolean);
  if (!big.length) return "";
  const k = d3.mean(big, (p) => p.k_cost), stage = d3.mean(big, (p) => p.stage);
  const cps = dist * k * Math.pow(dist / stage, D.meta.stage_elasticity);
  const lf = 0.8, weekly = 3;
  const seatsYr = weekly * 52 * 2 * seats;
  return `<h3>Per seat, one way (rough guide)</h3><dl class="kv">
    <dt>Cost to fly one seat</dt><dd>${fmtMoney(cps)}</dd>
    <dt>Break-even fare at ${fmtPct(lf)} full</dt><dd>${fmtMoney(cps / lf)} one way, about ${fmtMoney((2 * cps) / lf)} return</dd>
    <dt>Cost of ${weekly} round trips a week</dt><dd>${fmtMoney(seatsYr * cps)} a year (${fmtInt(seatsYr)} seats${sized ? ` on the ${esc(sized.type)}` : ""})</dd>
    <dt>Passengers needed a year</dt><dd>${fmtInt(need3x)} at that fare</dd></dl>
    <p class="small">Cost per seat = the average cost per seat-mile American, Delta and United reported for their domestic flying, scaled for distance (longer flights cost less per mile). Long-haul widebody costs differ, so read this as an order of magnitude.</p>`;
}
function aircraftBlock(D, dist) {
  const planes = D.meta.aircraft.filter((a) => a.range * 0.9 >= dist);
  if (!planes.length) return "";
  const nb = planes.filter((p) => p.kind === "narrowbody" || p.kind === "regional");
  const list = (ps) => ps.map((p) => `${esc(p.type)} (${fmtInt(p.seats)} seats)`).join(", ");
  if (nb.length) return `<p class="small">Single-aisle jets that can fly ${fmtMi(dist)} with a 10% fuel reserve: ${list(nb)}. A widebody would only make sense on a very large market.</p>`;
  return `<p class="small">No single-aisle jet can fly ${fmtMi(dist)} with a 10% fuel reserve. Widebodies that can: ${list(planes)}.</p>`;
}
function percentile(q, p) {
  let i = 0;
  while (i < q.length && q[i] < p) i++;
  return Math.max(0, Math.min(99, i - 1));
}
function seasonBars(idx) {
  const w = 360, h = 70, bw = w / 12;
  const max = Math.max(...idx, 1.3);
  const y = (v) => h - 16 - (v / max) * (h - 22);
  let s = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Demand index by month" style="width:100%;height:auto">`;
  s += `<line x1="0" x2="${w}" y1="${y(1)}" y2="${y(1)}" stroke="#c2c2c2" stroke-dasharray="3 3"/>`;
  idx.forEach((v, i) => {
    s += `<rect x="${i * bw + 3}" y="${y(v)}" width="${bw - 6}" height="${h - 16 - y(v)}" rx="2" fill="${v >= 1 ? "#257de0" : "#9dc8f7"}"><title>${MONTHS[i]}: ${(v * 100).toFixed(0)}% of an average month</title></rect>`;
    s += `<text x="${i * bw + bw / 2}" y="${h - 3}" text-anchor="middle" font-size="11" fill="#4d5f78">${MONTHS[i][0]}</text>`;
  });
  return s + `</svg><p class="small">Bars: demand at both ends by month (dashed line = average month).</p>`;
}

export function checkRoute(D, A, B) {
  countryOf = (a) => D.countryName[a.co] || a.co;
  const dist = haversine(A, B);
  const domestic = D.served.has(A.i) && D.served.has(B.i);
  if (domestic) return checkDomestic(D, A, B, dist);
  if (US_CODES.has(A.co) !== US_CODES.has(B.co)) return checkInternational(D, A, B, dist);
  if (US_CODES.has(A.co) && US_CODES.has(B.co)) return checkDomestic(D, A, B, dist);
  return checkOutside(D, A, B, dist);
}

/** Best new routes from one airport: the model run live for every destination with
 * ticket demand, every airline that does not fly it yet. Keeps routes estimated to
 * make money, best airline per destination, ranked by launch likelihood. */
export async function exploreFrom(D, apt) {
  const out = [];
  for (const [key, p] of D.pairIndex) {
    const [a, b] = key.split("-");
    if (a !== apt.i && b !== apt.i) continue;
    const other = D.apt.get(a === apt.i ? b : a);
    if (!other || !p.od) continue;
    const dist = haversine(apt, other);
    if (dist < 150) continue;
    const served = new Set((D.pairs.served[key] || []).map((x) => x[0]));
    let best = null;
    for (const brand of Object.keys(D.meta.brand_profile)) {
      if (served.has(brand)) continue;
      const prof = D.meta.brand_profile[brand];
      if (dist > prof.max_dist * 1.05) continue;
      const f = launchFeatures(D, brand, apt.i, other.i, dist);
      const s = scoreLaunch(D, brand, f);
      const z = sizeRoute(D, brand, f, dist);
      if (z.margin <= 0) continue;
      if (!best || s.prob > best.prob) best = { brand, prob: s.prob, ...z };
    }
    if (best) {
      const season = pairSeason(apt, other);
      out.push({ ...best, other: other.i, apt: other,
        season: season ? (season.yearRound ? "year-round" : `seasonal: ${season.strong}`) : "" });
    }
  }
  out.sort((x, y) => y.prob - x.prob);
  return out.slice(0, 10);
}

export function exploreHtml(D, apt, recs) {
  if (!recs.length) {
    return `<div class="route-name">${esc(apt.i)}</div><p>No new route from ${esc(apt.i)} is estimated to make money for any US airline today. Check a specific pair to see why.</p>`;
  }
  return `<div class="route-name">Best new routes from ${esc(apt.i)}</div>
    <div class="route-sub">${esc(apt.c || apt.n)} · every destination with ticket demand, scored for every airline that doesn't fly it yet</div>
    <table class="carrier-table"><thead><tr><th>Route</th><th>Airline</th><th class="n">Est. margin</th></tr></thead><tbody>
    ${recs.map((r) => `<tr><td><b>${esc(apt.i)}–${esc(r.other)}</b><br><span class="small">${esc(r.apt.c || "")} · ${esc(r.season || "")}</span></td><td>${esc(D.meta.brand_profile[r.brand].name)}</td><td class="n ${r.margin >= 0 ? "pos" : "negv"}">${fmtMoney(r.margin)}</td></tr>`).join("")}
    </tbody></table><p class="small">Ranked by how likely an airline in that position is to launch it; only routes estimated to make money. Hover a line for details, or check any pair with the form for the full verdict.</p>`;
}

export function exploreTip(D, apt) {
  return (e, r) => {
    if (!e) return hideTip();
    showTip(e, `<b>${esc(apt.i)}–${esc(r.other)}</b><br>${esc(D.meta.brand_profile[r.brand].name)}<br>${fmtInt(r.pax)} passengers/yr est. · ${fmtMoney(r.margin)} margin<br>${esc(r.season || "")}`);
  };
}
