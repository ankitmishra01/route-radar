// "Download the workings": one route's economics as an Excel workbook whose results are
// live formulas over input cells, so a reader can change the fare, schedule, aircraft or
// cost rates and see why the route works or does not. Mirrors costs.py / util.js routeCost.
import { MONTHS } from "./util.js";

let loading = null;
function loadXlsx() {
  if (window.XLSX) return Promise.resolve(window.XLSX);
  loading ??= new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = "vendor/xlsx.full.min.js";  // SheetJS CE 0.20.3, Apache-2.0, served from this site
    s.onload = () => ok(window.XLSX);
    s.onerror = () => fail(new Error("could not load the spreadsheet library"));
    document.head.appendChild(s);
  });
  return loading;
}

/**
 * w = { airline, a, b, from, to, kind: "flown" | "new", window, base: {
 *   pax, fare, rtYear, seatsPerDep, hoursPerDep, cph, indSeat, indPax, indAsm, dist, subsidy, beyond },
 *   months: [{pax, seats, lf, margin}] | null, notes: [string] }
 */
export async function downloadWorkbook(w) {
  const X = await loadXlsx();
  const b = w.base;
  // Route sheet: rows are [label, value or {f}, unit/note]. Inputs first (column B), then results.
  const rows = [];
  const at = {};  // name -> cell address
  const put = (key, label, val, note = "") => {
    rows.push([label, val, note]);
    if (key) at[key] = `B${rows.length}`;
  };
  const f = (s) => ({ f: s.replace(/\{(\w+)\}/g, (_, k) => at[k]) });

  put(null, `${w.airline}, ${w.a}–${w.b} (${w.from} to ${w.to})`, "", "");
  put(null, w.kind === "flown" ? `Flown today. Data window: ${w.window}.` : `Not flown by ${w.airline} today: Route Radar's estimate if it launched. Data window: ${w.window}.`, "", "");
  put(null, "Change any value in the INPUTS block (column B). Every result below is a formula, so it updates.", "", "");
  put(null, "", "", "");
  put(null, "INPUTS", "", "");
  put("basePax", "Passengers a year at the base fare", Math.round(b.pax), w.kind === "flown" ? "BTS T-100, both directions" : "Route Radar demand model");
  put("baseFare", "Base average one-way fare ($)", round2(b.fare), "all-in revenue per passenger (fare, bag and seat fees), calibrated to Form 41");
  put("fare", "Fare to test ($)  << change me", round2(b.fare), "");
  put("elast", "Price elasticity of demand", -1.2, "passengers change by this x the % fare change; studies find about -0.7 to -1.5");
  put("rt", "Round trips a year  << change me", round1(b.rtYear), `${round1(b.rtYear / 52)} a week`);
  put("spd", "Seats per departure  << change me", round1(b.seatsPerDep), "aircraft size");
  put("dist", "Distance (miles)", Math.round(b.dist), "");
  put("hrs", "Airborne hours per flight", round2(b.hoursPerDep), w.kind === "flown" ? "BTS T-100 airborne time" : "fitted on all US domestic flights by distance");
  put("cph", "Direct cost per airborne hour ($)", Math.round(b.cph), "fuel, crew, maintenance, aircraft ownership: Form 41 Schedule P-5.2");
  put("indSeat", "Overhead per seat flown ($)", round2(b.indSeat), "landing fees, ground handling (scale with aircraft size): airline's own P-1.2 lines");
  put("indPax", "Overhead per passenger ($)", round2(b.indPax), "passenger service, sales: P-1.2");
  put("indAsm", "Overhead per seat-mile ($)", round4(b.indAsm), "general and administrative: P-1.2");
  put("sub", "Government subsidy a year ($)", Math.round(b.subsidy || 0), "DOT Essential Air Service contract, if any");
  put("bey", "Connecting revenue fed to other flights ($)", Math.round(b.beyond || 0), "fares connecting passengers pay for their other flights (not in this route's revenue)");
  put(null, "", "", "");
  put(null, "RESULTS (formulas)", "", "");
  put("seats", "Seats a year", f("{rt}*2*{spd}"));
  put("pax", "Passengers a year at the tested fare", f("MIN({seats},{basePax}*({fare}/{baseFare})^{elast})"), "capped at seats flown");
  put("lf", "Seats filled", f("{pax}/{seats}"), "");
  put("rev", "Revenue a year ($)", f("{pax}*{fare}"));
  put("cDir", "Direct flying cost ($)", f("{rt}*2*{hrs}*{cph}"));
  put("cDep", "Overhead: seats flown ($)", f("{seats}*{indSeat}"));
  put("cPax", "Overhead: passengers ($)", f("{pax}*{indPax}"));
  put("cAsm", "Overhead: seat-miles ($)", f("{seats}*{dist}*{indAsm}"));
  put("cost", "Operating cost a year ($)", f("{cDir}+{cDep}+{cPax}+{cAsm}"));
  put("margin", "Operating margin a year ($)", f("{rev}-{cost}"));
  put("mpct", "Operating margin (% of revenue)", f("IF({rev}>0,{margin}/{rev},0)"));
  put("mSub", "Margin after subsidy ($)", f("{margin}+{sub}"));
  put("cps", "Cost per seat, one way ($)", f("{cost}/{seats}"));
  put("beLf", "Break-even: share of seats that must sell", f("({cost}-{cPax})/{seats}/({fare}-{indPax})"), "above 100% = cannot break even at this fare");
  put("beFare", "Break-even fare at the tested load ($)", f("{cost}/{pax}"));
  put("verdict", "Verdict", f(`IF({margin}>=0,"Makes money at these inputs",IF({mSub}>=0,"Loses money; the subsidy covers it",IF({bey}>-{margin},"Loses money, but feeds more connecting revenue than it loses","Loses money: raise the fare, fly fewer or smaller flights, or cut")))`));
  put(null, "", "", "");
  for (const n of w.notes || []) put(null, n, "", "");

  // fill cached values so previews (and Numbers/Google Sheets before recalculation) show numbers
  const v = calc(b);
  for (const [k, addr] of Object.entries(at)) {
    const r = rows[+addr.slice(1) - 1];
    if (r[1] && typeof r[1] === "object" && k in v) r[1].v = v[k];
  }
  const ws = X.utils.aoa_to_sheet([]);
  rows.forEach((r, i) => {
    r.forEach((c, j) => {
      const addr = X.utils.encode_cell({ r: i, c: j });
      if (c && typeof c === "object") ws[addr] = { t: typeof c.v === "string" ? "s" : "n", f: c.f, v: c.v ?? 0 };
      else if (c !== "" && c != null) ws[addr] = { t: typeof c === "number" ? "n" : "s", v: c };
    });
  });
  ws["!ref"] = X.utils.encode_range({ s: { r: 0, c: 0 }, e: { r: rows.length - 1, c: 2 } });
  ws["!cols"] = [{ wch: 46 }, { wch: 18 }, { wch: 70 }];
  for (const k of ["fare", "baseFare", "rev", "cDir", "cDep", "cPax", "cAsm", "cost", "margin", "mSub", "cps", "beFare", "cph", "indSeat", "indPax", "sub", "bey"])
    if (ws[at[k]]) ws[at[k]].z = "$#,##0";
  for (const k of ["lf", "mpct", "beLf"]) if (ws[at[k]]) ws[at[k]].z = "0.0%";
  for (const k of ["seats", "pax", "basePax", "rt"]) if (ws[at[k]]) ws[at[k]].z = "#,##0";

  const wb = X.utils.book_new();
  X.utils.book_append_sheet(wb, ws, "Route");
  if (w.months) {
    const mrows = [["Month", "Passengers", "Seats", "Seats filled", "Estimated margin ($)"]];
    w.months.forEach((m, i) => mrows.push([MONTHS[i], Math.round(m.pax || 0), Math.round(m.seats || 0),
      m.seats ? m.pax / m.seats : null, Math.round(m.margin || 0)]));
    const ms = X.utils.aoa_to_sheet(mrows);
    ms["!cols"] = [{ wch: 8 }, { wch: 12 }, { wch: 12 }, { wch: 12 }, { wch: 20 }];
    for (let i = 2; i <= 13; i++) { if (ms[`D${i}`]) ms[`D${i}`].z = "0.0%"; if (ms[`E${i}`]) ms[`E${i}`].z = "$#,##0"; }
    X.utils.book_append_sheet(wb, ms, "Months");
  }
  const about = X.utils.aoa_to_sheet([
    ["Route Radar: how these numbers are made"],
    ["Traffic: BTS T-100 Domestic Segment (seats, passengers, departures, airborne time by airline, aircraft and month)."],
    ["Fares: BTS DB1B 10% ticket sample, fares split across the legs of each trip by distance, then scaled so each airline's routes sum to its reported domestic revenue (Form 41 P-1.2, less public-service revenue)."],
    ["Direct cost: airborne hours x the operator's cost per airborne hour for that aircraft type (Form 41 P-5.2, $000s and thousand hours, checked against T-100)."],
    ["Overheads: the rest of the airline's reported domestic operating expense, split per flight, per passenger and per seat-mile using its own P-1.2 expense lines. Route costs add up to the reported total."],
    ["Subsidies: DOT Essential Air Service reports, Nov 2026."],
    ["These are estimates from public data, not airline figures. Source code: github.com/ankitmishra01/route-radar"],
  ]);
  about["!cols"] = [{ wch: 140 }];
  X.utils.book_append_sheet(wb, about, "Sources");
  X.writeFile(wb, `route-radar_${w.code || "route"}_${w.a}-${w.b}.xlsx`);
}

