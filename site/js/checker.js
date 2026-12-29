// Route Checker: pick two airports, get a verdict with reasons.
import {
  cityName, esc, poss, fmtInt, fmtMi, fmtMoney, fmtPct, haversine, hideTip, LAUNCH_PHRASES, launchFeatures, pairKey,
  pairSeason, scoreLaunch, showTip, sizeRoute, topReasons, MONTHS, routeCost, breakEvenLf, brandOdRev, perimeterBreak, usable,
} from "./util.js";
import { downloadWorkbook, newBase } from "./workbook.js";
import { distMi, estimate, loadGlobal, nearActive, oneStop, servedNearby, travelToday } from "./global.js";
import { resolve } from "./search.js";
import { bestPlan, bestSchedule, bindEcon, compute, econPanel, fareEstimate, headlinePL } from "./econ.js";
import { levelFactors } from "./market.js";
import { homeSides, legalPath, loadAirspace, ruleById } from "./airspace.js";

export const US_CODES = new Set(["US", "PR", "VI", "GU", "AS", "MP"]);
const ICON = {
  good: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".15"/><path d="M5.5 10.5l3 3 6-7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  warn: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2l8.5 15h-17z" fill="currentColor" opacity=".15"/><path d="M10 7.5v4.5M10 14.6v.2" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
  bad: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".15"/><path d="M6.5 6.5l7 7M13.5 6.5l-7 7" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
  info: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".15"/><path d="M10 9v5M10 6v.2" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
};
const badge = (kind, text) => `<span class="badge ${kind}">${ICON[kind]}${esc(text)}</span>`;

export function resolveAirport(D, raw) {
  return D.searchIndex ? resolve(D.searchIndex, raw) : null;
}

/** Domestic verdict: the full model, run here in the browser. */
function checkDomestic(D, A, B, dist) {
  const key = pairKey(A.i, B.i);
  const p = D.pairIndex.get(key);
  const served = (D.pairs.served[key] || []).map(([brand, deps, pax, lf, mpct, season, fare, cps, gauge]) =>
    ({ brand, deps, pax, lf, mpct, season, fare, cps, gauge }))
    .filter((s) => !(s.brand in (D.meta.ended_brands || {})));  // Spirit stopped flying in May 2026: not "flown today"
  const servedSet = new Set(served.map((s) => s.brand));
  const T = D.meta.thresholds;
  const options = [];
  const outOfRange = [];
  const banned = perimeterBreak(D, A.i, B.i, dist);
  for (const b of banned ? [] : Object.keys(D.meta.brand_profile)) {
    if (servedSet.has(b)) continue;
    const prof = D.meta.brand_profile[b];
    if (dist > prof.max_dist * 1.05) { outOfRange.push(b); continue; }
    const f = launchFeatures(D, b, A.i, B.i, dist);
    const s = scoreLaunch(D, b, f);
    const size = sizeRoute(D, b, f, dist, { brandOdRev: brandOdRev(D, b, A.i, B.i) });
    options.push({ b, prof, f, dist, ...s, ...size, cannRaw: brandOdRev(D, b, A.i, B.i) });
  }
  options.sort((x, y) => y.prob - x.prob);
  const best = options[0];
  const pct = best ? percentile(T.quantiles, best.prob) : 0;
  let kind = "bad", label = banned ? "Not allowed" : "Not viable";
  if (best && best.prob >= T.launch_p90 && best.margin > 0) { kind = "good"; label = "Viable"; }
  else if (best && (best.prob >= T.launch_p75 || (best.margin > 0 && best.prob >= T.launch_mean))) {
    kind = "warn"; label = "Marginal";
  }
  const season = pairSeason(A, B);
  const r = best ? topReasons(best.contrib, LAUNCH_PHRASES, 4) : { pros: [], cons: [] };
  if (best && best.margin < 0) r.cons.unshift(`estimated to lose ${fmtMoney(-best.margin)} a year at ${best.prof.name} cost levels`);
  if (best && best.margin > 0) r.pros.unshift(`estimated operating profit of ${fmtMoney(best.margin)} a year`);
  if (best && best.cann > 0 && best.netMargin < best.margin * 0.9)
    r.cons.unshift(`${best.prof.name} already earns ${fmtMoney(best.cann)} a year flying these travellers on connecting flights. About half of them would switch to the nonstop, so that money stops paying for those connecting flights: profit after this is ${fmtMoney(best.netMargin)} a year, not ${fmtMoney(best.margin)}`);
  if (!p || !p.od) {
    r.pros = r.pros.filter((x) => x !== LAUNCH_PHRASES.nonstop_share[1]);
    r.cons.unshift("almost no one buys tickets between these airports today");
  }
  if (best && best.weekly <= D.meta.min_weekly_rt + 1e-9 && best.lf < 0.5) {
    const perFlight = best.pax / (2 * 52 * best.weekly);
    r.cons.unshift(`even ${D.meta.min_weekly_rt} round trips a week would carry about ${perFlightText(perFlight)} on a ${fmtInt(best.gauge)}-seat jet`);
  }

  let html = header(A, B, dist, served.length ? "" : badge(kind, label));
  if (!served.length && best) {
    html += figures([
      [fmtMoney(best.margin), `a year for ${best.prof.name}`],
      [best.beLf > 1 ? "&gt;100%" : fmtPct(best.beLf), "of seats must sell"],
      [best.pProfit == null ? fmtMoney(best.beFare) : fmtPct(best.pProfit), best.pProfit == null ? "break-even fare, one way" : "chance it makes money"],
    ]);
  }
  if (served.length) {
    html += `${badge("info", `Already flown by ${served.map((s) => D.meta.brand_profile[s.brand]?.name || s.brand).join(", ")}`)}`;
    html += `<p class="confidence">Below: how the route does today, and whether one more airline should join.</p>`;
    html += `<h3>Flown today</h3><table class="carrier-table"><thead><tr><th>Airline</th><th class="n">Round trips / wk</th><th class="n">Seats filled</th><th class="n">Break-even</th><th class="n">Est. margin</th></tr></thead><tbody>`;
    for (const s of served) {
      const be = s.cps && s.fare ? breakEvenLf(s.cps, s.fare, s.lf, D.meta.brand_profile[s.brand]?.ind_pax || 0) : null;
      html += `<tr><td>${esc(D.meta.brand_profile[s.brand]?.name || s.brand)}</td><td class="n">${(s.deps / 52).toFixed(1)}</td><td class="n">${fmtPct(s.lf)}</td><td class="n">${be == null ? "–" : fmtPct(be)}</td><td class="n ${s.mpct >= 0 ? "pos" : "negv"}">${fmtPct(s.mpct)}</td></tr>`;
    }
    html += `</tbody></table><p class="small">Break-even = share of seats that must sell at the airline's average fare on this route to cover its costs.</p>`;
    html += `<dl class="kv">` + served.filter((s) => s.fare && s.cps).map((s) =>
      `<dt>${esc(D.meta.brand_profile[s.brand]?.name || s.brand)}, per seat one way</dt><dd>fare ${fmtMoney(s.fare)} · cost ${fmtMoney(s.cps)} · ${fmtInt(s.gauge)}-seat average aircraft</dd>`).join("") + `</dl>`;
    for (const s of served) if (s.season) html += `<p class="small">Timing for ${esc(D.meta.brand_profile[s.brand]?.name || s.brand)}: ${esc(s.season)}.</p>`;
    html += `<h3>Should another airline join?</h3><div>${badge(kind, label)}</div>`;
  }
  if (best) {
    html += `<p class="confidence">Best fit: <b>${esc(best.prof.name)}</b>. This route scores higher than ${pct}% of the ${fmtInt(T.n_candidates)} routes US airlines could launch today. Confidence: high (full US ticket and cost data).</p>`;
    html += list("Why it could work", r.pros, "pros") + list("Why it might not", r.cons, "cons");
    html += economicsBlock(D, best, p, { a: A.i, bb: B.i, from: place(A), to: place(B), pct });
    html += domesticPathsBlock(best, options);
  } else if (banned) {
    html += `<p class="confidence">${esc(banned)}: longer nonstops are not allowed from it${served.length ? ", except under a small number of exemptions Congress grants route by route, which is how this route is flown today" : ""}. No airline can simply launch it, so it is not scored.</p>`;
  } else {
    html += `<p class="confidence">No US airline's current fleet flies this far within its network.</p>`;
  }
  const slots = [A.i, B.i].filter((x) => (D.meta.slot_airports || []).includes(x));
  if (slots.length) html += `<p class="small">${slots.join(" and ")} ${slots.length > 1 ? "are" : "is"} slot-controlled: a new route needs takeoff and landing slots, which an airline usually moves from another route. The estimate does not price that.</p>`;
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
  html += `<details class="workings"><summary>Aircraft and sources</summary>${aircraftBlock(D, dist, A, B)}
    <p class="small">Estimates from public BTS data (${esc(D.meta.windows.live)}). Revenue and costs are calibrated to each airline's reported domestic results. Not airline guidance.</p></details>`;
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
  // Toronto City allows turboprops only: every plane named or sized here comes from that list
  const jetFree = [A, B].some((x) => RULES[x.i]?.turboprop_only);
  const planes = (jetFree ? TURBOPROPS : D.meta.aircraft).filter((a) => usable(a) >= dist);
  // size the need on the smallest-range airliner that can fly it (its typical seat count)
  const narrow = (p) => p.kind === "narrowbody" || p.kind === "regional" || p.kind === "turboprop";
  const wide = planes.length > 0 && !planes.some(narrow);
  const sized = [...planes].sort((x, y) => x.range - y.range)[0];
  const seats = sized ? sized.seats : 290;
  const needDaily = 2 * seats * 0.8 * 365;
  const aptPax = rows.filter((r) => r[1] === fx.i).reduce((s, r) => s + r[4], 0);
  const topFx = d3.rollups(rows, (v) => d3.sum(v, (r) => r[4]), (r) => r[1]).sort((x, y) => y[1] - x[1]);
  const need3x = needDaily * 3 / 7;
  // another airport in the US city already flies to this one (New York–Cape Town via Newark): not a new route
  const cityOf = (c) => Object.entries(D.meta.metro || {}).find(([, v]) => v.split(" ").includes(c))?.[0] || c;
  const sibling = exact.length ? null : rows.filter((r) => r[0] !== us.i && cityOf(r[0]) === cityOf(us.i) && cityOf(r[1]) === cityOf(fx.i))
    .sort((x, y) => y[4] - x[4])[0];
  // other US airports beyond the city but within 400 km that fly to this foreign city (Providence-London: Boston flies it)
  const KM = 1.609344, fxCity = (c) => { const X = D.apt.get(c); return X && haversine(X, fx) <= 80 / KM; };
  // one row per nearby US airport (its busiest route into the city: Boston-Heathrow, not Boston-Gatwick), nearest first
  const hubRows = exact.length || sibling ? [] : [...d3.group(rows.filter((r) => {
    const H = D.apt.get(r[0]);
    return r[0] !== us.i && H && fxCity(r[1]) && haversine(H, us) * KM <= 400;
  }), (r) => r[0]).values()].map((g) => g.sort((x, y) => y[4] - x[4])[0])
    .sort((x, y) => haversine(D.apt.get(x[0]), us) - haversine(D.apt.get(y[0]), us));
  let kind, label;
  const pros = [], cons = [];
  if (!planes.length) {
    kind = "bad"; label = "Not viable";
    cons.push(`${fmtMi(dist)} is beyond the range of every airliner in service`);
  } else if (exact.length) {
    kind = "info"; label = "Already flown";
  } else if (sibling) {
    kind = "info"; label = `Cities already linked via ${sibling[0]}–${sibling[1]}`;
    cons.push(`no ${us.i}–${fx.i} nonstop, but ${sibling[0]}–${sibling[1]} flies: ${fmtInt(sibling[4])} passengers a year; a nonstop from ${us.i} would mostly split those travellers, so it is not a new route between the two cities`);
  } else if (countryPax > 0 && aptPax === 0) {
    // country demand is real, but none of it lands at this airport today
    kind = "bad"; label = "Not viable as a nonstop";
    cons.push(`no scheduled flight connects ${fx.i} with any US airport today; the ${fmtInt(countryPax)} US–${countryName} passengers a year fly to ${topFx.slice(0, 3).map(([i]) => i).join(", ")} instead`);
    cons.push(`a flight 3 times a week needs about ${fmtInt(need3x)} passengers a year, all of them new to ${fx.i}`);
    if (topFx.length) pros.push(`${fmtInt(countryPax)} passengers a year already fly between the US and ${countryName}`);
  } else if (countryPax > 0 && aptPax < need3x) {
    kind = "bad"; label = "Not viable";
    cons.push(`${fx.i} sees ${fmtInt(aptPax)} US passengers a year across every route, short of the ~${fmtInt(need3x)} a 3-times-weekly flight from ${us.i} alone would need`);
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
    // the passengers are real but already flown: say who carries them and what share a new flight must win
    const routesNow = d3.rollups(rows, (v) => d3.sum(v, (r) => r[4]), (r) => `${r[0]}–${r[1]}`).sort((x, y) => y[1] - x[1]);
    const share = need3x / countryPax;
    cons.push(`those passengers already have ${fmtInt(routesNow.length)} nonstop route${routesNow.length === 1 ? "" : "s"} to choose from (busiest: ${routesNow[0][0]}, ${fmtInt(routesNow[0][1])} a year)`);
    cons.push(share >= 0.15
      ? `just to fill 3 round trips a week, ${us.i}–${fx.i} would have to win ${fmtPct(share)} of all US–${countryName} travellers, most of them from flights they use today; the airlines on those routes can cut fares to keep them`
      : `3 round trips a week need ${fmtInt(need3x)} passengers a year, ${fmtPct(share)} of all US–${countryName} travellers, but they would all have to start their trip near ${us.i}; public data doesn't show how many do, and today they fly from other airports`);
  } else {
    kind = "bad"; label = "Not viable";
    cons.push(`only ${fmtInt(countryPax)} passengers a year fly nonstop between the US and ${countryName}, short of the ~${fmtInt(need3x)} a 3-times-weekly flight needs`);
  }
  if (hubRows.length && planes.length) {
    const h = hubRows[0], H = D.apt.get(h[0]);
    if (kind === "good" || kind === "warn") { kind = "warn"; label = "Nearby airports already fly it"; }
    cons.unshift(`${h[0]}–${h[1]} already flies, ${fmtInt(Math.round(haversine(H, us) * KM / 10) * 10)} km from ${us.i}: ${fmtInt(h[4])} passengers a year${hubRows.length > 1 ? ` (and ${hubRows.slice(1, 3).map((r) => `${r[0]}–${r[1]}`).join(", ")})` : ""}. Many travellers near ${us.i} already drive there or connect there, and its flights also fill with people changing planes; a ${us.i}–${fx.i} nonstop would mostly pull travellers away from it`);
  }
  // Canada–US: the transborder launch model and Statistics Canada trips replace the generic test
  const tbKey = `${us.i}-${fx.i}`, tbScore = fx.co === "CA" ? D.tb?.scores[tbKey] : null, tbRoute = fx.co === "CA" ? D.tbRoutes?.get(tbKey) : null;
  if (tbScore && planes.length && !exact.length) {
    const [p, why, hist, sc] = tbScore, rank = D.tbRank.get(tbKey), n = D.tbRank.size;
    kind = rank <= 25 ? "good" : p >= 0.15 ? "warn" : "bad";
    label = rank <= 25 ? "Likely next route" : p >= 0.15 ? "Possible" : "Unlikely soon";
    pros.length = 0; cons.length = 0;
    pros.push(`ranks #${fmtInt(rank)} of ${fmtInt(n)} Canada–US airport pairs with no regular flight today`);
    // the two history signals get their own line with the number, below
    for (const f of why) if (!(f === "log_hist" && hist > 0) && !(f === "log_statcan" && sc > 0)) pros.push(D.tb.feature_text[f][0]);
    if (hist > 0) pros.push(`carried ${fmtInt(hist)} passengers a year when last flown regularly`);
    if (sc > 0) pros.push(`${fmtInt(sc)} trips a year between the two cities in 2018 (Statistics Canada)`);
    else cons.push("too few trips between the two cities for Statistics Canada to list them (under 4,000 a year in 2018)");
    if (!hist) cons.push("no airline has flown it regularly in the last three years");
    if (fx.i === "YTZ") cons.push("Toronto City Airport (YTZ) allows only turboprops, which limits range and size");
  }
  if (planes.length && wide) cons.push(`needs a long-haul widebody (${planes.filter((p) => !narrow(p)).slice(0, 3).map((p) => p.type).join(", ")}): costly to fill`);
  if (planes.length && !wide && jetFree) pros.push(`short enough for a turboprop such as the ${(TURBOPROPS.find((t) => usable(t) >= dist) || TURBOPROPS[0])?.type || "De Havilland Dash 8-400"}`);
  else if (planes.length && !wide) pros.push(`short enough for a single-aisle jet such as the ${(planes.find((p) => p.kind === "narrowbody") || planes.find(narrow))?.type || planes[0].type}`);

  let html = header(A, B, dist, badge(kind, label));
  if (tbScore && planes.length && !exact.length) {
    html += figures([
      [`#${fmtInt(D.tbRank.get(tbKey))}`, `of ${fmtInt(D.tbRank.size)} unflown Canada–US pairs`],
      [tbScore[2] ? fmtInt(tbScore[2]) : "–", "passengers a year when last flown"],
      [tbScore[3] ? fmtInt(tbScore[3]) : "–", "trips between the cities in 2018 (Statistics Canada)"],
    ]);
  } else if (planes.length && !exact.length) {
    const big = ["AA", "DL", "UA"].map((b2) => D.meta.brand_profile[b2]).filter(Boolean);
    const avg = {};
    for (const k of ["brand_factor", "ind_seat", "ind_pax", "ind_asm"]) avg[k] = d3.mean(big, (q) => q[k]);
    const sy = 3 * 52 * 2 * seats, c = routeCost(D, avg, dist, seats, sy, sy * 0.8);
    html += figures([
      [fmtInt(aptPax), `US passengers a year at ${fx.i}`],
      [fmtInt(need3x), "needed for 3 round trips a week"],
      [fmtMoney(c.cost / sy / 0.8), "break-even fare, one way"],
    ]);
  }
  html += fx.co === "CA"
    ? `<p class="confidence">Canada–US: traffic from the flights every airline, Canadian ones included, reports to the US DOT, plus Statistics Canada city-pair trips (2018, the last year published). There is no margin: Canadian airlines publish no route costs and US ticket data covers US airlines only.${tbScore && !exact.length ? ` The launch score ranks pairs; in the latest backtest its top 20 picks launched ${fmtPct(D.tb.folds.at(-1).p_at_20_model)} of the time, against ${fmtPct(D.tb.folds.at(-1).p_at_20_baseline)} for the rule of thumb.` : ""}</p>`
    : `<p class="confidence">Confidence: lower. Public data covers flights to and from the US but not international ticket sales or fares, so costs below are a rough guide and there is no revenue or margin estimate.</p>`;
  html += list("Why it could work", pros, "pros") + list("Why it might not", cons, "cons");
  if (planes.length && !exact.length) html += intlSeatBlock(D, dist, sized, seats, need3x);
  if (tbRoute) {
    const [, , pax, , lf, months, before, , car] = tbRoute;
    html += `<h3>Flown today</h3><table class="carrier-table"><thead><tr><th>Airline</th><th class="n">Passengers a year</th><th class="n">Share</th></tr></thead><tbody>${car.map(([nm, x]) => `<tr><td>${esc(nm)}</td><td class="n">${fmtInt(x)}</td><td class="n">${fmtPct(x / pax)}</td></tr>`).join("")}</tbody></table>
      <dl class="kv"><dt>Seats filled</dt><dd>${fmtPct(lf)}</dd><dt>Months flown</dt><dd>${months} of 12</dd><dt>Before COVID (${esc(D.tb.windows.before)})</dt><dd>${before ? `${fmtInt(before)} passengers, ${pax >= before ? "+" : "−"}${fmtPct(Math.abs(pax / before - 1))} since` : "not flown regularly"}</dd></dl>`;
  } else if (exact.length) {
    const e = exact[0];
    html += `<h3>Flown today</h3><dl class="kv"><dt>Airlines</dt><dd>${esc(e[8])}</dd><dt>Passengers a year</dt><dd>${fmtInt(e[4])}</dd><dt>Seats filled</dt><dd>${fmtPct(e[4] / e[5])}</dd><dt>Round trips a year</dt><dd>${fmtInt(e[6])}</dd></dl>`;
  }
  if (topFx.length > 1 || (topFx.length && topFx[0][0] !== fx.i)) {
    const rows5 = topFx.slice(0, 5);
    if (!topFx.some(([g]) => g === fx.i)) rows5.push([fx.i, 0]);
    html += `<h3>Where US flights to ${esc(countryName)} land</h3>${barList(D, rows5, fx.i, "passengers a year from the US")}`;
  }
  const gateways = d3.rollups(rows, (v) => d3.sum(v, (r) => r[4]), (r) => r[0]).sort((a, b) => b[1] - a[1]).slice(0, 5);
  if (gateways.length) {
    html += `<h3>US airports with nonstops to ${esc(countryName)}</h3>${barList(D, gateways, us.i, `passengers a year to ${countryName}`)}`;
  }
  html += aircraftBlock(D, dist, A, B);
  html += `<p class="small v-source">Source: BTS T-100 International Segment, all airlines, ${esc(D.meta.windows.live)}. Seat needs assume 80% of seats filled on ${sized ? `the shortest-range airliner that can fly it (${esc(sized.type)}, ${seats} seats)` : `a ${seats}-seat aircraft`}.</p>`;
  return html;
}

