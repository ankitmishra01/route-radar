// Route economics anywhere: what must be true for a nonstop to pay. Every input can be changed
// and every step of the sum is printed. Costs: US airlines' reported cost per airborne hour by
// aircraft size (Form 41 P-5.2) and the average overheads of American, Delta and United, checked
// against what the same airlines' international flying actually cost (P-1.2 / T-100), and
// optionally scaled to another airline's published cost per seat-km. Fares: estimated from US
// airlines' average international fares by trip length; type your own, or clear the box to solve
// for the fare that breaks even. Cabin multiples come from published premium-revenue figures.
import { esc, fmtInt, fmtMi, fmtPct, usable } from "./util.js";
import { downloadGlobalWorkbook } from "./workbook.js";

const CABIN = { F: "First", J: "Business", W: "Premium economy", Y: "Economy" };
const FALLBACK = { F: 5, J: 3.8, W: 1.6, Y: 1 };
const ratioDefaults = (D) => {
  const c = D.meta.global?.econ?.cabin;
  return c ? { F: c.F.value, J: c.J.value, W: c.W.value, Y: 1 } : FALLBACK;
};
let S = null;

/** Measured US airlines' average one-way fare at this trip length (all cabins), and the cost per
 * seat-mile their tickets had to cover. Domestic curve below 2,500 mi, international above. */
export function fareEstimate(D, dist) {
  const E = D.meta.global?.econ;
  if (!E) return null;
  const [lo, hi] = E.blend;
  const dom = Math.exp(E.fare_dom.a + E.fare_dom.b * Math.log(dist));
  const intl = Math.exp(E.fare_intl.a + E.fare_intl.b * Math.log(dist));
  const t = Math.min(1, Math.max(0, (dist - lo) / (hi - lo)));
  const avg = Math.exp((1 - t) * Math.log(dom) + t * Math.log(intl));
  const share = E.premium_seat_share.value, J = E.cabin.J.value;
  return { avg, econ: avg / (1 + share * (J - 1)), lo: avg * E.fare_spread[0], hi: avg * E.fare_spread[1],
    casm: Math.exp(E.casm.a + E.casm.b * Math.log(dist)) / 100, E };
}

function overheads(D) {
  const big = ["AA", "DL", "UA"].map((b) => D.meta.brand_profile[b]).filter(Boolean);
  const avg = (k) => big.reduce((s, p) => s + p[k], 0) / big.length;
  return { bf: avg("brand_factor"), seat: avg("ind_seat"), pax: avg("ind_pax"), asm: avg("ind_asm") };
}

/** Pure: one set of inputs -> every line of the sum. */
export function compute(D, x) {
  const cc = D.meta.cost_curve, at = D.meta.airtime, oh = overheads(D);
  const cabins = x.cabins || { Y: x.seats };
  const seats = Object.values(cabins).reduce((s, v) => s + v, 0);
  const hrs = at.c + at.k * x.dist;
  // hourly cost follows the airframe: a standard hull fitted with fewer seats costs the same to fly
  const hull = x.hull || seats;
  const cph = Math.exp(cc.a + cc.b * Math.log(Math.max(hull, 5))) * oh.bf;
  const ulr = hrs > 16 ? x.ulrExtra : 0;
  const fly0 = hrs * cph * (1 + ulr);
  const seatOh0 = seats * (oh.seat + oh.asm * x.dist);
  const flights = x.weekly * 2 * 52;
  const seatsYr = flights * seats;
  const wanted = seatsYr * x.lf;
  const paxYr = x.demand != null ? Math.min(wanted, x.demand) : wanted;
  const lfEff = paxYr / seatsYr;
  const paxFl = paxYr / flights;
  const k = x.costFactor ?? 1; // another airline's cost level relative to US airlines' international flying
  // an airline with its own published cost mix (x.parts, US$ per seat-km, per seat block-hour, per seat, per
  // passenger) is costed on that mix instead of US airlines' overheads scaled by one factor
  const P = x.parts;
  const fly = P ? seats * hrs * P.hour * (1 + ulr) : fly0 * k;
  const seatOh = P ? seats * (P.seat + P.km * x.dist * 1.609344) : seatOh0 * k;
  const paxCost = P ? P.pax : oh.pax * k;
  const costFl = fly + seatOh + paxFl * paxCost;
  const ratios = { ...ratioDefaults(D), ...(x.ratios || {}) };
  // with one cabin, the "economy" fare is simply the average fare
  const weight = (c) => (Object.keys(cabins).length === 1 ? 1 : ratios[c]);
  const W = Object.entries(cabins).reduce((s, [c, n]) => s + n * weight(c), 0);
  const beY = costFl / (lfEff * W);
  const Y = x.fareY ?? beY;
  const revFl = lfEff * W * Y;
  const fixedFl = fly + seatOh;
  const beLf = fixedFl / (W * Y - seats * paxCost);
  return { cabins, seats, hull, hrs, cph, ulr, fly, fly0, seatOh, k, paxCost, oh, flights, seatsYr, wanted, paxYr, lfEff, paxFl, costFl,
    W, beY, Y, revFl, beLf, weight, profitFl: revFl - costFl,
    costYr: costFl * flights, revYr: revFl * flights, avgFare: revFl / Math.max(paxFl, 1e-9) };
}

