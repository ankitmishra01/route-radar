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