/** A Canadian end and no US end: within Canada, or Canada to another country. Canada publishes
 *  no route-level data for these, so this shows each airport's traffic (Statistics Canada) and the range check. */
function canadaSectorBlock(D, A, B) {
  const C = D.caApts || { rows: {} }, yr = C.year;
  const domestic = A.co === "CA" && B.co === "CA";
  let html = "";
  const cell = (rec, k) => {
    const v = rec?.[k];
    if (!v) return `<td class="n muted">not published</td>`;
    return `<td class="n">${fmtInt(v[0])}${v[1] !== yr ? ` <small>(${v[1]})</small>` : ""}</td>`;
  };
  const caEnds = [A, B].filter((x) => x.co === "CA");
  html += `<h3>Passengers a year at ${caEnds.length > 1 ? "each airport" : esc(caEnds[0].i)}, ${yr}</h3>
    <table class="carrier-table"><thead><tr><th>Airport</th><th class="n">Within Canada</th><th class="n">To and from the US</th><th class="n">Other countries</th></tr></thead><tbody>${
    caEnds.map((x) => { const r = C.rows[x.i]; return `<tr><td>${esc(x.i)} · ${esc(x.c || x.n)}</td>${cell(r, "domestic")}${cell(r, "transborder")}${cell(r, "international")}</tr>`; }).join("")}</tbody></table>`;
  const notes = [];
  if (!domestic) {
    const ca = caEnds[0], fx = A.co === "CA" ? B : A;
    const intl = C.rows[ca.i]?.international;
    if (intl && intl[0] === 0) {
      // the airports in the same area that do have flights to other countries
      const near = Object.entries(C.rows).filter(([i, r]) => r.international?.[0] > 0 && D.apt.get(i) && haversine(D.apt.get(i), ca) < 80)
        .sort((x, y) => y[1].international[0] - x[1].international[0]).slice(0, 2);
      notes.push(`${ca.i} had no passengers to or from countries other than the US in ${intl[1]}.${near.length ? ` Nearby, ${near.map(([i, r]) => `${i} had ${fmtInt(r.international[0])}`).join(" and ")}.` : ""}`);
    }
    const usPax = d3.sum(D.intl.filter((r) => r[1] === fx.i), (r) => r[4]);
    const usApts = new Set(D.intl.filter((r) => r[1] === fx.i).map((r) => r[0])).size;
    notes.push(usPax ? `${fx.i} is linked to ${fmtInt(usApts)} US airport${usApts === 1 ? "" : "s"} by nonstop flights carrying ${fmtInt(usPax)} passengers a year (US DOT): a sign of how much North American travel it draws.`
      : `${fx.i} has no nonstop flights to the US in the US DOT data.`);
    const tb = D.tb?.routes?.rows?.filter((r) => r[1] === ca.i) || [];
    if (tb.length) notes.push(`${ca.i} has regular US flights to ${fmtInt(tb.length)} US airport${tb.length === 1 ? "" : "s"}.`);
  }
  if (notes.length) html += `<ul class="facts">${notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`;
  html += `<p class="small">Canada publishes no traffic by route${domestic ? " within Canada" : " to countries other than the US"}. Source: Statistics Canada table 23-10-0253-01 (passengers enplaned and deplaned by airport and sector)${caEnds.some((x) => !C.rows[x.i]) ? "; airports missing from it are shown as not published" : ""}. StatCan withholds some values for confidentiality; a year in brackets marks an older published value.</p>`;
  return html;
}

function checkOutside(D, A, B, dist) {
  const planes = D.meta.aircraft.filter((a) => usable(a) >= dist);
  let html = header(A, B, dist, badge("info", "Outside Route Radar's coverage"));
  html += `<p class="confidence">Route Radar uses US government flight data, which only covers flights that start or end in the US. Here is the range check only.</p>`;
  html += aircraftBlock(D, dist, A, B);
  if (!planes.length) html += `<p>${fmtMi(dist)} is beyond the range of every airliner in service.</p>`;
  return html;
}

let countryOf = (a) => a.co;
function place(a) {
  const city = a.c || a.n;
  if (a.co === "US") return a.r && a.r.startsWith("US-") ? `${city}, ${a.r.slice(3)}` : city;
  return US_CODES.has(a.co) ? city : `${city}, ${countryOf(a)}`;
}
function header(A, B, dist, badgeHtml = "") {
  const gc = AIR?.gc ?? dist;
  const notes = ruleNotes(A, B, gc);
  const fl = AIR?.best && AIR.best.mi > gc * 1.005 ? ` · about ${fmtMi(roundMi(AIR.best.mi))} flown` : "";
  return `<div class="v-head"><div class="v-title"><div class="route-name">${esc(A.i)} – ${esc(B.i)}</div>${badgeHtml}</div>
    <div class="route-sub">${esc(place(A))} to ${esc(place(B))} · ${fmtMi(gc)} great-circle${fl}</div></div>${
    notes.length ? `<div class="callout rule-note">${notes.map((n) => `<p>${esc(n)}</p>`).join("")}</div>` : ""}${airCallout(A, B)}`;
}

// Closed airspace and terrain (site/js/airspace.js): the shortest legal path for each end's own
// airlines. Economics use the shorter one; the callout shows both.
let AIR = null, AIRS = null;
const roundMi = (x) => Math.round(x / 10) * 10;
// "Pakistan's, Ukraine's and Iran's airspace" from rule names like "Pakistan's airspace, closed to ..."
function areaList(ids) {
  const n = ids.map((id) => ruleById(AIRS, id).name.split(",")[0].replace(/^The /, "the "));
  const air = n.filter((x) => / airspace$/.test(x)).map((x) => x.replace(/ airspace$/, "")), other = n.filter((x) => !/ airspace$/.test(x));
  const and = (xs) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
  return esc(and([...(air.length ? [`${and(air)} airspace`] : []), ...other]));
}
const fmtSince = (d) => (!d ? "" : d.length === 7 ? new Date(d + "-15T12:00:00").toLocaleDateString("en-US", { month: "long", year: "numeric" })
  : new Date(d + "T12:00:00").toLocaleDateString("en-US", { day: "numeric", month: "long", year: "numeric" }));