// the same arithmetic in JS, for the cached cell values (and a test against the pipeline)
export function calc(b, over = {}) {
  const fare = over.fare ?? b.fare, rt = over.rt ?? b.rtYear, spd = over.spd ?? b.seatsPerDep, el = over.elast ?? -1.2;
  const seats = rt * 2 * spd;
  const pax = Math.min(seats, b.pax * Math.pow(fare / b.fare, el));
  const rev = pax * fare;
  const cDir = rt * 2 * b.hoursPerDep * b.cph, cDep = seats * b.indSeat, cPax = pax * b.indPax, cAsm = seats * b.dist * b.indAsm;
  const cost = cDir + cDep + cPax + cAsm, margin = rev - cost;
  const mSub = margin + (b.subsidy || 0);
  const verdict = margin >= 0 ? "Makes money at these inputs" : mSub >= 0 ? "Loses money; the subsidy covers it"
    : (b.beyond || 0) > -margin ? "Loses money, but feeds more connecting revenue than it loses"
      : "Loses money: raise the fare, fly fewer or smaller flights, or cut";
  return { seats, pax, lf: pax / seats, rev, cDir, cDep, cPax, cAsm, cost, margin, mpct: rev > 0 ? margin / rev : 0, mSub,
    cps: cost / seats, beLf: (cost - cPax) / seats / (fare - b.indPax), beFare: cost / pax, verdict };
}