/** The headline answer for a pair with no nonstop: the smallest plane that reaches, a schedule sized
 * to the estimated travellers (80% full, 3 round trips a week at least), US airlines' measured costs
 * and their average fare at this trip length. The same sums as the calculator's defaults. */
export function headlinePL(D, plane, dist, demand) {
  const fe = fareEstimate(D, dist);
  if (!fe || !plane || !(demand > 0)) return null;
  const seats = plane.seats;
  const weekly = Math.max(3, Math.min(14, Math.round(demand / (seats * 2 * 52 * 0.8))));
  const multi = plane.cabins && Object.keys(plane.cabins).length > 1;
  const fare = Math.round((multi ? fe.econ : fe.avg) / 10) * 10;
  const x = { dist, seats, cabins: plane.cabins, hull: plane.hull_seats, weekly, lf: 0.8, demand, fareY: fare, ulrExtra: 0.1 };
  const r = compute(D, x);
  const be = compute(D, { ...x, fareY: null });
  // travellers a year it would take to break even on this schedule at this fare
  let needPax = null;
  for (let lf = 0.05; lf <= 1.0001; lf += 0.01) {
    const t = compute(D, { ...x, lf, demand: null });
    if (t.profitFl >= 0) { needPax = t.paxYr; break; }
  }
  return { r, weekly, fare, beFare: be.Y, needPax, plane, avgFare: r.avgFare };
}

/** The plane and schedule that make the most money carrying at most `pax` a year: every standard type that
 * reaches, 3 to 21 round trips a week (thinnest year-round schedule to three a day), filling up to lvl.lf of
 * seats (80%), at lvl's cost and fare factors vs US airlines. Unlike bestPlan it may carry fewer than all the
 * travellers, so a smaller plane or fewer flights can win when each seat loses money. */