const THE = /^(United |Netherlands|Philippines|Bahamas|Gambia|Maldives|Czech Republic|Dominican Republic|Central African|Democratic Republic|Comoros|Marshall|Solomon|Seychelles)/;
const fromCountry = (cc) => { const n = DREF?.countryName?.[cc] || cc; return `Airlines from ${THE.test(n) ? "the " : ""}${esc(n)}`; };
function ruleLine(r) {
  const when = r.kind === "terrain" ? "" : ` Since ${fmtSince(r.since)}${r.until ? `; the current notice runs to ${fmtSince(r.until)}` : ""}.`;
  return `<li><b>${esc(r.name)}.</b> ${esc(r.note)}${when} <a href="${esc(r.source)}" target="_blank" rel="noopener">Source</a>, checked ${fmtSince(r.checked)}.</li>`;
}
function sideLine(s, gc) {
  if (s.blocked && s.shut) return `${fromCountry(s.cc)} cannot serve this route (${esc(ruleById(AIRS, s.shut).name)}).`;
  if (s.blocked) return `${fromCountry(s.cc)} have no practical path: going around ${areaList(s.avoid)} would more than double the trip.`;
  if (!s.avoid.length) return `${fromCountry(s.cc)} can fly the direct path, ${fmtMi(roundMi(gc))}.`;
  return `${fromCountry(s.cc)} must go around ${areaList(s.avoid)}: about ${fmtMi(roundMi(s.mi))}, ${fmtInt(Math.round((s.mi / gc - 1) * 100))}% farther.`;
}
function airCallout() {
  if (!AIR || AIR.sides.every((s) => !s.blocked && !s.avoid.length)) return "";
  const ids = [...new Set(AIR.sides.flatMap((s) => s.avoid))];
  const rules = ids.map((id) => ruleById(AIRS, id));
  const onlyTerrain = rules.every((r) => r.kind === "terrain");
  const use = AIR.best ? (AIR.sides.length > 1 && AIR.sides.some((s) => s.blocked || s.mi > AIR.best.mi * 1.005)
    ? `The figures below use the shorter legal path: ${fromCountry(AIR.best.cc).replace("Airlines", "airlines")}, ${fmtMi(roundMi(AIR.best.mi))}.`
    : `The figures below use the ${fmtMi(roundMi(AIR.best.mi))} path.`) : "";
  return `<div class="callout air-note"><p><b>${onlyTerrain ? "High terrain on the way" : "Closed airspace on the way"}</b></p>
    <ul class="air-sides">${AIR.sides.map((s) => `<li>${sideLine(s, AIR.gc)}</li>`).join("")}</ul>
    <p>${use} Paths are the shortest that avoid each closed area; real airways and winds add more.</p>
    <details class="air-src"><summary>Sources and dates</summary><ul class="air-rules">${rules.map(ruleLine).join("")}</ul></details></div>`;
}
export const airPath = () => (AIR?.best && AIR.best.path.length > 2 ? AIR.best.path : null);
export const airAreas = () => (AIR?.best ? AIR.best.avoid.map((id) => ruleById(AIRS, id)) : []);

// Airport rules the range check must respect (meta.airport_rules): turboprop-only airports; LGA/DCA perimeters abroad.
let RULES = {}, TURBOPROPS = [], DREF = null;
function ruleNotes(A, B, dist) {
  const out = [];
  for (const [x, y] of [[A, B], [B, A]]) {
    const r = RULES[x.i];
    if (!r) continue;
    if (r.turboprop_only) {
      const reach = TURBOPROPS.filter((p) => usable(p) >= dist);
      out.push(reach.length
        ? `${r.why}. Only a turboprop such as the ${reach[0].type} (${reach[0].seats} seats) could serve this route.`
        : `${r.why}, and no turboprop has the range for ${fmtMi(dist)}. This route could only be flown from ${r.alt} instead.`);
    }
  }
  // LGA/DCA perimeter rules: the US model applies them itself; flag them here for routes abroad
  if (!(US_CODES.has(A.co) && US_CODES.has(B.co))) {
    const banned = perimeterBreak(DREF, A.i, B.i, dist);
    if (banned) out.push(`${banned}: a ${fmtMi(dist)} nonstop is not allowed from it.`);
  }
  return out;
}
// three headline numbers under the verdict
function figures(items) {
  return `<div class="figs">${items.map(([v, l]) => `<div><b>${v}</b><span>${esc(l)}</span></div>`).join("")}</div>`;
}
/** Ranked airports as labelled bars on one scale; the route's own airport is highlighted. */
function barList(D, rows, here, unit) {
  const max = Math.max(...rows.map((r) => r[1]), 1);
  return `<ol class="barlist" aria-label="${esc(unit)}">${rows.map(([g, pax]) => `<li${g === here ? ' class="here"' : ""}>
    <span class="bl-name"><b>${esc(g)}</b> ${esc(D.apt.get(g)?.c || "")}</span>
    <span class="bl-bar"><i style="width:${(pax / max * 100).toFixed(1)}%"></i></span>
    <span class="bl-val">${pax ? fmtInt(pax) : "none"}</span></li>`).join("")}</ol><p class="small bl-unit">${esc(unit[0].toUpperCase() + unit.slice(1))}, both directions.</p>`;
}
function list(title, items, cls) {
  if (!items.length) return "";
  const cap = (x) => x.charAt(0).toUpperCase() + x.slice(1);
  return `<h3>${esc(title)}</h3><ul class="${cls}">${items.map((x) => `<li>${esc(cap(x))}</li>`).join("")}</ul>`;
}

/** Schedule, per-seat economics and pricing for one airline flying a new route. */
function perFlightText(n) {
  if (n < 0.95) return `1 passenger every ${Math.round(1 / n)} flights`;
  const k = Math.round(n);
  return `${fmtInt(k)} passenger${k === 1 ? "" : "s"} a flight`;
}
function economicsBlock(D, o, p, ctx = {}) {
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
    <dt>Passengers a year</dt><dd>${fmtInt(o.pax)}${o.paxLo != null ? ` <span class="small">(80% range ${fmtInt(Math.round(o.paxLo / 100) * 100)} to ${fmtInt(Math.round(o.paxHi / 100) * 100)})</span>` : ""}</dd>
    <dt>Seats filled</dt><dd>${fmtPct(o.lf)} <span class="small">(${name} usually fills ${fmtPct(usual)})</span></dd>
    <dt>Revenue a year</dt><dd>${fmtMoney(o.rev)}</dd>
    <dt>Operating cost a year</dt><dd>${fmtMoney(o.cost)}</dd>
    <dt>Operating margin</dt><dd class="${o.margin >= 0 ? "pos" : "negv"}">${fmtMoney(o.margin)} (${o.mpct < -1 ? `costs are ${fmtInt(o.cost / o.rev)}× revenue` : fmtPct(o.mpct)})</dd>
    <dt>Margin per airborne hour</dt><dd>${fmtMoney(o.mph)} <span class="small">(aircraft time is what an airline is short of)</span></dd>
    ${o.cann > 0 ? `<dt>Connecting tickets it already sells here</dt><dd>${fmtMoney(o.cann)} a year; after the half assumed lost from other flights, margin is <b class="${o.netMargin >= 0 ? "pos" : "negv"}">${fmtMoney(o.netMargin)}</b></dd>` : ""}
    ${o.pProfit != null ? `<dt>Chance it makes money</dt><dd>${fmtPct(o.pProfit)} <span class="small">(share of past launches with a similar estimated margin that made money)</span></dd>` : ""}</dl>`;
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
  return h + `<p class="callout">${verdict}</p><p class="small">Cost = about ${o.hrs.toFixed(1)} airborne hours a flight × what airlines report it costs to fly a ${fmtInt(o.gauge)}-seat aircraft for an hour, adjusted to ${poss(name)} own costs, plus its overheads per seat, seat-mile and passenger (Form 41). Fares = the average fare ${name} charges at this distance, from the ticket sample${o.fareAdj < 1 ? `, ${fmtPct(1 - o.fareAdj)} lower because one more airline on a route lowers fares (measured on past entries)` : ""}. Passengers include the measured growth in travel when ${o.f.n_comp_all > 0 ? "one more airline joins a route" : "a first nonstop starts"} (${fmtPct(Math.exp(o.demandAdj) - 1)} more travellers).</p>` + whatIfPanel(D, o, ctx);
}

// ---------- what-if: change fare, schedule, aircraft ----------
let wi = null;
function whatIfPanel(D, o, ctx) {
  wi = { D, o, ...ctx };
  const planes = D.meta.aircraft.filter((a) => usable(a) >= o.dist);
  const fare = Math.round(o.fare);
  const wkMax = Math.max(21, Math.ceil(o.weekly));
  return `<section class="whatif" aria-labelledby="wi-h"><h3 id="wi-h">Try your own numbers</h3>
    <div class="wi-grid">
      <label for="wi-fare">Average one-way fare <output id="wi-fare-out">${fmtMoney(fare)}</output></label>
      <input type="range" id="wi-fare" min="${Math.max(20, Math.round(o.baseFare * 0.4))}" max="${Math.round(o.baseFare * 3)}" step="1" value="${fare}">
      <label for="wi-wk">Round trips a week <output id="wi-wk-out">${o.weekly.toFixed(1)}</output></label>
      <input type="range" id="wi-wk" min="1" max="${wkMax}" step="1" value="${Math.min(wkMax, Math.max(1, Math.round(o.weekly)))}">
      <label for="wi-ac">Aircraft</label>
      <select id="wi-ac"><option value="">${fmtInt(o.gauge)} seats (${esc(o.prof.name)} average)</option>${planes
        .map((a) => `<option value="${a.seats}">${esc(a.type)}, ${fmtInt(a.seats)} seats</option>`).join("")}</select>
      <label for="wi-el">Price elasticity of demand</label>
      <input type="number" id="wi-el" value="-1.2" step="0.1" min="-3" max="0">
    </div>
    <dl class="kv" id="wi-out" aria-live="polite"></dl>
    <button type="button" id="wi-reset" class="btn-quiet">Reset</button>
    <p><button type="button" class="btn-quiet" id="wi-xlsx">Download the workings (Excel)</button></p>
    <p class="small">Passengers respond to the fare you set: at −1.2, a fare 10% higher loses about 11% of passengers. Published studies of air travel put the elasticity between about −0.7 (business, short trips) and −1.5 (leisure), so −1.2 is an assumption you can change. Passengers never exceed seats flown.</p>
  </section>`;
}

export function bindWhatIf(root) {
  bindEcon(root);
  const el = (id) => root.querySelector(`#${id}`);
  if (!wi || !el("wi-fare")) return;
  const { D, o } = wi;
  const draw = () => {
    const fare = +el("wi-fare").value, weekly = +el("wi-wk").value;
    const seatsPerDep = el("wi-ac").value ? +el("wi-ac").value : undefined;
    const elasticity = Math.min(0, +el("wi-el").value || 0);
    const r = sizeRoute(D, o.b, o.f, o.dist, { fare, weekly, seatsPerDep, elasticity, brandOdRev: o.cannRaw });
    el("wi-fare-out").textContent = fmtMoney(fare);
    el("wi-wk-out").textContent = weekly >= 7 ? `${weekly} (${(weekly / 7).toFixed(1)} a day)` : `${weekly}`;
    el("wi-out").innerHTML = `
      <dt>Passengers a year</dt><dd>${fmtInt(r.pax)}${r.pax >= r.seats - 0.5 ? " <span class=\"small\">(every seat sold)</span>" : ""}</dd>
      <dt>Seats filled</dt><dd>${fmtPct(r.lf)}</dd>
      <dt>Revenue a year</dt><dd>${fmtMoney(r.rev)}</dd>
      <dt>Operating cost a year</dt><dd>${fmtMoney(r.cost)}</dd>
      <dt>Operating margin</dt><dd class="${r.margin >= 0 ? "pos" : "negv"}">${fmtMoney(r.margin)}${r.rev > 0 ? ` (${r.mpct < -1 ? `costs are ${fmtInt(r.cost / r.rev)}× revenue` : fmtPct(r.mpct)})` : ""}</dd>
      <dt>Break-even seats sold</dt><dd>${r.beLf > 1 || r.beLf < 0 ? "more than every seat" : fmtPct(r.beLf)}</dd>
      <dt>Margin per airborne hour</dt><dd>${fmtMoney(r.mph)}</dd>
      ${r.cann > 0 ? `<dt>After connecting tickets it takes from ${esc(poss(o.prof.name))} other flights</dt><dd class="${r.netMargin >= 0 ? "pos" : "negv"}">${fmtMoney(r.netMargin)}</dd>` : ""}
      ${r.pProfit != null ? `<dt>Chance it makes money</dt><dd>${fmtPct(r.pProfit)}</dd>` : ""}`;
  };
  const reset = () => {
    el("wi-fare").value = Math.round(o.fare);
    el("wi-wk").value = Math.min(+el("wi-wk").max, Math.max(1, Math.round(o.weekly)));
    el("wi-ac").value = "";
    el("wi-el").value = "-1.2";
    draw();
  };
  for (const id of ["wi-fare", "wi-wk", "wi-ac", "wi-el"]) el(id).addEventListener("input", draw);
  el("wi-reset").addEventListener("click", reset);
  el("wi-xlsx").addEventListener("click", () => {
    const btn = el("wi-xlsx");
    btn.disabled = true;
    downloadWorkbook({
      airline: o.prof.name, code: o.b, a: wi.a, b: wi.bb, from: wi.from, to: wi.to, kind: "new",
      window: D.meta.windows.live, base: newBase(o, o.prof, D.meta), months: null,
      notes: [`Launch fit: scores higher than ${wi.pct}% of the routes US airlines could launch today.`],
    }).catch((e) => { btn.textContent = `Download failed: ${e.message}`; }).finally(() => { btn.disabled = false; });
  });
  draw();
}