const round1 = (x) => Math.round(x * 10) / 10, round2 = (x) => Math.round(x * 100) / 100, round4 = (x) => Math.round(x * 1e4) / 1e4;

/** Workbook inputs for a route flown today (brand JSON row + brand profile). */
export function flownBase(r, prof) {
  const seats = r.pax / r.lf, ow = 2 * r.deps;
  return {
    pax: r.pax, fare: r.rev / r.pax, rtYear: r.deps, seatsPerDep: seats / ow, dist: r.asm / seats,
    hoursPerDep: r.hrs / ow, cph: r.hrs > 0 ? r.dir / r.hrs : 0, indSeat: prof.ind_seat, indPax: prof.ind_pax,
    indAsm: prof.ind_asm, subsidy: r.sub || 0, beyond: r.bey || 0,
  };
}

/** Workbook inputs for a new route (sizeRoute result + brand profile + meta). */
export function newBase(o, prof, meta) {
  const cc = meta.cost_curve;
  return {
    pax: o.pax, fare: o.fare, rtYear: o.weekly * 52, seatsPerDep: o.gauge, dist: o.dist,
    hoursPerDep: o.hrs ?? meta.airtime.c + meta.airtime.k * o.dist,
    cph: Math.exp(cc.a + cc.b * Math.log(Math.max(o.gauge, 5))) * prof.brand_factor,
    indSeat: prof.ind_seat, indPax: prof.ind_pax, indAsm: prof.ind_asm, subsidy: 0, beyond: 0,
  };
}