export function bestSchedule(D, dist, pax, lvl = {}) {
  const fe = fareEstimate(D, dist);
  if (!fe || !(pax > 0)) return null;
  // lvl.planes: the types allowed here (turboprops only at some airports); lvl.fleet: an airline's own types
  const pool = lvl.planes || D.meta.aircraft;
  const own = lvl.fleet?.length && pool.some((a) => lvl.fleet.includes(a.type) && usable(a) >= dist);
  const std = pool.some((a) => a.kind === "narrowbody" && !/LR$/.test(a.type) && usable(a) >= dist);
  // ultra-long-range types only where nothing standard reaches (as the headline plan does)
  const anyStd = pool.some((a) => a.kind !== "ultra-long-haul" && usable(a) >= dist);
  let best = null;
  for (const a of pool) {
    if ((anyStd && a.kind === "ultra-long-haul") || usable(a) < dist || (std && /LR$/.test(a.type))) continue;
    if (own && !lvl.fleet.includes(a.type)) continue;
    const multi = a.cabins && Object.keys(a.cabins).length > 1;
    const fare = Math.round(((multi ? fe.econ : fe.avg) * (lvl.fare ?? 1)) / 10) * 10;
    for (let weekly = 3; weekly <= 21; weekly++) {
      const r = compute(D, { dist, seats: a.seats, cabins: a.cabins, hull: a.hull_seats, weekly, lf: lvl.lf || 0.8, demand: pax,
        fareY: fare, ulrExtra: 0.1, costFactor: lvl.cost, parts: lvl.parts });
      const yr = r.profitFl * r.flights;
      if (!best || yr > best.yr) best = { a, weekly, r, yr, fare, margin: r.profitFl / r.revFl };
    }
  }
  return best;
}

/** A whole market's route (all airlines together, no airline split in the source): the standard
 * aircraft and weekly schedule that make the most money carrying `pax` a year, filling at most the airline's own share of seats (80% for US airlines),
 * at one airline's published cost and fare levels (lvl: { cost, fare } factors vs US airlines). */
export function bestPlan(D, dist, pax, lvl = { cost: 1, fare: 1, lf: 0.8 }) {
  const fe = fareEstimate(D, dist);
  if (!fe || !(pax > 0)) return null;
  const fare = fe.avg * lvl.fare;
  let best = null;
  // airlines fly narrowbodies wherever they reach (frequency, fleet), a widebody only beyond that,
  // up to US transcontinental length (2,500 mi), and a long-range variant only where the standard one can't reach
  const nb = dist <= 2500 && D.meta.aircraft.some((a) => ["narrowbody", "regional"].includes(a.kind) && usable(a) >= dist);
  const std = D.meta.aircraft.some((a) => a.kind === "narrowbody" && !/LR$/.test(a.type) && usable(a) >= dist);
  // an airline with a known fleet flies only that (when it reaches); otherwise any standard type
  const own = lvl.fleet?.length && D.meta.aircraft.some((a) => lvl.fleet.includes(a.type) && usable(a) >= dist);
  for (const a of D.meta.aircraft) {
    if (a.kind === "ultra-long-haul" || usable(a) < dist) continue;
    if (own && !lvl.fleet.includes(a.type)) continue;
    if (nb && a.kind === "widebody") continue;
    if (std && /LR$/.test(a.type)) continue;
    const lf = lvl.lf || 0.8;
    const weekly = Math.max(1, Math.min(1400, Math.round(pax / (a.seats * 2 * 52 * lf))));
    const r = compute(D, { dist, seats: a.seats, weekly, lf, demand: pax, fareY: fare, ulrExtra: 0.1, costFactor: lvl.cost, parts: lvl.parts });
    const yr = r.profitFl * r.flights;
    if (!best || yr > best.yr) best = { a, weekly, r, yr, fare, margin: r.profitFl / r.revFl };
  }
  return best;
}