/** Rough per-seat cost of an international route: the big three US network airlines'
 * calibrated cost per seat-mile, scaled for distance. Their reported costs are domestic,
 * so this is a guide to the order of magnitude, not a quote. */
function intlSeatBlock(D, dist, sized, seats, need3x) {
  const big = ["AA", "DL", "UA"].map((b) => D.meta.brand_profile[b]).filter(Boolean);
  if (!big.length) return "";
  const avg = {};
  for (const k of ["brand_factor", "ind_seat", "ind_pax", "ind_asm"]) avg[k] = d3.mean(big, (p) => p[k]);
  const lf = 0.8, weekly = 3;
  const seatsYr = weekly * 52 * 2 * seats;
  const c = routeCost(D, avg, dist, seats, seatsYr, seatsYr * lf);
  const cps = c.cost / seatsYr;
  return `<h3>Per seat, one way (rough guide)</h3><dl class="kv">
    <dt>Cost to fly one seat</dt><dd>${fmtMoney(cps)}</dd>
    <dt>Break-even fare at ${fmtPct(lf)} full</dt><dd>${fmtMoney(cps / lf)} one way<span class="sub">about ${fmtMoney((2 * cps) / lf)} return</span></dd>
    <dt>Cost of ${weekly} round trips a week</dt><dd>${fmtMoney(seatsYr * cps)} a year<span class="sub">${fmtInt(seatsYr)} seats${sized ? ` on the ${esc(sized.type)}` : ""}</span></dd>
    <dt>Passengers needed a year</dt><dd>${fmtInt(need3x)}<span class="sub">at that fare</span></dd></dl>
    <p class="small">Cost = about ${c.hrs.toFixed(1)} airborne hours a flight × the cost per hour airlines report for a ${fmtInt(seats)}-seat aircraft (Form 41), plus the average overheads of American, Delta and United. Fitted on domestic flying, so read long-haul results as an order of magnitude.</p>`;
}
function aircraftBlock(D, dist, A, B) {
  if (A && B && [A, B].some((x) => RULES[x.i]?.turboprop_only)) {
    const tp = TURBOPROPS.filter((a) => usable(a) >= dist);
    return tp.length ? `<p class="small">Turboprops that can fly ${fmtMi(dist)} within 90% of its published range: ${tp.map((p) => `${esc(p.type)} (${fmtInt(p.seats)} seats)`).join(", ")}.</p>` : "";
  }
  const planes = D.meta.aircraft.filter((a) => usable(a) >= dist);
  if (!planes.length) return "";
  const nb = planes.filter((p) => p.kind === "narrowbody" || p.kind === "regional");
  const list = (ps) => `<ul class="planes">${ps.map((p) => `<li><span>${esc(p.type)}</span><span class="n">${fmtInt(p.seats)} seats</span></li>`).join("")}</ul>`;
  if (nb.length) return `<h3>Aircraft that can fly it</h3>${list(nb)}<p class="small">Single-aisle jets that can fly ${fmtMi(dist)} within 90% of their published range. A widebody would only make sense on a very large market.</p>`;
  return `<h3>Aircraft that can fly it</h3>${list(planes)}<p class="small">No single-aisle jet can fly ${fmtMi(dist)} within 90% of its published range; these widebodies can. The 90% rule is cautious: airlines stretch some types further on light loads (United has flown San Francisco–Adelaide, about 8,080 mi, on a Boeing 787-9).</p>`;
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

export async function checkRoute(D, A, B) {
  countryOf = (a) => D.countryName[a.co] || a.co;
  RULES = D.meta.airport_rules || {};
  TURBOPROPS = D.meta.turboprops || [];
  DREF = D;
  const dist = haversine(A, B);
  AIR = null;
  if (dist >= 1) {
    try { AIRS = await loadAirspace(); AIR = homeSides(AIRS, { ...A, cc: A.co }, { ...B, cc: B.co }); AIR.A = A; AIR.B = B; } catch { AIR = null; }
  }
  // two codes for one airfield (FAA and IATA codes, e.g. 61B and BLD): nothing to fly
  if (A.i === B.i || dist < 1) {
    return `${header(A, B, dist, badge("info", "Same airport"))}<p class="confidence">${A.i === B.i ? `Both ends are ${esc(A.i)}.` : `${esc(A.i)} and ${esc(B.i)} are two codes for the same airfield (${esc(A.n || B.n)}).`} Pick two different airports to check a route.</p>`;
  }
  const domestic = D.served.has(A.i) && D.served.has(B.i);
  if (domestic) return checkDomestic(D, A, B, dist);
  if (AIR && !AIR.best) {
    return `${header(A, B, dist, badge("bad", "No legal nonstop path today"))}<p class="confidence">Neither end's own airlines may fly this route nonstop today, so no passenger or profit estimate is shown. Travellers between ${esc(place(A))} and ${esc(place(B))} connect through a third country; an airline from a third country could fly it only with rights both governments grant.</p>`;
  }
  const flown = AIR?.best ? AIR.best.mi : dist;  // the shorter legal path: time, cost and range use it
  if (US_CODES.has(A.co) !== US_CODES.has(B.co)) return checkInternational(D, A, B, flown);
  if (US_CODES.has(A.co) && US_CODES.has(B.co)) return checkDomestic(D, A, B, dist);
  return checkGlobal(D, A, B, flown);
}

/** The source that would count this pair if it flew: one end in a country whose statistics list
 * every route touching it (Australia's and Taiwan's: international routes only). */
const CC_SRC = { US: "T100", GB: "CAA", IN: "DGCA", BR: "ANAC", AU: "BITRE", TW: "TWCAA" };
const COUNTRY_SRC = { US: "US DOT T-100", GB: "the UK Civil Aviation Authority", IN: "India's DGCA", BR: "Brazil's ANAC", AU: "Australia's BITRE", TW: "Taiwan's Civil Aeronautics Administration" };
export function coveringSource(G, A, B) {
  // Sources that list every route touching their country. Eurostat is not one: it lists each
  // reporting airport's main partner airports only, so it proves a pair unflown only when both
  // airports report to it themselves (Paris-Cape Town flies in season with no figure after 2019).
  const complete = new Set(G.model.complete || ["US", "GB", "BR", "IN"]);
  const io = G.model.intl_only || ["AU", "TW"];
  for (const X of [A, B]) {
    if (complete.has(X.cc)) return { cc: X.cc, name: COUNTRY_SRC[X.cc] };
    if (!["AU", "TW"].includes(X.cc) || !G.model.covered.includes(X.cc) || A.cc === B.cc) continue;
    const m = (G.model.city_merged || {})[X.cc];  // a city-level source files a city's other airports under its main one
    if (m && (m[A.iata] || m[B.iata])) continue;
    return { cc: X.cc, name: COUNTRY_SRC[X.cc] };
  }
  if (G.estat?.has(A.iata) && G.estat?.has(B.iata) && !(A.cc === B.cc && io.includes(A.cc) && !["AU", "TW"].includes(A.cc)))
    return { cc: A.cc, name: "Eurostat", both: true };
  return null;
}

// Airports a source counts together with a neighbour, so "no flights" there would be wrong
// (international pairs only: DGCA's domestic tables have counted them apart since 2025)
const SHARED_IN = { GOX: { with: "GOI", note: "India's DGCA counts Goa's two airports, Dabolim (GOI) and Mopa (GOX), together under GOI on international routes" },
  NMI: { with: "BOM", note: "India's DGCA counts Mumbai's two airports, Chhatrapati Shivaji (BOM) and Navi Mumbai (NMI), together under BOM on international routes" } };
const sharedFor = (X, A, B) => (A.cc !== B.cc ? SHARED_IN[X.iata] : null);

const fmtMonth = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("en-US", { month: "long", year: "numeric" });
const UNLIKE = 0.02; // below this share of comparable pairs with a nonstop, the passenger figure is a sketch
export const SRC_NAME = { T100: "US DOT T-100", T100I: "US DOT T-100 International", CAA: "UK Civil Aviation Authority", ESTAT: "Eurostat", ANAC: "Brazil's civil aviation agency (ANAC)", BITRE: "Australia's BITRE", DGCA: "India's DGCA", TWCAA: "Taiwan's Civil Aeronautics Administration" };

/** Airports near either end (within the model's nearby-hub ring, 400 km) that already fly nonstop to
 * the other end's city, nearest first: passengers where a source counts them, else on timetables. */
function nearbyHubs(G, A, B) {
  const out = [];
  const key = (x, y) => (x < y ? `${x}-${y}` : `${y}-${x}`);
  for (const [X, Y] of [[A, B], [B, A]]) {
    for (const h of G.near.side(X, Y).hubs) {
      let best = { to: h.to[0], pax: null, src: null };
      for (const t of h.to) { const o = G.pairs.get(key(h.iata, t)); if (o && (best.pax == null || o.pax > best.pax)) best = { to: t, pax: o.pax, src: o.src }; }
      out.push({ end: X, other: Y, hub: G.apt.get(h.iata), km: h.mi * 1.609344, ...best });
    }
  }
  return out.sort((x, y) => x.km - y.km);  // nearest first: where travellers at that end go today
}

/** Each end's country's long-haul gateways (beyond the nearby ring) already flying to the other end. */
function gatewayHubs(G, A, B) {
  const out = [];
  const key = (x, y) => (x < y ? `${x}-${y}` : `${y}-${x}`);
  for (const [X, Y] of [[A, B], [B, A]]) {
    for (const h of G.near.gateways(X, Y)) {
      let best = { to: h.to[0], pax: null, src: null };
      for (const t of h.to) { const o = G.pairs.get(key(h.iata, t)); if (o && (best.pax == null || o.pax > best.pax)) best = { to: t, pax: o.pax, src: o.src }; }
      out.push({ end: X, other: Y, hub: G.apt.get(h.iata), km: h.mi * 1.609344, deg: h.deg, ...best });
    }
  }
  return out;
}

let CAPS = null;
const loadCapitals = () => (CAPS ||= fetch("data/global/capitals.json").then((r) => r.json()).catch(() => null));
let SECOND = null;
const loadSecond = () => (SECOND ||= fetch("data/global/second_city.json").then((r) => r.json()).catch(() => null));

/** Why a gateway route does not rule out a second city: how often second cities have their own regular
 * nonstop (second_city.py, counted 10,000+ a year), by the second city's network abroad compared with the
 * gateway's, at this distance; and real places with several airports flying to the same city. */
function secondCityNote(G, D, sc, gws, odds) {
  if (!sc || !gws[0]?.deg) return "";  // a gateway with no year-round flights abroad has no share to compare
  const g0 = gws[0], X = g0.end, Y = g0.other;
  const own = G.near.degree(X.iata, Y.iata), share = own / Math.max(g0.deg, 1), dist = distMi(X, Y);
  const r = (b) => b.linked / Math.max(b.pairs, 1);
  const pct = (b) => `${Math.round(100 * r(b))}%`;
  const db = sc.share_by_dist.find((d) => dist >= d.lo && dist < d.hi) || sc.share_by_dist.at(-1);
  const mine = db.bands.find((b) => share >= b.lo && share < b.hi) || db.bands.at(-1);
  const hub = sc.by_hub.find((b) => G.near.degree(Y.iata, X.iata) >= b.lo && G.near.degree(Y.iata, X.iata) < b.hi);
  const nm = (k) => cityName(k, G.apt.get(k)?.city);
  const cname = (cc) => D.countryName[cc] || cc;
  // places with several airports flying into the destination's city: the same country first, else the country with the most
  const by = new Map();
  for (const k of G.near.into(Y)) { const K = G.apt.get(k); if (!K || K.cc === Y.cc) continue; (by.get(K.cc) || by.set(K.cc, []).get(K.cc)).push(k); }
  const top = (list) => [...new Set(list.sort((a, b) => G.near.degree(b, "") - G.near.degree(a, "")).map(nm))];
  const home = top(by.get(X.cc) || []);
  const [occ, olist] = [...by.entries()].filter(([c]) => c !== X.cc).sort((a, b) => new Set(b[1].map(nm)).size - new Set(a[1].map(nm)).size)[0] || [];
  const other = olist ? top(olist) : [];
  const join = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
  const eg = home.length >= 2 ? `in ${esc(cname(X.cc))}, ${esc(join(home.slice(0, 4)))} all fly to ${esc(nm(Y.iata))}`
    : other.length >= 2 ? `${esc(join(other.slice(0, 4)))} in ${esc(cname(occ))} all fly to ${esc(nm(Y.iata))}${other.length > 4 ? `, among ${other.length} cities there that do` : ""}` : "";
  const fmtB = (b) => (b.hi > 1 ? `${Math.round(b.lo * 100)}% or more` : b.lo === 0 ? `under ${Math.round(b.hi * 100)}%` : `${Math.round(b.lo * 100)}–${Math.round(b.hi * 100)}%`);
  const rows = db.bands.map((b) => `<tr${b === mine ? ' class="here"' : ""}><td>${fmtB(b)}${b === mine ? ` <span class="rt-sub">${esc(nm(X.iata))}</span>` : ""}</td><td class="num">${fmtInt(b.pairs)}</td><td class="num">${pct(b)}</td></tr>`).join("");
  return `<p>That does not rule out a nonstop from ${esc(nm(X.iata))}: countries often have several cities flying to the same place${eg ? ` (${eg})` : ""}. Measured on ${fmtInt(sc.pairs)} airport pairs where a bigger airport in the same country already flies to the destination, ${Math.round((100 * sc.linked) / sc.pairs)} in 100 second cities have their own regular nonstop (10,000+ passengers a year). What tips it is the second city's own network abroad next to the gateway's, the destination's size as a hub, and distance. ${esc(nm(X.iata))} has ${fmtInt(own)} year-round destinations abroad, ${Math.round(share * 100)}% of ${esc(nm(g0.hub.iata))}'s ${fmtInt(g0.deg)}${own < 5 ? ", fewer than the 5 these figures start from" : ""}; at ${fmtInt(db.lo)}–${fmtInt(db.hi > 15000 ? Math.round(dist) : db.hi)} miles, ${pct(mine)} of second cities that well connected have one.${hub ? ` ${esc(nm(Y.iata))} has ${fmtInt(G.near.degree(Y.iata, X.iata))} destinations abroad; ${pct(hub)} of second cities flying to hubs that size have a nonstop.` : ""} The estimate above (${esc(odds)}) is for this pair alone: it also weighs both cities' populations, incomes and links abroad.</p>
    <table class="compare sc-tab"><caption>Second cities with their own regular nonstop, ${fmtInt(db.lo)}–${db.hi > 15000 ? "longest" : fmtInt(db.hi)} miles, by network abroad compared with the gateway's</caption><thead><tr><th>Network abroad, share of the gateway's</th><th class="num">Pairs</th><th class="num">With a nonstop</th></tr></thead><tbody>${rows}</tbody></table>`;
}

const erf = (x) => { const s = Math.sign(x), a = Math.abs(x), t = 1 / (1 + 0.3275911 * a);
  return s * (1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-a * a)); };