// ---------------------------------------------------------------- any route in the world
// The route checker's calculator ("What would make it pay?") as a workbook: every result is a live
// formula over the input cells, the same arithmetic as econ.js compute(), so changing the plane's
// seats, the schedule, the fare or the cost level recomputes the profit. A second sheet holds the
// route's travellers estimate and the "Could it pay?" cases as computed on the page.
const CAB = { F: "First", J: "Business", W: "Premium economy", Y: "Economy" };

/** Pure: the Route sheet's rows ([label, value or {f, v}, note]) and the address of each named cell.
 * w = { a, b, from, to, dist, plane, x (compute inputs), r (compute result), costName, fareName, isEst } */
export function globalRows(w) {
  const { x, r } = w;
  const rows = [], at = {};
  const put = (key, label, val, note = "") => { rows.push([label, val, note]); if (key) at[key] = `B${rows.length}`; };
  const f = (s, v) => ({ f: s.replace(/\{(\w+)\}/g, (_, k) => { if (!at[k]) throw new Error(`workbook: no cell ${k}`); return at[k]; }), v });
  const cabins = Object.entries(r.cabins);
  const multi = cabins.length > 1;
  put(null, `${w.a}–${w.b} (${w.from} to ${w.to}), ${Math.round(x.dist).toLocaleString("en-US")} miles`, "", "");
  put(null, "Route Radar's sums for one plane and schedule, as on the route page's calculator. Change any value in the INPUTS block (column B): every result below is a formula.", "", "");
  put(null, "", "", "");
  put(null, "INPUTS", "", "");
  put("dist", "Distance (miles)", Math.round(x.dist * 100) / 100, "great-circle, or the legal path around closed airspace");
  put("weekly", "Round trips a week  << change me", x.weekly, "");
  put("lfAim", "Share of seats you aim to fill  << change me", x.lf, "");
  put("demand", "Travellers available a year (blank = no limit)  << change me", x.demand == null ? "" : Math.round(x.demand), "the route's estimate, observed count or your own number");
  put("fare", `${multi ? "Economy" : "Average"} fare, one way, US$ (blank = solve for break-even)  << change me`, x.fareY == null ? "" : x.fareY, w.isEst ? "pre-filled with Route Radar's estimate for this trip length" : "");
  put(null, `Aircraft: ${w.plane}`, "", "");
  for (const [c, n] of cabins) put(`n${c}`, `${CAB[c]} seats`, n, "");
  put("hull", "Seats the airframe is costed at", r.hull, r.hull !== r.seats ? "hourly cost follows the standard airframe, whatever its fitted seats" : "");
  if (multi) for (const [c] of cabins) if (c !== "Y") put(`ratio${c}`, `${CAB[c]} fare as a multiple of economy`, r.weight(c), c === "J" ? "Qantas International FY26: premium earns about this multiple per seat-km" : "assumption");
  put("atC", "Airborne hours: constant", w.airtime.c, "fitted on US flights: hours = constant + per-mile x distance");
  put("atK", "Airborne hours: per mile", w.airtime.k, "");
  put("ccA", "Cost per airborne hour: curve intercept", w.curve.a, "Form 41 P-5.2: ln(cost per hour) = a + b x ln(seats)");
  put("ccB", "Cost per airborne hour: curve slope", w.curve.b, "");
  put("bf", "Overhead level (American, Delta, United)", r.oh.bf, "their cost per hour against the fitted curve");
  put("ohSeat", "Overhead per seat flown ($)", r.oh.seat, "landing, handling (Form 41 P-1.2)");
  put("ohAsm", "Overhead per seat-mile ($)", r.oh.asm, "general and administrative");
  put("ohPax", "Overhead per passenger ($)", r.oh.pax, "passenger service, sales");
  put("k", "Cost level against US airlines (1 = US airlines)", r.k, w.costName || "US airlines' international flying (measured)");
  put("ulrX", "Extra fuel cost on flights over 16 hours", x.ulrExtra, "assumption: the plane burns fuel to carry its own fuel");
  put(null, "", "", "");
  put(null, "RESULTS (formulas)", "", "");
  put("seats", "Seats a flight", f(cabins.map(([c]) => `{n${c}}`).join("+"), r.seats));
  put("hrs", "Airborne hours a flight", f("{atC}+{atK}*{dist}", r.hrs));
  put("cph", "Cost per airborne hour ($)", f("EXP({ccA}+{ccB}*LN(MAX({hull},5)))*{bf}", r.cph));
  put("ulr", "Ultra-long-haul fuel extra used", f("IF({hrs}>16,{ulrX},0)", r.ulr));
  put("fly", "Flying cost a flight ($)", f("{hrs}*{cph}*(1+{ulr})*{k}", r.fly));
  put("seatOh", "Seat overheads a flight ($)", f("{seats}*({ohSeat}+{ohAsm}*{dist})*{k}", r.seatOh));
  put("paxCost", "Cost per passenger ($)", f("{ohPax}*{k}", r.paxCost));
  put("flights", "Flights a year (one way)", f("{weekly}*2*52", r.flights));
  put("seatsYr", "Seats a year", f("{flights}*{seats}", r.seatsYr));
  put("wanted", "Travellers to fill the seats you aim for", f("{seatsYr}*{lfAim}", r.wanted));
  put("paxYr", "Passengers a year", f("IF(ISBLANK({demand}),{wanted},MIN({wanted},{demand}))", r.paxYr), "the smaller of seats aimed for and travellers available");
  put("lfEff", "Seats filled", f("{paxYr}/{seatsYr}", r.lfEff));
  put("paxFl", "Passengers a flight", f("{paxYr}/{flights}", r.paxFl));
  put("costFl", "Cost a flight ($)", f("{fly}+{seatOh}+{paxFl}*{paxCost}", r.costFl));
  put("W", "Fare-weighted seats (economy = 1)", f(multi ? cabins.map(([c]) => (c === "Y" ? "{nY}" : `{n${c}}*{ratio${c}}`)).join("+") : "{seats}", r.W),
    multi ? "each cabin's seats x its fare multiple" : "one cabin: every seat pays the average fare");
  put("beY", `Break-even ${multi ? "economy" : "average"} fare ($)`, f("{costFl}/({lfEff}*{W})", r.beY));
  put("Y", `${multi ? "Economy" : "Average"} fare used ($)`, f("IF(ISBLANK({fare}),{beY},{fare})", r.Y));
  if (multi) for (const [c] of cabins) if (c !== "Y") put(`fare${c}`, `${CAB[c]} fare used ($)`, f(`{Y}*{ratio${c}}`, r.Y * r.weight(c)));
  put("revFl", "Revenue a flight ($)", f("{lfEff}*{W}*{Y}", r.revFl));
  put("profitFl", "Profit a flight ($)", f("{revFl}-{costFl}", r.profitFl));
  put("beLf", "Break-even: share of seats that must sell", f("({fly}+{seatOh})/({W}*{Y}-{seats}*{paxCost})", r.beLf), "above 100% or negative = cannot break even at this fare");
  put("revYr", "Revenue a year ($)", f("{revFl}*{flights}", r.revYr));
  put("costYr", "Cost a year ($)", f("{costFl}*{flights}", r.costYr));
  put("profitYr", "Profit a year ($)", f("{revYr}-{costYr}", r.revYr - r.costYr));
  put("avgFare", "Average fare per passenger ($)", f("{revFl}/MAX({paxFl},0.000000001)", r.avgFare));
  put("verdict", "Verdict", f(`IF({profitYr}>=0,"Makes money at these inputs","Loses money at these inputs: try the fare, the plane, the schedule or the cost level")`,
    r.revYr - r.costYr >= 0 ? "Makes money at these inputs" : "Loses money at these inputs: try the fare, the plane, the schedule or the cost level"));
  return { rows, at };
}