/** ctx: { dist, planes (all aircraft), demand: { central, lo, hi, observed }, title } */
export function econPanel(D, ctx) {
  const ok = ctx.planes.filter((a) => usable(a) >= ctx.dist);
  const list = ok.length ? ok : ctx.planes.filter((a) => a.kind === "ultra-long-haul");
  const def = ok.find((a) => a.cabins) && ctx.dist > 8000 ? ok.find((a) => a.cabins) : list.sort((p, q) => p.seats - q.seats)[0];
  const fe = fareEstimate(D, ctx.dist);
  S = { D, ctx, list, def, fe };
  const d = ctx.demand;
  const R = ratioDefaults(D);
  const air = fe?.E.airlines || [];
  const opt = (v, l, sel) => `<option value="${v}"${sel ? " selected" : ""}>${esc(l)}</option>`;
  return `<section class="whatif gecon" aria-labelledby="ge-h"><h3 id="ge-h">What would make it pay? Change any number</h3>
    ${ok.length ? "" : `<p class="callout rule-note">No aircraft can fly ${fmtMi(ctx.dist)} nonstop. The sums below show what it would cost if one could, using the longest-range aircraft.</p>`}
    <div class="wi-grid">
      <label for="ge-ac">Aircraft</label>
      <select id="ge-ac">${list.map((a, i) => opt(i, `${a.type}, ${a.seats} seats${a.cabins ? ` (${Object.entries(a.cabins).map(([c, n]) => `${n} ${CABIN[c]}`).join(", ")})` : ""}${usable(a) < ctx.dist ? ", beyond its range" : ""}`, a === def)).join("")}</select>
      <label for="ge-wk">Round trips a week <output id="ge-wk-out">7</output></label>
      <input type="range" id="ge-wk" min="1" max="21" step="1" value="7">
      <label for="ge-lf">Seats you aim to fill <output id="ge-lf-out">80%</output></label>
      <input type="range" id="ge-lf" min="40" max="100" step="1" value="80">
      <label for="ge-dem">Travellers available a year</label>
      <select id="ge-dem">${d.observed != null ? opt("obs", `Observed: ${fmtInt(d.observed)}`, true) : ""}
        ${d.central != null ? opt("c", `Estimate: ${fmtInt(d.central)}`, d.observed == null) + opt("lo", `Low end: ${fmtInt(d.lo)}`) + opt("hi", `High end: ${fmtInt(d.hi)}`) : ""}
        ${d.through != null ? opt("thru", `On one-stop flights today: ${fmtInt(d.through)}`) : ""}
        ${opt("own", "Your own number, or no limit")}</select>
      <label for="ge-own" class="ge-own" hidden>Your travellers a year (blank fills the seats you aim for)</label>
      <input type="number" id="ge-own" class="ge-own" min="0" step="1000" placeholder="No limit" hidden>
      <label for="ge-cost">Whose costs</label>
      <select id="ge-cost">${opt(-1, "US airlines' international flying (measured)", true)}${air.map((a, i) => opt(i, `${a.name} (${a.year}): ${Math.round(a.factor * 100)}% of US cost per seat-km`)).join("")}</select>
      <label for="ge-who">Whose fares</label>
      <select id="ge-who">${opt(-1, "US airlines' international fares (measured)", true)}${(fe?.E.fare_levels?.airlines || []).map((a, i) => opt(i, `${a.name} (${a.year}): ${Math.round(a.factor * 100)}% of US fare level`)).join("")}</select>
      <label for="ge-fare">Economy (or average) fare, one way, US$${fe ? ". Pre-filled with the estimate; clear it to solve for break-even" : ""}</label>
      <input type="number" id="ge-fare" min="0" step="10" placeholder="break-even">
      <label for="ge-ulr">Extra fuel cost on flights over 16 hours</label>
      <input type="number" id="ge-ulr" min="0" max="60" step="1" value="10"> 
      <fieldset class="ge-ratios"><legend>Fare of each cabin, as a multiple of economy</legend>
        ${["F", "J", "W"].map((c) => `<label>${CABIN[c]} <input type="number" id="ge-r${c}" min="0.5" max="15" step="0.1" value="${R[c]}"></label>`).join(" ")}
        ${fe ? `<p class="small">Business ${R.J}×: Qantas International reports premium cabins earn ${R.J}× the revenue per seat-km of economy (FY26), inside IATA's published range of 3 to 6×. First ${R.F}× and premium economy ${R.W}× are assumptions: no airline publishes them separately.</p>` : ""}</fieldset>
    </div>
    <div id="ge-out" aria-live="polite"></div>
    <p><button type="button" id="ge-reset" class="btn-quiet">Reset</button>
      ${ctx.a ? `<button type="button" id="ge-xlsx" class="btn-quiet">Download the workings (Excel)</button>` : ""}</p>
    ${ctx.a ? `<p class="small">The workbook holds these sums as live formulas for the plane, schedule, fare and cost level set above, plus the route's travellers estimate and the "Could it pay?" cases.</p>` : ""}
    <p class="small">Costs: what US airlines report per airborne hour for an aircraft of this size (Form 41 P-5.2, fitted on ${fmtInt(D.meta.cost_curve.n_types)} aircraft types), times the overhead level of American, Delta and United, plus their overheads per seat, per seat-mile and per passenger. On long flights these sums land within a few percent of what the same airlines' international flying actually cost in ${fe?.E.year ?? 2024} (shown in the workings). Other airlines are scaled by their own published total cost per seat-km from their latest annual results, converted at the year's average exchange rate; most of those figures include cargo and short-haul flying, so treat them as approximate. Fares: US airlines' average one-way fare at this trip length (passenger revenue ÷ passengers, Form 41 P-1.2 and T-100, ${fe?.E.year ?? 2024}); economy is that average less the premium cabins, assuming ${Math.round((fe?.E.premium_seat_share.value ?? 0.12) * 100)}% of seats are premium (United, 2025). Other airlines price differently: "Whose fares" scales the estimate by an airline's own published revenue per passenger-km, moved to the same trip length. Those figures mix in each airline's short flights and extras, so treat them as approximate. The range shows the spread across American, Delta and United in three regions. The 16-hour fuel extra is an assumption: on ultra-long flights the plane burns fuel to carry its own fuel.</p>
  </section>`;
}

// whole dollars, so every line of the workings can be checked by hand
const money = (v) => (isFinite(v) ? `${v < 0 ? "−" : ""}$${fmtInt(Math.abs(Math.round(v)))}` : "–");

export function bindEcon(root) {
  const el = (id) => root.querySelector(`#${id}`);
  if (!S || !el("ge-ac")) return;
  const { D, ctx, list, fe } = S;
  const airlines = fe?.E.airlines || [];
  let typed = false, last = null;  // last: the inputs and result drawn, for the download
  const fl = fe?.E.fare_levels?.airlines || [];
  const fk = () => { const i = +el("ge-who").value; return i >= 0 ? fl[i] : null; };
  const estFare = (a) => (fe ? Math.round((a.cabins && Object.keys(a.cabins).length > 1 ? fe.econ : fe.avg) * (fk()?.factor ?? 1) / 10) * 10 : "");
  const draw = () => {
    const a = list[+el("ge-ac").value];
    if (!typed) el("ge-fare").value = estFare(a);
    const ci = +el("ge-cost").value, who = ci >= 0 ? airlines[ci] : null;
    const dsel = el("ge-dem").value, dm = ctx.demand;
    const own = el("ge-own").value === "" ? null : Math.max(0, +el("ge-own").value);
    root.querySelectorAll(".ge-own").forEach((n) => { n.hidden = dsel !== "own"; });
    const demand = { obs: dm.observed, c: dm.central, lo: dm.lo, hi: dm.hi, thru: dm.through, own }[dsel];
    const fare = el("ge-fare").value === "" ? null : +el("ge-fare").value;
    const R = ratioDefaults(D);
    const ratios = Object.fromEntries(["F", "J", "W"].map((c) => [c, +el(`ge-r${c}`).value || R[c]]));
    const x = { dist: ctx.dist, seats: a.seats, cabins: a.cabins, hull: a.hull_seats, weekly: +el("ge-wk").value,
      lf: +el("ge-lf").value / 100, demand, fareY: fare, ratios, ulrExtra: (+el("ge-ulr").value || 0) / 100, costFactor: who ? who.factor : 1 };
    const r = compute(D, x);
    const isEst = fe && fare != null && fare === estFare(a);
    last = { a, x, r, who, isEst };
    const band = isEst ? [fe.E.fare_spread[0], fe.E.fare_spread[1]].map((m) => compute(D, { ...x, fareY: fare * m })) : null;
    el("ge-wk-out").textContent = el("ge-wk").value;
    el("ge-lf-out").textContent = `${el("ge-lf").value}%`;
    root.querySelector(".ge-ratios").hidden = !a.cabins || Object.keys(a.cabins).length === 1;
    const multi = Object.keys(r.cabins).length > 1;
    const fares = Object.entries(r.cabins).map(([c, n]) => `${n} ${CABIN[c]} at ${money(r.Y * r.weight(c))}`).join("; ");
    const rows = [
      ["Airborne hours a flight", r.hrs.toFixed(1), `${D.meta.airtime.c.toFixed(2)} + ${D.meta.airtime.k.toFixed(5)} × ${fmtInt(ctx.dist)} mi (fitted on US flights)`],
      ["Cost per airborne hour", money(r.cph), `Form 41 curve for a ${r.hull}-seat airframe${r.hull !== r.seats ? ` (this one is fitted with ${r.seats})` : ""} × ${r.oh.bf.toFixed(2)} overhead level`],
      ["Flying cost a flight", money(r.fly), `hours × cost per hour${r.ulr ? ` × ${(1 + r.ulr).toFixed(2)} (over 16 hours)` : ""}${r.k !== 1 ? ` × ${r.k.toFixed(2)} (${who.name})` : ""}`],
      ["Seat overheads a flight", money(r.seatOh), `${r.seats} seats × ($${r.oh.seat.toFixed(2)} + $${r.oh.asm.toFixed(4)} × ${fmtInt(ctx.dist)} mi)${r.k !== 1 ? ` × ${r.k.toFixed(2)}` : ""}`],
      ["Passengers a flight", fmtInt(r.paxFl), `${fmtPct(r.lfEff)} of ${r.seats} seats${r.paxYr < r.wanted - 1 ? " (limited by travellers available)" : ""}`],
      ["Passenger costs a flight", money(r.paxFl * r.paxCost), `passengers × $${r.paxCost.toFixed(2)}`],
      ["Total cost a flight (one way)", money(r.costFl), "sum of the three"],
      ["Cost per seat flown", money(r.costFl / r.seats), "total ÷ seats"],
      ...(fe && ctx.dist >= 2500 ? [["Check: cost per seat-mile", `${(r.costFl / r.seats / ctx.dist * 100).toFixed(1)}¢`,
        `US airlines' international flying at this length cost ${(fe.casm * 100 * r.k).toFixed(1)}¢ a seat-mile${r.k !== 1 ? ` scaled to ${who.name}` : ""} (cost less cargo and other non-ticket revenue, ${fe.E.year})`]] : []),
      ...(who ? [["Cost level used", `${Math.round(who.factor * 100)}%`, `${who.name}: ${who.cents_ask}¢ per seat-km (${who.scope}) ÷ US airlines' ${fe.E.us_intl_cents_ask.toFixed(2)}¢. Source: ${who.source}`]] : []),
      [multi ? "Break-even economy fare" : "Break-even average fare", money(r.beY), multi ? `cost ÷ (seats filled × fare-weighted seats ${r.W.toFixed(0)})` : "cost ÷ passengers"],
      ...(multi ? [["Break-even fares by cabin", "", Object.entries(r.cabins).map(([c, n]) => `${CABIN[c]} ${money(r.beY * r.weight(c))}`).join(", ")]] : []),
      ...(fk() ? [["Fare level used", `${Math.round(fk().factor * 100)}%`, `${fk().name}: ${fk().cents_rpk}¢ per passenger-km over an average ${fmtInt(fk().trip_km)} km trip (${fk().scope}), moved to US airlines' ${fmtInt(fe.E.fare_levels.us_trip_km)} km average trip (yield falls with trip length) = ${fk().adj_cents.toFixed(2)}¢, ÷ US airlines' ${fe.E.fare_levels.us.cents_rpk.toFixed(2)}¢ (2025). Source: ${fk().source}`]] : []),
      ...(fe ? [["Estimated fare at this length", money(fe.avg), `US airlines' average one-way fare at ${fmtInt(ctx.dist)} mi, all cabins (${money(fe.lo)} to ${money(fe.hi)} across airlines and regions); economy about ${money(fe.econ)}`]] : []),
      ["Fares used", "", fare == null ? "break-even (type a fare to test your own)" : `${fares}${isEst ? " (estimated)" : ""}`],
      ["Average fare per passenger", money(r.avgFare), "revenue ÷ passengers"],
      ["Break-even seats filled at these fares", r.beLf > 1 || r.beLf < 0 ? "more than every seat" : fmtPct(r.beLf), "fixed cost ÷ (fare-weighted seats × fare − seats × passenger cost)"],
      ["Flights a year", fmtInt(r.flights), `${el("ge-wk").value} round trips × 2 × 52`],
      ["Revenue a year", money(r.revYr), "revenue a flight × flights"],
      ["Cost a year", money(r.costYr), "cost a flight × flights"],
      ["Result a year", `<span class="${r.revYr - r.costYr >= 0 ? "pos" : "negv"}">${money(r.revYr - r.costYr)}</span>`, `${fare == null ? "zero by construction at break-even" : isEst ? "revenue − cost, at estimated fares: an estimate, not a forecast" : "revenue − cost"}${usable(a) < ctx.dist ? ". Hypothetical: no aircraft can fly this distance nonstop" : ""}`],
      ...(band ? [["Result range", `${money(band[0].revYr - band[0].costYr)} to ${money(band[1].revYr - band[1].costYr)}`, `fares from ${fe.E.fare_spread[0].toFixed(2)}× to ${fe.E.fare_spread[1].toFixed(2)}× the estimate, the spread across US airlines and regions`]] : []),
    ];
    el("ge-out").innerHTML = `<table class="carrier-table workings"><thead><tr><th>Step</th><th class="n">Value</th><th>How</th></tr></thead><tbody>${
      rows.map(([k, v, h]) => `<tr><td>${esc(k)}</td><td class="n">${v}</td><td class="small">${esc(h)}</td></tr>`).join("")}</tbody></table>`;
  };
  const reset = () => {
    el("ge-ac").value = String(list.indexOf(S.def));
    el("ge-wk").value = "7"; el("ge-lf").value = "80"; el("ge-ulr").value = "10"; el("ge-cost").value = "-1"; el("ge-who").value = "-1";
    typed = false;
    el("ge-dem").selectedIndex = 0;
    el("ge-own").value = "";
    const R = ratioDefaults(D);
    for (const c of ["F", "J", "W"]) el(`ge-r${c}`).value = R[c];
    draw();
  };
  el("ge-fare").addEventListener("input", () => { typed = true; });
  el("ge-who").addEventListener("input", () => { typed = false; });
  root.querySelectorAll("#ge-ac, #ge-wk, #ge-lf, #ge-dem, #ge-own, #ge-cost, #ge-who, #ge-fare, #ge-ulr, .ge-ratios input").forEach((n) => n.addEventListener("input", draw));
  el("ge-reset").addEventListener("click", reset);
  el("ge-xlsx")?.addEventListener("click", () => {
    const btn = el("ge-xlsx");
    if (!last) return;
    btn.disabled = true;
    const t = btn.textContent;
    const plane = `${last.a.type}, ${last.r.seats} seats${usable(last.a) < ctx.dist ? " (beyond its range: hypothetical)" : ""}`;
    downloadGlobalWorkbook({ a: ctx.a, b: ctx.b, from: ctx.from, to: ctx.to, dist: ctx.dist, plane, x: last.x, r: last.r, isEst: last.isEst,
      costName: last.who ? `${last.who.name} (${last.who.year}), from its published cost per seat-km` : null,
      airtime: D.meta.airtime, curve: D.meta.cost_curve, estimate: ctx.estimate, scenarios: ctx.scenarios, window: ctx.window })
      .catch((e) => { btn.textContent = `Download failed: ${e.message}`; })
      .finally(() => { btn.disabled = false; setTimeout(() => { btn.textContent = t; }, 4000); });
  });
  draw();
}