const PHI = (z) => 0.5 * (1 + erf(z / Math.SQRT2));
const airKey = (n) => (n.startsWith("Air ") ? n.split(" ").slice(0, 2).join(" ") : n.split(/[ ,(]/)[0]);

/** A losing route is not fixed: what single change would make it break even, how far that is from what
 * airlines achieve today, and the result under measured alternatives (the top of the likely range, other
 * airlines' published costs and fares, the highest US fares at this length). Plane and schedule re-chosen
 * for each case (bestPlan), so no case is judged on a schedule sized for another. */
export function pathsToProfit(D, dist, e, pl, planes) {
  const fe = fareEstimate(D, dist);
  if (!fe || !pl) return null;
  const E = fe.E, yr0 = pl.r.profitFl * pl.r.flights;
  const best = (pax, lvl) => bestSchedule(D, dist, pax, { ...(lvl || {}), planes });
  const lvls = (E.airlines || []).map((a) => { const f = (E.fare_levels?.airlines || []).find((x) => airKey(x.name) === airKey(a.name));
    return f ? { name: airKey(a.name) === "Air France-KLM" ? "Air France-KLM" : a.name.replace(/ (Group|network|airlines|International & Freight|\(air transportation\))/g, "").trim(), cost: a.factor, fare: f.factor } : null; }).filter(Boolean);
  if (dist <= 2500) for (const l of (E.market_levels || []).filter((l) => l.name !== "IndiGo, all costs")) lvls.push({ ...l, ...levelFactors(D, l), name: l.name.replace(", before currency losses", "") });
  const ranked = lvls.map((l) => ({ ...l, p: best(e.pax, l) })).filter((l) => l.p).sort((a, b) => b.p.yr - a.p.yr);
  const air = ranked[0];
  const cases = [
    ["Best plane and schedule for today's estimate", best(e.pax)],
    [`Travellers at the top of the likely range (${fmtInt(Math.round(e.hi / 1000) * 1000)} a year)`, best(e.hi)],
    [`Fares at the top of what US airlines charge at this length (+${Math.round((E.fare_spread[1] - 1) * 100)}%)`, best(e.pax, { cost: 1, fare: E.fare_spread[1], lf: 0.8 })],
    ...(air ? [[`${poss(air.name)} published costs and fares`, air.p], [`${poss(air.name)} costs and fares, top of the range`, best(e.hi, air)]] : []),
  ].filter(([, p]) => p);
  // no plane this airport allows can be costed at this length (e.g. turboprop-only and out of reach): no panel
  if (!cases.length) return null;
  // single levers on the headline plane and schedule
  const fareUp = pl.beFare / pl.fare - 1, costCut = Math.max(0, -pl.r.profitFl / pl.r.costFl);
  // already pays with another plane or schedule: no traveller lever needed
  const paysNow = (cases[0]?.[1]?.yr ?? -1) >= 0;
  let need = null;
  if (!paysNow) for (let m = 1.02; m <= 30; m *= 1.02) { const b = best(e.pax * m); if (b && b.yr >= 0) { need = e.pax * m; break; } }
  // chance the real figure is that high: log-normal through the likely range (10th and 90th percentiles)
  const mu = (Math.log(e.lo) + Math.log(e.hi)) / 2, sig = (Math.log(e.hi) - Math.log(e.lo)) / (2 * 1.2816);
  const chance = need ? 1 - PHI((Math.log(need) - mu) / sig) : 0;
  const maxFare = Math.max(E.fare_spread[1], ...(E.fare_levels?.airlines || []).map((a) => a.factor));
  const minCost = (E.airlines || []).reduce((m, a) => (a.factor < m.factor ? a : m), { factor: 1, name: "US airlines" });
  return { yr0, cases, air, fareUp, costCut, need, chance, maxFare, minCost, fe, paysNow };
}

/** US domestic: what would turn a losing launch into a paying one, on the same airline's estimate. */
export function domesticPaths(best, options) {
  if (!best || !(best.margin < 0) || !(best.rev > 0) || !(best.pax > 0)) return null;
  const fareUp = best.cost / best.rev - 1;           // revenue per traveller needed, same travellers
  const costCut = 1 - best.rev / best.cost;          // cost per flight needed, same fares
  const need = best.beLf > 0 && best.beLf <= 1 && Number.isFinite(best.bePax) ? best.bePax : null;  // travellers on this schedule
  let chance = null;
  if (need && best.paxLo > 0 && best.paxHi > best.paxLo) {
    const mu = (Math.log(best.paxLo) + Math.log(best.paxHi)) / 2, sig = (Math.log(best.paxHi) - Math.log(best.paxLo)) / (2 * 1.2816);
    chance = 1 - PHI((Math.log(need) - mu) / sig);
  }
  const other = options.filter((o) => o !== best && o.margin > 0).sort((x, y) => y.margin - x.margin)[0] || null;
  return { fareUp, costCut, need, chance, other };
}

function domesticPathsBlock(best, options) {
  const P = domesticPaths(best, options);
  if (!P) return "";
  const nm = esc(best.prof.name);
  const lever = [
    `fares ${fmtPct(P.fareUp)} higher on average (about ${fmtMoney(best.fare * (1 + P.fareUp))} one way), with the same travellers`,
    `costs ${fmtPct(P.costCut)} lower per flight, with the same fares`,
    P.need ? `about ${fmtInt(Math.round(P.need / 1000) * 1000)} travellers a year on the same ${fmtInt(best.weekly)} round trips a week, against ${fmtInt(best.pax)} estimated${P.chance != null ? ` (about a ${Math.round(100 * P.chance)}% chance demand is that high, from the likely range above)` : ""}`
      : `more travellers alone would not do it: at this fare each extra seat sold costs more than it brings in`,
  ];
  const oth = P.other ? `<p>Another airline already gets there on its own costs and fares: <b>${esc(P.other.prof.name)}</b> is estimated to make ${fmtMoney(P.other.margin)} a year (the ranked table below).</p>` : "";
  return `<div class="callout paths"><p><b>Could it pay if things change?</b> The loss is ${nm}'s estimate today, not a fixed fact${Math.min(P.fareUp, P.costCut) < 0.05 ? ", and it is close" : ""}. Any one of these would bring it to break-even:</p>
    <ul class="facts">${lever.map((x) => `<li>${x}</li>`).join("")}</ul>${oth}
    <p class="small">Fares and travellers move together: a higher fare loses some travellers. The calculator below changes the fare, schedule and plane together and shows the result.</p></div>`;
}

function pathsBlock(D, dist, e, pl, round, planes) {
  if (!pl || pl.r.profitFl * pl.r.flights >= 0) return "";
  const P = pathsToProfit(D, dist, e, pl, planes);
  if (!P) return "";
  const M = (v) => `${v < 0 ? "−" : "+"}${fmtMoney(Math.abs(v))}`;
  const wins = P.cases.filter(([, p]) => p.yr >= 0);
  const within = [];
  if (P.fareUp <= P.maxFare - 1) within.push("higher fares");
  if (P.costCut <= 1 - P.minCost.factor) within.push("lower costs");
  if (P.need && P.chance >= 0.1) within.push("more travellers");
  const lever = [
    `fares ${fmtPct(P.fareUp)} higher ($${fmtInt(Math.round(pl.beFare / 10) * 10)} one way, against $${fmtInt(pl.fare)}; the highest fare level measured is ${fmtPct(P.maxFare - 1)} above US airlines' at this length)`,
    `costs ${fmtPct(P.costCut)} lower per flight${P.minCost.factor < 1 ? ` (the lowest published cost level, ${esc(P.minCost.name)}, is ${fmtPct(1 - P.minCost.factor)} below US airlines')` : ""}`,
    P.paysNow ? null : P.need ? `about ${fmtInt(round(P.need))} travellers a year, ${(P.need / e.pax).toFixed(1)}× the estimate, with the plane and schedule re-chosen (from the likely range, about ${P.chance < 0.01 ? "fewer than 1" : Math.round(P.chance * 100)} in 100 chance the real figure is that high)` : "more travellers alone would not do it: at today's fares no plane or schedule breaks even, so carrying more only multiplies the loss",
  ].filter(Boolean);
  const b0 = P.cases[0][1];
  const now = P.paysNow ? `<p><b>A different plane and schedule already pays on today's estimate:</b> the ${esc(b0.a.type)} at ${fmtInt(b0.weekly)} round trips a week would make about ${fmtMoney(b0.yr)} a year (first row below). The headline uses the smallest plane that reaches, sized to the travellers.</p>` : "";
  const big = P.cases.reduce((m, c) => (c[1].r.revYr > (m?.[1].r.revYr ?? -1) ? c : m), null);
  const close = Math.min(P.fareUp, P.costCut) < 0.05;
  return `<div class="callout paths"><p><b>Could it pay if things change?</b> The loss is today's estimate, not a fixed fact${close ? ", and it is close" : ""}. Any one of these would bring the ${esc(pl.plane.type)} schedule above to break-even:</p>
    <ul class="facts">${lever.map((x) => `<li>${x}</li>`).join("")}</ul>${now}
    <table class="compare"><thead><tr><th>If</th><th>Plane</th><th class="num">Round trips a week</th><th class="num">Profit a year</th></tr></thead><tbody>
    ${P.cases.map(([n, p]) => `<tr${p.yr >= 0 ? ' class="pays"' : ""}><td>${esc(n)}</td><td>${esc(p.a.type)}</td><td class="num">${fmtInt(p.weekly)}</td><td class="num ${p.yr < 0 ? "neg" : ""}">${M(p.yr)}</td></tr>`).join("")}</tbody></table>
    <p>${wins.length ? `It pays in ${wins.length} of these ${P.cases.length} cases.` : `It loses money in all ${P.cases.length} cases, so it would take several changes together.`} ${within.length ? `Within what airlines achieve today: ${within.join(", ")}.` : "No single change is within what airlines achieve today."}${big ? ` Margins are thin: on the biggest schedule here (${esc(big[1].a.type)}, ${fmtInt(big[1].weekly)} round trips a week) each 1% on the average fare moves profit by about ${fmtMoney(big[1].r.revYr / 100)} a year, which is why fare levels and costs decide routes like this.` : ""}</p>
    <p class="small">Each row picks the plane and schedule that make the most money in that case. Other airlines' levels are their own published cost per seat-km and revenue per passenger-km relative to US airlines', moved to this trip length; they include cargo and short flights, so treat them as approximate.${P.need ? " The chance comes from the likely range (8 in 10 real routes fell inside it on regions the model never saw), read as a log-normal spread." : ""}</p></div>`;
}

/** What could make this route happen, from the data: airspace reopening, both ends being capitals,
 * who would operate it when the country's gateways already fly it, and demand at the top of the range. */
function changeBlock(G, A, B, e, gws, caps, small, need, dist) {
  const out = [];
  const nameOf = (X) => esc(cityName(X.iata, X.city));
  if (AIR) for (const s of AIR.sides) {
    const closed = s.avoid.map((id) => ruleById(AIRS, id)).filter((r) => r.kind !== "terrain");
    if (!closed.length) continue;
    const what = areaList(closed.map((r) => r.id));
    if (s.blocked) out.push(`<b>Airspace reopening.</b> If ${what} reopened to ${fromCountry(s.cc).replace("Airlines", "airlines")}, they could fly it nonstop; today they cannot.`);
    else if (s.mi > AIR.gc * 1.05) out.push(`<b>Airspace reopening.</b> If ${what} reopened to ${fromCountry(s.cc).replace("Airlines", "airlines")}, their flights would be about ${fmtMi(roundMi(s.mi - AIR.gc))} shorter (${fmtInt(Math.round((s.mi / AIR.gc - 1) * 100))}% less flying).`);
  }
  const ca = caps?.airports?.[A.iata], cb = caps?.airports?.[B.iata];
  if (ca && cb && A.cc !== B.cc) {
    const b = caps.bands.find((x) => dist >= x.lo && dist < x.hi);
    const pc = (n, d) => { const v = (100 * n) / Math.max(d, 1); return `${v < 10 ? v.toFixed(1) : Math.round(v)}%`; };
    out.push(`<b>Two capitals.</b> ${esc(ca)} and ${esc(cb)} are national capitals: governments, embassies and head offices create year-round travel, much of it in premium cabins, and governments sometimes back such links.${b ? ` Of capital pairs ${fmtInt(b.lo)}–${fmtInt(b.hi)} miles apart, ${pc(b.capital_linked, b.capital_pairs)} have a nonstop, against ${pc(b.other_linked, b.other_pairs)} of other pairs of large airports (partly because capitals are often their country's biggest city).` : ""}`);
  }
  if (gws.length) {
    const g0 = gws[0];
    out.push(`<b>Who would fly it.</b> The airlines flying from ${gws.slice(0, 2).map((h) => nameOf(h.hub)).join(" and ")} fill those flights with connecting travellers from their whole network, so a nonstop from ${nameOf(g0.end)} would mostly take passengers off their own planes. It is likelier from an airline based at the other end, in ${esc(DREF.countryName[g0.other.cc] || g0.other.cc)}, which has no such hub to protect, or if ${nameOf(g0.end)} becomes a base for a long-haul airline.`);
  }
  if (small && need && e.pax < need && e.hi >= need) out.push(`<b>More travellers.</b> At the top of the likely range (about ${fmtInt(Math.round(e.hi / 1000) * 1000)} a year) a ${small.type} would fill three round trips a week.`);
  return out.length ? `<div class="callout change-note"><p><b>What could change this</b></p><ul>${out.map((x) => `<li>${x}</li>`).join("")}</ul></div>` : "";
}

/** One line on onward connections: timetable destinations at each end, and at the busiest nearby hub. */
function onwardNote(G, A, B, hubs) {
  if (!G.model.features.includes("ldeg_lo")) return "";
  const d = (X, Y) => G.near.degree(X.iata, Y.iata);
  const name = (X) => `${cityName(X.iata, X.city)} (${X.iata})`;
  const h = hubs[0];
  return `Onward connections: ${name(A)} has year-round nonstops to ${fmtInt(d(A, B))} airports abroad on its timetable and ${name(B)} to ${fmtInt(d(B, A))}${h ? `; nearby ${name(h.hub)} has ${fmtInt(d(h.hub, B))}` : ""}. Long flights from a hub fill partly with people changing planes onto its other flights (Delhi–Paris carries travellers going on to the Americas; Delhi–Nice has few to offer), so an end with fewer onward flights must fill the plane with people who start or end their trip there. The passenger estimate weighs both ends' networks abroad, learned from flown routes.`;
}

/** Any pair outside the US models: observed traffic where a source has it, otherwise the global
 * estimate with its tested range, plus what a minimal nonstop would need and Canada's travel counts. */
async function checkGlobal(D, A, B, dist) {
  let G;
  try { G = await loadGlobal(); } catch { return checkOutside(D, A, B, dist); }
  const e = estimate(G, A.i, B.i);
  if (!e) return checkOutside(D, A, B, dist);
  const round = (v) => (v >= 100000 ? Math.round(v / 10000) * 10000 : v >= 10000 ? Math.round(v / 1000) * 1000 : Math.round(v / 100) * 100);
  const planes = D.meta.aircraft.filter((a) => usable(a) >= dist).sort((x, y) => x.seats - y.seats);
  const turbo = [A, B].some((x) => RULES[x.i]?.turboprop_only);
  // one airline's special low-density ultra-long-haul cabins are not "the smallest plane" while a standard type reaches
  const std = planes.filter((a) => a.kind !== "ultra-long-haul");
  const small = turbo ? TURBOPROPS.filter((a) => usable(a) >= dist).sort((x, y) => x.seats - y.seats)[0] : (std[0] || planes[0]);
  const need = small ? 3 * 2 * 52 * small.seats * 0.8 : null;
  let html, work = "", scen = null, oddsTxt = null;  // work: the workings and sources, folded under the answer; scen: "Could it pay?" cases
  if (e.observed) {
    const o = e.observed;
    html = header(A, B, dist, badge("good", o.src === "BITRE" ? "Already flown (nonstop or one stop)" : "Already flown"));
    html += figures([[fmtInt(o.pax), `passengers in ${G.when(o.src, e.A.iata, e.B.iata)}, both directions`], [SRC_NAME[o.src] || o.src, "source"]]);
    html += `<p class="confidence">Observed, not estimated: ${esc(SRC_NAME[o.src] || o.src)} counts every passenger ${sharedFor(e.A, e.A, e.B) || sharedFor(e.B, e.A, e.B) ? "between these two cities (all of a city's airports together)" : "on this airport pair"}. ${o.pax < G.model.min_pax ? "Under 10,000 a year usually means occasional or charter flights rather than a regular route." : ""}</p>`;
    // BITRE names foreign ports by city: the figure covers the city's other airports too
    if (o.src === "BITRE") html += `<p class="small">Australia's BITRE counts passengers where they board and leave the plane, so this pair may be served by a flight that stops on the way (Istanbul–Melbourne stops in Singapore). It cannot be told from a nonstop in BITRE's passenger table.</p>`;
    if (o.src === "BITRE") {
      const m = (G.model.city_merged || {}).AU || {};
      const also = Object.entries(m).filter(([, to]) => to === A.i || to === B.i).map(([c]) => c);
      if (also.length) html += `<p class="small">Australia's BITRE counts each foreign city as one place, so this figure also includes ${esc(also.join(" and "))}, filed under ${esc(m[also[0]])}.</p>`;
    }
    html += `<p class="small">For comparison, the global model would put a regular nonstop here at about ${fmtInt(round(e.pax))} passengers a year.</p>`;
  } else {
    const per100 = e.exists * 100;
    const odds = oddsTxt = per100 >= 10 ? `about ${Math.round(per100)} in 100` : per100 >= 1 ? `about ${per100.toFixed(0)} in 100` : "fewer than 1 in 100";
    // The passenger figure assumes a nonstop runs, learned only from flown routes. For pairs unlike
    // any flown route (few comparable pairs have one) it is not reliable, so the verdict says so.
    const unlike = e.exists < UNLIKE;
    const sk = A.i < B.i ? `${A.i}-${B.i}` : `${B.i}-${A.i}`;
    const sch = G.sched.get(sk), lap = G.lapsed.get(sk), ann = G.announced?.get(sk);
    // another airport in either city already links the two (New York-Cape Town flies from Newark):
    // say that first, and don't headline what a "new" nonstop would earn
    const shared0 = sharedFor(e.A, e.A, e.B) || sharedFor(e.B, e.A, e.B);
    const nb = sch || shared0 ? null : servedNearby(G, e.A, e.B);
    // other airports within the nearby-hub ring that already fly it (same-city counted routes are nb above)
    const hubs = sch || ann || nb ? [] : nearbyHubs(G, e.A, e.B);
    // the country's long-haul gateways farther away (Frankfurt and Munich for Berlin-Delhi)
    // one end's gateways only: a list mixing both ends' countries reads as one country's (YVR-BOM)
    const gws0 = sch || ann || nb || hubs.length ? [] : gatewayHubs(G, e.A, e.B);
    const gws = gws0.filter((h) => h.end === gws0[0]?.end);
    const caps = await loadCapitals();
    const sc = gws.length ? await loadSecond() : null;
    const gwName = (h) => cityName(h.hub.iata, h.hub.city);
    const verdict = ann ? ["good", `Announced: ${ann.airline} from ${fmtMonth(ann.start)}`]
      : sch ? ["good", sch.seasonal ? "Seasonal flights scheduled" : "Flights scheduled"]
      : nb ? ["warn", `Cities already linked via ${nb.a}–${nb.b}`]
      : hubs.length ? ["warn", "Nearby airports already fly it"]
      : gws.length ? ["warn", `Second city to ${gwName(gws[0])}`]
      : !small ? ["bad", "Beyond airliner range"]
      : unlike ? ["warn", "Unlike routes flown today"]
      : need && e.lo >= need ? ["good", "Big enough for a regular nonstop"]
      : need && e.pax >= need ? ["warn", "Could fill a minimal nonstop"] : ["bad", "Probably too small for a nonstop"];
    html = header(A, B, dist, badge(verdict[0], verdict[1]));
    if (ann) html += `<div class="callout rule-note"><p><b>${esc(ann.airline)} has announced this nonstop</b>, ${esc(ann.note)}, starting ${esc(new Date(ann.start + "T12:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }))} (<a href="${esc(ann.src)}">announcement</a>). No source counts it until it flies; the figures below are the model's estimate for a regular nonstop.</p></div>`;
    if (nb) html += `<div class="callout rule-note"><p><b>No ${esc(A.i)}–${esc(B.i)} nonstop, but ${esc(nb.a)}–${esc(nb.b)} flies:</b> ${fmtInt(nb.pax)} passengers in ${G.when(nb.src, nb.a, nb.b)} (${esc(SRC_NAME[nb.src] || nb.src)}), between airports within 80 km of these two. A nonstop on this exact pair would mostly split that traffic, so it is not a new route between the two cities.</p></div>`;
    let ctx = "";  // nearby and gateway routes: after the money, so the answer comes first
    if (hubs.length) {
      const shown = hubs.slice(0, 3);
      const item = (h) => `${esc(cityName(h.hub.iata, h.hub.city))} ${esc(h.hub.iata)}–${esc(h.to)} (${fmtInt(Math.round(h.km / 10) * 10)} km from ${esc(h.end.iata)}; ${h.pax != null ? `${fmtInt(h.pax)} passengers in ${G.when(h.src, h.hub.iata, h.to)}, ${esc(SRC_NAME[h.src] || h.src)}` : "on airport timetables, no published count"})`;
      const ends = [...new Set(shown.map((h) => h.end.iata))];
      ctx += `<div class="callout rule-note"><p><b>Nearby airports already fly it:</b> ${shown.map(item).join("; ")}${hubs.length > 3 ? `, and ${hubs.length - 3} more` : ""}. Many ${ends.map(esc).join(" and ")} travellers already drive to ${shown.length > 1 ? "these airports" : "it"} or take a short flight to connect there, and ${shown.length > 1 ? "those flights" : "that flight"} also fill${shown.length > 1 ? "" : "s"} with people changing planes. A ${esc(A.i)}–${esc(B.i)} nonstop would mostly pull travellers away from ${shown.length > 1 ? "them" : "it"}, and must beat a one-stop trip via ${esc(shown[0].hub.iata)}.${G.model.features.includes("lnear_n_lo") ? " The estimate below already allows for nearby airports that fly the route, learned from flown routes." : ""}</p></div>`;
    }
    if (gws.length) {
      const shown = gws.slice(0, 3), X = shown[0].end, Y = shown[0].other;
      const item = (h) => `${esc(cityName(h.hub.iata, h.hub.city))} ${esc(h.hub.iata)}–${esc(h.to)} (${fmtInt(Math.round(h.km / 10) * 10)} km from ${esc(h.end.iata)}; ${h.pax != null ? `${fmtInt(h.pax)} passengers in ${G.when(h.src, h.hub.iata, h.to)}, ${esc(SRC_NAME[h.src] || h.src)}` : "on airport timetables, no published count"})`;
      ctx += `<div class="callout rule-note"><p><b>${esc(D.countryName[X.cc] || X.cc)}'s gateways already fly to ${esc(cityName(Y.iata, Y.city))}:</b> ${shown.map(item).join("; ")}${gws.length > 3 ? `, and ${gws.length - 3} more` : ""}. ${esc(cityName(X.iata, X.city))} travellers connect there today, after a short flight or a trip by road or rail, so a ${esc(A.i)}–${esc(B.i)} nonstop must win them with a shorter trip against bigger, more frequent flights.</p>${secondCityNote(G, D, sc, gws, `${odds} comparable pairs have a nonstop`)}</div>`;
    }
    const st = D.meta.effects.stimulation, grow = Math.exp(st.effect) - 1;
    const today = [e.pax, e.lo, e.hi].map((v) => round(travelToday(v, D.meta.effects)));
    html += figures(sch
      ? [[fmtInt(round(e.pax)), "passengers a year, estimated (no published count)"],
        [`${fmtInt(round(e.lo))}–${fmtInt(round(e.hi))}`, "likely range"],
        [sch.seasonal ? "Seasonal" : "Year-round", "on airport timetables"]]
      : [[fmtInt(round(e.pax)), "passengers a year if a regular nonstop ran"],
        [`${fmtInt(round(e.lo))}–${fmtInt(round(e.hi))}`, "likely range"],
        [`about ${fmtInt(today[0])}`, "travel it today with a connection (estimate)"],
        [odds, "comparable pairs with a nonstop"]]);
    // the answer to "would it pay?", up top: the calculator below has every line of the sum
    const pl = !sch && !nb && !ann && small ? headlinePL(D, small, dist, round(e.pax)) : null;
    const top = [...hubs, ...gws].filter((h) => h.pax != null).sort((x, y) => y.pax - x.pax)[0];  // busiest counted nearby or gateway route
    if (pl) {
      const yr = pl.r.profitFl * pl.r.flights, M = (v) => (Math.abs(v) >= 1e6 ? `$${(Math.abs(v) / 1e6).toFixed(1)} million` : `$${fmtInt(Math.round(Math.abs(v) / 1000) * 1000)}`);
      const lose = yr < 0;
      html += `<div class="callout pl ${lose ? "pl-loss" : "pl-gain"}"><p><b>${lose ? `Would lose about ${M(yr)} a year` : `Could make about ${M(yr)} a year`}</b> (${lose ? "−" : "+"}$${fmtInt(Math.round(Math.abs(pl.r.profitFl) / 100) * 100)} a flight), flying the ${esc(pl.plane.type)} ${pl.weekly} round trips a week.</p>
        <ul class="facts">
          <li>It would carry about ${fmtInt(round(pl.r.paxYr))} of the ${fmtInt(round(e.pax))} travellers a year, filling ${fmtPct(pl.r.lfEff)} of its ${fmtInt(pl.r.seats)} seats (about ${fmtInt(pl.r.paxFl)} a flight)${pl.weekly === 3 && pl.r.lfEff < 0.8 ? ", even on the thinnest year-round schedule (3 a week)" : ""}.</li>
          <li>Each flight costs about $${fmtInt(Math.round(pl.r.costFl / 100) * 100)} (${pl.r.hrs.toFixed(1)} hours in the air) and earns about $${fmtInt(Math.round(pl.r.revFl / 100) * 100)} at a $${fmtInt(pl.fare)} average one-way fare.</li>
          <li>${lose ? `To break even it would need a $${fmtInt(Math.round(pl.beFare / 10) * 10)} fare, or ${pl.needPax ? `${fmtPct(pl.needPax / pl.r.seatsYr)} of seats filled at this fare (about ${fmtInt(round(pl.needPax))} travellers a year)` : "more passengers than the plane can carry on this schedule"}.` : (() => { const lo = headlinePL(D, small, dist, round(e.lo)); if (!lo) return ""; const v = lo.r.profitFl * lo.r.flights;
            return `At the low end of the range (${fmtInt(round(e.lo))} travellers) it would ${v >= 0 ? `still make about ${M(v)}` : `lose about ${M(v)}`} a year.`; })()}</li>
          ${top ? `<li>It would compete with ${esc(top.hub.iata)}–${esc(top.to)}, which carries ${fmtInt(top.pax)} passengers a year from a bigger network, so it can fly bigger planes more often at lower cost per seat.</li>` : ""}
        </ul>
        <p class="small">US airlines' measured costs and their average fare at this trip length (Form 41, ${esc(String(D.meta.global?.econ?.year ?? ""))}), smallest plane that reaches, schedule sized to the estimate (3 to 14 round trips a week). ${unlike ? "Few pairs like this one have a nonstop, so the traveller figure is an upper bound and the real result is likely worse. " : ""}Change any of it in "What would make it pay?" below.</p></div>`;
    }
    if (pl) { scen = pathsToProfit(D, dist, e, pl, turbo ? TURBOPROPS : null)?.cases || null; html += pathsBlock(D, dist, e, pl, round, turbo ? TURBOPROPS : null); }
    html += ctx;
    if (!sch && !nb && !ann) html += changeBlock(G, e.A, e.B, e, gws, caps, small, need, dist);
    const seen = sch || lap ? null : coveringSource(G, e.A, e.B);
    const schedDate = G.schedRead ? fmtMonth(G.schedRead) : "recently";
    if (sch) html += `<p class="confidence"><b>Flown now${sch.seasonal ? ", in season" : ""}.</b> The Wikipedia pages for these airports list ${sch.seasonal ? "seasonal" : ""} flights between them (read ${esc(schedDate)}; crowd-edited timetables, not a passenger count). These are almost always nonstop, but the tables also list some flights that stop on the way under one flight number. ${lap ? `${esc(SRC_NAME[lap.src] || lap.src)} last counted ${fmtInt(lap.pax)} passengers on it in ${lap.year} and published no figure since.` : `No published source counts passengers on this pair in ${G.latest}.`} The first two figures are the model's estimate for a regular year-round nonstop${sch.seasonal ? ", so a seasonal service carries fewer" : ""}.</p>`;
    else if (lap) html += `<p class="confidence"><b>Counted before, not now.</b> ${esc(SRC_NAME[lap.src] || lap.src)} counted ${fmtInt(lap.pax)} passengers on this pair in ${lap.year} and publishes no figure for ${G.when(lap.src)}. ${[e.A.cc, e.B.cc].includes("RU") && [e.A.cc, e.B.cc].some((c) => c !== "RU") ? "Most flights between Russia and Europe, the US and Canada stopped in 2022 under the airspace bans after the invasion of Ukraine." : "The route may have stopped, or the source may have left it out."} The first two figures are what a regular nonstop would carry.</p>`;
    const shared = shared0;
    if ((seen || sch) && shared) html += `<p class="confidence"><b>Not counted separately.</b> ${esc(shared.note)}; check the pair with ${esc(shared.with)} for the published figure. The first two figures are what a regular nonstop would carry.</p>`;
    else if (seen && seen.both) html += `<p class="confidence"><b>No regular nonstop in ${G.when("ESTAT")}.</b> Both airports report their routes to Eurostat (its newest route figures), which shows none between them (or fewer than 1,000 passengers in the year), and neither airport's Wikipedia page lists a nonstop. The first two figures are what a regular nonstop would carry.</p>`;
    else if (seen) html += `<p class="confidence"><b>No regular nonstop in ${G.when(CC_SRC[seen.cc], e.A.iata, e.B.iata)}.</b> ${esc(seen.name)} counts passengers on every route to and from ${esc(D.countryName[seen.cc] || seen.cc)} and shows none on this pair (or fewer than 1,000 in the year). The first two figures are what a regular nonstop would carry.</p>`;
    const ioCc = (G.model.intl_only || []).includes(e.A.cc) && e.A.cc === e.B.cc ? e.A.cc : null;
    const why = sch ? "Estimated:" : ioCc ? `Estimated: ${esc(D.countryName[ioCc] || ioCc)} publishes passengers on its international routes only${ioCc === "NO" ? " (Eurostat marks its domestic routes confidential)" : ""}, so a nonstop may already fly.`
      : `Estimated: no published source counts passengers on this pair, and neither airport's Wikipedia timetable lists a nonstop between them (read ${esc(schedDate)}). Those timetables are crowd-edited, so check the airlines before relying on it.`;
    html += `<p class="confidence">${seen ? "How the estimate works:" : why} Learned from ${fmtInt(G.acc.training_routes)} routes flown in ${G.latest} in the US, UK, Europe, Brazil, Australia, India and Taiwan (population near each airport, income, airport size, distance, how many reporting countries each airport already reaches, and how many are within its reach${G.model.features.includes("ldeg_lo") ? ", and how many year-round nonstops abroad each end has on its timetable, for travellers changing planes" : ""}). The likely range is set so that, on regions the model never saw, 8 in 10 real routes fell inside it. Passengers are both directions, including people connecting onward.</p>`;
    const notes = [];
    if (!sch) notes.push(`Travel today: without a nonstop, people still make this trip by changing planes. A first nonstop grows travel between two airports by about ${fmtPct(grow)} (${fmtPct(Math.exp(st.lo) - 1)}–${fmtPct(Math.exp(st.hi) - 1)}, measured on ${fmtInt(st.n_treated)} US airport pairs that gained one), so about ${fmtInt(today[0])} a year (${fmtInt(today[1])}–${fmtInt(today[2])}) likely travel it today. This is the nonstop figure with that growth taken out, not a count: no free source counts connecting trips between these airports, and the ${fmtPct(grow)} comes from US routes.${unlike ? " Few pairs like this one have a nonstop, so this is an upper bound too." : ""}${nb ? ` Some of these travellers already fly ${nb.a}–${nb.b} nearby.` : ""}`);
    const onward = onwardNote(G, e.A, e.B, hubs);
    if (onward && !sch) notes.push(onward);
    if (e.remote && !sch) notes.push(`Neither airport's country publishes route statistics, so the "comparable pairs" figure is corrected upward by how far the model fell short when whole regions were hidden from it (Asia, Africa, Latin America and Oceania together). For the most isolated places it may still be low.`);
    if (unlike) notes.push(`Fewer than ${UNLIKE * 100} in 100 pairs like this one (similar size, income and distance) have a regular nonstop, so few real routes resemble it. The passenger figure is what such a route would carry if it behaved like flown routes; treat it as an upper-bound sketch, not a forecast.`);
    if (small && need) {
      const vs = e.pax >= need ? "above" : "below";
      notes.push(`The smallest plane that can fly ${fmtMi(dist)} within its usable range is the ${small.type} (${fmtInt(small.seats)} seats). A minimal year-round schedule, 3 round trips a week with 80% of seats filled, needs about ${fmtInt(round(need))} passengers a year. The estimate is ${vs} that${e.lo >= need ? ", even at the low end of the range" : e.hi < need ? ", even at the high end of the range" : ""}.`);
    }
    const thru = G.through.get(A.i < B.i ? `${A.i}-${B.i}` : `${B.i}-${A.i}`);
    const thruSrc = SRC_NAME[G.throughSrc.get(A.i < B.i ? `${A.i}-${B.i}` : `${B.i}-${A.i}`)] || "A published source";
    if (thru) notes.push(`Demand already exists: ${thruSrc} counted ${fmtInt(thru)} passengers in ${G.when(G.throughSrc.get(A.i < B.i ? `${A.i}-${B.i}` : `${B.i}-${A.i}`) || "BITRE")} who boarded at one of these airports and left the plane at the other, on flights that stop on the way (no nonstop flown in that period is this long). That is the market a nonstop would first win.`);
    if (notes.length) work += `<h3>Notes on the estimate</h3><ul class="facts">${notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`;
  }
  const hoursFor = (d) => D.meta.airtime.c + D.meta.airtime.k * d;
  if (!planes.length) {
    const far = D.meta.aircraft.reduce((m, a) => (usable(a) > usable(m) ? a : m));
    html += `<div class="callout rule-note"><p>No airliner can fly ${esc(A.i)}–${esc(B.i)} nonstop. The longest reach of any aircraft is the ${esc(far.type)}: ${fmtMi(usable(far))}${far.usable ? ", its planned longest route" : " after a 10% reserve"}. This pair is ${fmtMi(dist - usable(far))} beyond that. A nonstop would need a plane that does not exist yet, or a lighter load than any airline has planned.</p></div>`;
  }
  if (!e.observed) {
    const reach = Math.max(...D.meta.aircraft.map(usable));
    // the nearby airports that already fly the route are the natural place to change planes (Ottawa-Delhi
    // via Montreal or Toronto): list those first, then the best-evidenced others
    const near = new Set(nearbyHubs(G, e.A, e.B).map((h) => h.hub.iata));
    const opts = oneStop(G, A.i, B.i, reach, hoursFor, 30)
      .sort((x, y) => (near.has(y.hub.iata) && y.score === 1) - (near.has(x.hub.iata) && x.score === 1)).slice(0, 4);
    if (opts.length) {
      const leg = (l) => `${esc(l.from)}–${esc(l.to)} ${fmtMi(l.dist)} (${l.observed != null ? `flown: ${fmtInt(l.observed)} passengers a year` : l.sched ? "on airport timetables" : `${l.p >= 0.1 ? Math.round(l.p * 100) : l.p >= 0.01 ? (l.p * 100).toFixed(0) : "under 1"} in 100 comparable pairs have a nonstop`})`;
      work += `<h3>Ways to make the trip with one stop</h3><ul class="facts">${opts.map((o) => `<li><b>Via ${esc(o.hub.iata)}</b> (${esc(cityName(o.hub.iata, o.hub.city || o.hub.name))}): ${leg(o.legs[0])}, then ${leg(o.legs[1])}. About ${o.hours.toFixed(0)} hours in the air, ${fmtPct(o.dist / dist - 1)} longer than the straight line.</li>`).join("")}</ul>
        <p class="small">Hubs where both legs are within an airliner's reach and the detour is under 40%, best-evidenced first, then the busiest connection. "Flown" means a source counts passengers on that leg, "on airport timetables" that it is scheduled with no published count; other legs show how often comparable pairs have a nonstop. Timetables come from crowd-edited airport pages and give no connection times, so check that the flights actually connect.</p>`;
    }
  }
  if (dist >= 8000) html += ultraBlock(D, dist, planes, hoursFor, G, A, B);
  html += compareBlock(D, dist, e.observed?.pax ?? e.pax, [A, B].some((x) => RULES[x.i]?.turboprop_only) ? TURBOPROPS : null);
  html += econPanel(D, { dist, planes: D.meta.aircraft, a: A.i, b: B.i, from: place(A), to: place(B), scenarios: scen,
    window: `traffic ${G.latest}; costs and fares Form 41 ${D.meta.global?.econ?.year ?? ""}`,
    estimate: e.observed ? { observed: e.observed.pax } : { pax: round(e.pax), lo: round(e.lo), hi: round(e.hi), today: round(travelToday(e.pax, D.meta.effects)), odds: oddsTxt },
    demand: { through: G.through.get(A.i < B.i ? `${A.i}-${B.i}` : `${B.i}-${A.i}`) ?? null, observed: e.observed?.pax ?? null, central: e.observed ? null : round(e.pax), lo: e.observed ? null : round(e.lo), hi: e.observed ? null : round(e.hi) } });
  work += canadaTravelBlock(D, G, A, B);
  if (A.co === "CA" || B.co === "CA") work += canadaSectorBlock(D, A, B);
  work += aircraftBlock(D, dist, A, B);
  work += `<p class="small">Sources: traffic for ${G.latest} (US ${esc(G.when("T100"))}, UK ${esc(G.when("CAA"))}, Brazil ${esc(G.when("ANAC"))}, Australia ${esc(G.when("BITRE"))}, India international ${esc(G.when("DGCA"))} and domestic ${esc(G.when("DGCA", "DEL", "BOM"))}, Taiwan ${esc(G.when("TWCAA"))}, Eurostat ${esc(G.when("ESTAT"))}, its newest route figures) from US DOT T-100, UK CAA airport data (Tables 12.1 and 12.2), Brazil ANAC open data${G.sources?.includes("BITRE") ? ", Australia BITRE" : ""}, India DGCA, Taiwan CAA and Eurostat (avia_par); scheduled nonstops from the destination tables of English Wikipedia's airport pages (CC BY-SA 4.0)${G.schedRead ? `, read ${esc(fmtMonth(G.schedRead))}` : ""}; population within 100 km from GeoNames; GDP per person from the World Bank${[e.A, e.B].some((x) => x.cc === "TW") ? " (Taiwan from the Maddison Project, scaled to World Bank dollars)" : ""}; airport sizes from Wikidata where published.</p>`;
  html += `<details class="workings"><summary>Workings and sources</summary>${work}</details>`;
  return html;
}

/** Who could make this route pay: the same route, travellers and plane choice at each airline's own
 * published costs and fares (the India and Europe pages' levels), and at US airlines'. Short and medium
 * routes only: budget airlines don't fly beyond US transcontinental length. */
const LEVEL_CC = { IndiGo: "IN", easyJet: "GB", Ryanair: "IE", "Wizz Air": "HU" };
function compareBlock(D, dist, pax, planes) {
  const L = D.meta.global?.econ?.market_levels || [];
  if (!L.length || !(pax > 0) || dist > 2500 || dist < 100) return "";
  // each airline flies its own country's legal path (IndiGo cannot cross Pakistan)
  const own = (cc) => (AIR && AIRS ? legalPath(AIRS, cc, { ...AIR.A, cc: AIR.A.co }, { ...AIR.B, cc: AIR.B.co }) : null);
  const plan = (cc, lvl) => { const s = own(cc); if (s?.blocked) return { blocked: s }; return { p: bestSchedule(D, s ? s.mi : dist, pax, { ...(lvl || {}), planes }), s }; };
  const rows = L.filter((l) => l.name !== "IndiGo, all costs").map((l) => ({ name: l.name.replace(", before currency losses", ""), ...plan(LEVEL_CC[l.name.split(",")[0]], { ...l, ...levelFactors(D, l) }) }));
  rows.push({ name: "US airlines", ...plan("US") });
  const cant = rows.filter((r) => r.blocked);
  const ok = rows.filter((r) => r.p).sort((a, b) => b.p.yr - a.p.yr);
  if (!ok.length) return "";
  const top = ok[0];
  const money = (v) => `${v < 0 ? "−" : ""}${fmtMoney(Math.abs(v))}`;
  return `<h3>Who could make it pay</h3>
    <p>${top.p.yr > 0 ? `At ${esc(top.name)}${/s$/.test(top.name) ? "'" : "'s"} costs and fares this route would earn about <b>${money(top.p.yr)}</b> a year` : `It would lose money at every airline's costs and fares; least at ${esc(top.name)}${/s$/.test(top.name) ? "'" : "'s"}, about <b>${money(top.p.yr)}</b> a year`}, flying ${fmtInt(roundPax(pax))} travellers a year.</p>
    <table class="compare"><thead><tr><th>Costs and fares of</th><th>Plane</th><th class="num">Round trips a week</th><th class="num">Profit a year</th><th class="num">Margin</th></tr></thead><tbody>
    ${ok.map((r) => `<tr><td>${esc(r.name)}${r.s?.avoid?.length ? `<span class="rt-sub">flies ${fmtMi(roundMi(r.s.mi))} around closed airspace</span>` : ""}</td><td>${esc(r.p.a.type)}</td><td class="num">${fmtInt(r.p.weekly)}</td><td class="num ${r.p.yr < 0 ? "neg" : ""}">${money(r.p.yr)}</td><td class="num">${fmtPct(r.p.margin)}</td></tr>`).join("")}
    ${cant.map((r) => `<tr><td>${esc(r.name)}</td><td colspan="4" class="small">Cannot fly it: ${r.blocked.shut && ruleById(AIRS, r.blocked.shut) ? esc(ruleById(AIRS, r.blocked.shut).name) : "the way around closed airspace would more than double the trip"}</td></tr>`).join("")}
    </tbody></table>
    <p class="small">Each row: the plane and schedule that make the most money at that airline's published cost per seat-km (split into per passenger, per km, per hour and per seat as its accounts report), its fares relative to US airlines' at this trip length and its own share of seats filled; US airlines at their measured costs and fares, 80% full. Estimates, not any airline's real result.</p>`;
}

/** Why an ultra-long nonstop can pay: the numbers behind it, from the same cost sums as the panel. */
function ultraBlock(D, dist, planes, hoursFor, G, A, B) {
  const sun = D.meta.aircraft.find((a) => a.cabins?.F);
  const std = D.meta.aircraft.find((a) => a.type === "Airbus A350-1000");
  if (!sun || !std) return "";
  const x = { dist, weekly: 7, lf: 0.8, demand: null, ulrExtra: 0.1 };
  const rs = compute(D, { ...x, seats: sun.seats, cabins: sun.cabins, hull: sun.hull_seats });
  const rd = compute(D, { ...x, seats: std.seats });
  const est = fareEstimate(D, dist);
  const re = est ? compute(D, { ...x, seats: sun.seats, cabins: sun.cabins, hull: sun.hull_seats, fareY: Math.round(est.econ / 10) * 10 }) : null;
  const prem = sun.seats - (sun.cabins.Y || 0);
  const canSun = usable(sun) >= dist, canStd = usable(std) >= dist;
  const hrs = hoursFor(dist);
  const reach = Math.max(...D.meta.aircraft.map(usable));
  const best = oneStop(G, A.i, B.i, reach, hoursFor, 1)[0];
  const saved = best ? best.hours + 2 - hrs : null;
  return `<h3>How an ultra-long nonstop can pay</h3><ul class="facts">
    <li><b>Fewer seats, more fuel.</b> A standard ${esc(std.type)} (${std.seats} seats) ${canStd ? "can" : "cannot"} fly ${fmtMi(dist)}. Qantas' Sunrise version gives up ${std.seats - sun.seats} seats for an extra fuel tank: ${sun.seats} seats, ${canSun ? "enough range for this pair" : "and still not enough range for this pair"}.</li>
    <li><b>So each seat costs more.</b> On the same sums as the panel below, a seat costs about ${fmtMoney(Math.round(rs.costFl / rs.seats))} one way on the Sunrise jet against ${fmtMoney(Math.round(rd.costFl / rd.seats))} if a ${std.seats}-seat plane could fly it (${fmtPct(rs.costFl / rs.seats / (rd.costFl / rd.seats) - 1)} more).</li>
    <li><b>Premium cabins carry it.</b> ${prem} of ${sun.seats} seats (${fmtPct(prem / sun.seats)}) are First, Business or Premium Economy. If those sell at the multiples of economy in the panel, economy breaks even at about ${fmtMoney(Math.round(rs.beY))} one way with 80% of seats filled; the average fare per passenger is ${fmtMoney(Math.round(rs.avgFare))}.${est ? ` US airlines' fares at this length suggest economy around ${fmtMoney(Math.round(est.econ / 10) * 10)}, which would mean a result of about ${fmtMoney(re.revYr - re.costYr)} a year with daily flights: an estimate, not a forecast.` : ""}</li>
    ${saved != null && saved > 0 ? `<li><b>Time is what is sold.</b> About ${hrs.toFixed(0)} hours nonstop against about ${(best.hours + 2).toFixed(0)} with the best one-stop routing found (via ${esc(best.hub.iata)}, counting 2 hours to connect): roughly ${saved.toFixed(0)} hours saved, which business travellers pay for.</li>` : ""}
    <li><b>The test for any future route</b>: enough travellers willing to pay those premium fares, every day. Change the fares, seats filled and fuel extra in the panel to see where it stops paying.</li></ul>`;
}

/** Travellers between a Canadian airport and the other airport's country (Statistics Canada). */
function canadaTravelBlock(D, G, A, B) {
  const ca = A.co === "CA" ? A : B.co === "CA" ? B : null;
  if (!ca || (A.co === "CA" && B.co === "CA")) return "";
  const fx = ca === A ? B : A;
  const rec = G.ca.airports[ca.i]?.[fx.co];
  if (!rec) return "";
  const [vis, cdn] = rec;
  const country = D.countryName[fx.co] || fx.co;
  if (!vis && !cdn) return `<p class="small">Statistics Canada recorded no ${esc(country)} residents arriving by air at ${esc(ca.i)} in the ${esc(G.ca.visitors_period)}.</p>`;
  const total = vis + (cdn || 0);
  return `<h3>Travel between ${esc(ca.i)} and ${esc(country)}</h3>
    <ul class="facts"><li>${fmtInt(vis)} residents of ${esc(country)} arrived in Canada by air at ${esc(ca.i)} in the ${esc(G.ca.visitors_period)}, direct or via the US (Statistics Canada 24-10-0055).</li>
    ${cdn != null ? `<li>About ${fmtInt(Math.round(cdn / 100) * 100)} trips to ${esc(country)} by Canadians who use ${esc(ca.i)}: Canada's ${esc(country)} trips over the last four published quarters (24-10-0081), shared out by ${esc(ca.i)}'s share of ${esc(country)}'s visitors. This share is an assumption, not a count.</li>` : ""}
    <li>Together about ${fmtInt(Math.round(total * 2 / 1000) * 1000)} one-way passenger trips a year between ${esc(ca.i)} and all of ${esc(country)} (each visit counted out and back), on every routing, not just ${esc(fx.i)}.</li></ul>`;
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

/** Outside the US airline model: the likeliest nonstops from one airport that no published 2024
 * data shows flying, from the global model. Where neither country publishes route data the pair
 * may already fly, and the list says so. */
export async function exploreGlobal(D, apt) {
  const G = await loadGlobal();
  const A = G.apt.get(apt.i);
  if (!A) return [];
  const reach = Math.max(...D.meta.aircraft.map(usable));
  D.obsYear = G.obsYear;
  D.latest = G.latest;
  const io = G.model.intl_only || ["AU", "TW"];
  const cov = new Set(G.model.covered.filter((c) => !io.includes(c)));
  // only airports with evidence of flights in the year: counted by a source, or (where no
  // source sees them) a route to a reporting country or a published passenger total
  const flying = (X) => G.active.has(X.iata) || (!cov.has(X.cc) && (X.conn >= 1 || X.wd >= 1e6));
  const out = [];
  const nearA = nearActive(G, A);
  for (const B of G.apt.values()) {
    if (B.iata === A.iata || sharedFor(B, A, B) || sharedFor(A, A, B) || !(B.large || B.conn >= 1) || !flying(B)) continue;
    const d = distMi(A, B);
    if (d < 150 || d > reach) continue;
    const e = estimate(G, A.iata, B.iata);
    if (!e || e.observed) continue;
    // a neighbouring airport already links the two cities: not a gap
    if (nearA.length && servedNearby(G, A, B)) continue;
    const other = D.apt.get(B.iata);
    if (!other) continue;
    // only pairs a source would count if they flew: elsewhere "no flights" is unknown, not a gap
    if (!coveringSource(G, A, B)) continue;
    out.push({ other: B.iata, apt: other, pax: e.pax, p: e.exists, dist: d, seen: true, score: e.pax * e.exists });
  }
  out.sort((x, y) => y.score - x.score || (x.other < y.other ? -1 : 1));
  return out.slice(0, 10);
}

export const roundPax = (v) => (v >= 100000 ? Math.round(v / 10000) * 10000 : Math.round(v / 1000) * 1000);
export const oddsText = (p) => (p >= 0.995 ? "99+ in 100" : p >= 0.01 ? `${Math.round(p * 100)} in 100` : "under 1 in 100");

export function exploreGlobalHtml(D, apt, recs) {
  const place = [apt.c, D.countryName[apt.co]].filter(Boolean).join(", ");
  if (!recs.length) return `<div class="route-name">${esc(apt.i)}</div><p>No likely new nonstop from ${esc(apt.i)} was found within an airliner's reach.</p>`;
  return `<div class="route-name">Likeliest new nonstops from ${esc(apt.i)}</div>
    <div class="route-sub">${esc(place)} · pairs a published source covers, with no flights in ${esc(D.latest)}</div>
    <table class="carrier-table"><thead><tr><th>Route</th><th class="n">Passengers a year</th><th class="n">Comparable pairs with a nonstop</th></tr></thead><tbody>
    ${recs.map((r) => `<tr><td><b>${esc(apt.i)}–${esc(r.other)}</b><br><span class="small">${esc([r.apt.c, D.countryName[r.apt.co]].filter(Boolean).join(", "))} · ${fmtMi(r.dist)}</span></td><td class="n">${fmtInt(roundPax(r.pax))}</td><td class="n">${oddsText(r.p)}</td></tr>`).join("")}
    </tbody></table><p class="small">Estimated by the global model: passengers a regular nonstop would carry, ranked by that figure times how often comparable pairs have one. Each pair has one end in a country whose statistics list every route (the US, UK, Europe, India, Brazil, or Australia and Taiwan internationally), and those statistics show no regular flights in their latest 12 months (Eurostat: 2024, its newest route figures). Pairs no source covers are left out, because they may already fly. Check any pair with the form for the full verdict.</p>`;
}

export function exploreGlobalTip(D, apt) {
  return (e, r) => {
    if (!e) return hideTip();
    showTip(e, `<b>${esc(apt.i)}–${esc(r.other)}</b><br>${esc(r.apt.c || r.apt.n)}<br>about ${fmtInt(roundPax(r.pax))} passengers a year if a nonstop ran<br>${oddsText(r.p)} comparable pairs have a nonstop`);
  };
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

/** The headline figures of a route check, for the landing page's worked example: the same estimate,
 * plane choice, profit sum and "who could make it pay" ranking as checkGlobal and compareBlock. */
export async function routeSummary(D, A, B) {
  const G = await loadGlobal();
  const e = estimate(G, A.i, B.i);
  if (!e) return null;
  const dist = haversine(A, B);
  const round = (v) => (v >= 100000 ? Math.round(v / 10000) * 10000 : v >= 10000 ? Math.round(v / 1000) * 1000 : Math.round(v / 100) * 100);
  const planes = D.meta.aircraft.filter((a) => usable(a) >= dist).sort((x, y) => x.seats - y.seats);
  const small = planes.filter((a) => a.kind !== "ultra-long-haul")[0] || planes[0];
  const pax = e.observed?.pax ?? e.pax;
  const pl = small ? headlinePL(D, small, dist, round(pax)) : null;
  const L = (D.meta.global?.econ?.market_levels || []).filter((l) => l.name !== "IndiGo, all costs");
  const plans = L.map((l) => ({ name: l.name.replace(", before currency losses", ""), p: bestPlan(D, dist, pax, { ...l, ...levelFactors(D, l) }) }));
  plans.push({ name: "US airlines", p: bestPlan(D, dist, pax) });
  const ok = plans.filter((r) => r.p).sort((a, b) => b.p.yr - a.p.yr);
  return {
    dist, observed: !!e.observed, pax: round(pax), n: ok.length, lo: round(e.lo), hi: round(e.hi), exists: e.exists, plane: small,
    pl: pl && { weekly: pl.weekly, fare: pl.fare, beFare: pl.beFare, yr: pl.r.profitFl * pl.r.flights, lf: pl.r.lfEff },
    best: dist <= 2500 && dist >= 100 && ok.length ? { name: ok[0].name, yr: ok[0].p.yr, plane: ok[0].p.a.type, weekly: ok[0].p.weekly } : null,
  };
}