/** w adds: estimate { pax, lo, hi, observed, odds, today }, scenarios [[label, plan]], window, sources */
export async function downloadGlobalWorkbook(w) {
  const X = await loadXlsx();
  const { rows, at } = globalRows(w);
  const ws = sheetFrom(X, rows, [50, 18, 80]);
  const fmt = (keys, z) => { for (const k of keys) if (ws[at[k]]) ws[at[k]].z = z; };
  fmt(["fare", "cph", "fly", "seatOh", "paxCost", "costFl", "beY", "Y", "fareF", "fareJ", "fareW", "revFl", "profitFl", "revYr", "costYr", "profitYr", "avgFare", "ohSeat", "ohPax"], "$#,##0");
  fmt(["lfAim", "lfEff", "beLf", "ulr", "ulrX"], "0.0%");
  fmt(["demand", "flights", "seatsYr", "wanted", "paxYr", "W"], "#,##0");
  fmt(["hrs", "paxFl"], "0.0");
  const wb = X.utils.book_new();
  X.utils.book_append_sheet(wb, ws, "Route");
  const e = w.estimate || {};
  const s = [["The route's travellers and the cases on the page (values, as computed when downloaded)"], [""]];
  if (e.observed != null) s.push(["Passengers a year, counted", Math.round(e.observed), "official count (see the route page for the source)"]);
  else {
    s.push(["Passengers a year if a regular nonstop ran (estimate)", Math.round(e.pax || 0), "Route Radar's global model"]);
    s.push(["Likely range: low end", Math.round(e.lo || 0), "8 in 10 held-out routes fell inside the range"]);
    s.push(["Likely range: high end", Math.round(e.hi || 0), ""]);
    if (e.today != null) s.push(["Travel it today with a connection (estimate)", Math.round(e.today), ""]);
    if (e.odds) s.push(["Comparable pairs with a nonstop", e.odds, ""]);
  }
  if (w.scenarios?.length) {
    s.push([""], ["Could it pay if things change? Each case picks the plane and schedule (3 to 21 round trips a week) that makes the most"]);
    s.push(["Case", "Plane", "Round trips a week", "Fare used ($)", "Passengers a year", "Profit a year ($)"]);
    for (const [label, p] of w.scenarios) s.push([label, p.a.type, p.weekly, p.fare, Math.round(p.r.paxYr), Math.round(p.yr)]);
  }
  const ss = X.utils.aoa_to_sheet(s);
  ss["!cols"] = [{ wch: 62 }, { wch: 34 }, { wch: 18 }, { wch: 14 }, { wch: 16 }, { wch: 16 }];
  X.utils.book_append_sheet(wb, ss, "Estimate and cases");
  const about = X.utils.aoa_to_sheet([
    ["Route Radar: how these numbers are made"],
    ["Travellers: official counts where a source publishes the pair (US DOT, UK CAA, Eurostat, India DGCA, Brazil ANAC, Australia BITRE, Taiwan CAA); otherwise Route Radar's model, trained on counted routes and tested on whole regions it never saw."],
    ["Costs: what US airlines report per airborne hour for an aircraft of this size (Form 41 P-5.2, fitted across aircraft types), times the overhead level of American, Delta and United, plus their overheads per seat, per seat-mile and per passenger (P-1.2). Other airlines are scaled by their own published cost per seat-km."],
    ["Fares: US airlines' average one-way fare at this trip length (Form 41 P-1.2 passenger revenue / T-100 passengers); economy is that average less the premium cabins."],
    [`Data: ${w.window || "see the route page"}. These are estimates from public data, not airline figures. Source code: github.com/ankitmishra01/route-radar`],
  ]);
  about["!cols"] = [{ wch: 160 }];
  X.utils.book_append_sheet(wb, about, "Sources");
  X.writeFile(wb, `route-radar_${w.a}-${w.b}.xlsx`);
}

function sheetFrom(X, rows, widths) {
  const ws = X.utils.aoa_to_sheet([]);
  rows.forEach((r, i) => r.forEach((c, j) => {
    const addr = X.utils.encode_cell({ r: i, c: j });
    if (c && typeof c === "object") ws[addr] = { t: typeof c.v === "string" ? "s" : "n", f: c.f, v: c.v ?? 0 };
    else if (c !== "" && c != null) ws[addr] = { t: typeof c === "number" ? "n" : "s", v: c };
  }));
  ws["!ref"] = X.utils.encode_range({ s: { r: 0, c: 0 }, e: { r: rows.length - 1, c: widths.length - 1 } });
  ws["!cols"] = widths.map((wch) => ({ wch }));
  return ws;
}
