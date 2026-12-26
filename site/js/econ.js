// Route economics anywhere: what must be true for a nonstop to pay. Every input can be changed
// and every step of the sum is printed. Costs: US airlines' reported cost per airborne hour by
// aircraft size (Form 41 P-5.2) and the average overheads of American, Delta and United. No public
// fares exist outside the US, so the panel solves for the fare that breaks even; the fares you
// type are yours, and the cabin price ratios are illustrative until you change them.
import { esc, fmtInt, fmtMi, fmtPct, usable } from "./util.js";

const CABIN = { F: "First", J: "Business", W: "Premium economy", Y: "Economy" };
const RATIO = { F: 5, J: 3.5, W: 1.6, Y: 1 }; // illustrative fare multiples of economy
let S = null;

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
  const fly = hrs * cph * (1 + ulr);
  const seatOh = seats * (oh.seat + oh.asm * x.dist);
  const flights = x.weekly * 2 * 52;
  const seatsYr = flights * seats;
  const wanted = seatsYr * x.lf;
  const paxYr = x.demand != null ? Math.min(wanted, x.demand) : wanted;
  const lfEff = paxYr / seatsYr;
  const paxFl = paxYr / flights;
  const costFl = fly + seatOh + paxFl * oh.pax;
  const ratios = { ...RATIO, ...(x.ratios || {}) };
  // with one cabin, the "economy" fare is simply the average fare
  const weight = (c) => (Object.keys(cabins).length === 1 ? 1 : ratios[c]);
  const W = Object.entries(cabins).reduce((s, [c, n]) => s + n * weight(c), 0);
  const beY = costFl / (lfEff * W);
  const Y = x.fareY ?? beY;
  const revFl = lfEff * W * Y;
  const fixedFl = fly + seatOh;
  const beLf = fixedFl / (W * Y - seats * oh.pax);
  return { cabins, seats, hull, hrs, cph, ulr, fly, seatOh, oh, flights, seatsYr, wanted, paxYr, lfEff, paxFl, costFl,
    W, beY, Y, revFl, beLf, weight, profitFl: revFl - costFl,
    costYr: costFl * flights, revYr: revFl * flights, avgFare: revFl / Math.max(paxFl, 1e-9) };
}

/** ctx: { dist, planes (all aircraft), demand: { central, lo, hi, observed }, title } */
export function econPanel(D, ctx) {
  const ok = ctx.planes.filter((a) => usable(a) >= ctx.dist);
  const list = ok.length ? ok : ctx.planes.filter((a) => a.kind === "ultra-long-haul");
  const def = ok.find((a) => a.cabins) && ctx.dist > 8000 ? ok.find((a) => a.cabins) : list.sort((p, q) => p.seats - q.seats)[0];
  S = { D, ctx, list, def };
  const d = ctx.demand;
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
        ${opt("none", "No limit (fill the seats you aim for)")}</select>
      <label for="ge-fare">Your economy (or average) fare, one way, US$</label>
      <input type="number" id="ge-fare" min="0" step="10" placeholder="break-even">
      <label for="ge-ulr">Extra fuel cost on flights over 16 hours</label>
      <input type="number" id="ge-ulr" min="0" max="60" step="1" value="10"> 
      <fieldset class="ge-ratios"><legend>Fare of each cabin, as a multiple of economy (illustrative)</legend>
        ${["F", "J", "W"].map((c) => `<label>${CABIN[c]} <input type="number" id="ge-r${c}" min="0.5" max="15" step="0.1" value="${RATIO[c]}"></label>`).join(" ")}</fieldset>
    </div>
    <div id="ge-out" aria-live="polite"></div>
    <button type="button" id="ge-reset" class="btn-quiet">Reset</button>
    <p class="small">Costs: what US airlines report per airborne hour for an aircraft of this size (Form 41 P-5.2, fitted on ${fmtInt(D.meta.cost_curve.n_types)} aircraft types), times the overhead level of American, Delta and United, plus their overheads per seat, per seat-mile and per passenger. These come from US airlines' own accounts, so for other airlines read them as an order of magnitude. Airlines with lower wages or cheaper fuel will be below them. The 16-hour fuel extra and the cabin fare multiples are assumptions, not measurements: on ultra-long flights the plane burns fuel to carry its own fuel, and premium cabins pay several times economy. Set them to what you believe.</p>
  </section>`;
}

// whole dollars, so every line of the workings can be checked by hand
const money = (v) => (isFinite(v) ? `${v < 0 ? "−" : ""}$${fmtInt(Math.abs(Math.round(v)))}` : "–");

export function bindEcon(root) {
  const el = (id) => root.querySelector(`#${id}`);
  if (!S || !el("ge-ac")) return;
  const { D, ctx, list } = S;
  const draw = () => {
    const a = list[+el("ge-ac").value];
    const dsel = el("ge-dem").value, dm = ctx.demand;
    const demand = { obs: dm.observed, c: dm.central, lo: dm.lo, hi: dm.hi, none: null }[dsel];
    const fare = el("ge-fare").value === "" ? null : +el("ge-fare").value;
    const ratios = Object.fromEntries(["F", "J", "W"].map((c) => [c, +el(`ge-r${c}`).value || RATIO[c]]));
    const r = compute(D, { dist: ctx.dist, seats: a.seats, cabins: a.cabins, hull: a.hull_seats, weekly: +el("ge-wk").value,
      lf: +el("ge-lf").value / 100, demand, fareY: fare, ratios, ulrExtra: (+el("ge-ulr").value || 0) / 100 });
    el("ge-wk-out").textContent = el("ge-wk").value;
    el("ge-lf-out").textContent = `${el("ge-lf").value}%`;
    root.querySelector(".ge-ratios").hidden = !a.cabins || Object.keys(a.cabins).length === 1;
    const multi = Object.keys(r.cabins).length > 1;
    const fares = Object.entries(r.cabins).map(([c, n]) => `${n} ${CABIN[c]} at ${money(r.Y * r.weight(c))}`).join("; ");
    const rows = [
      ["Airborne hours a flight", r.hrs.toFixed(1), `${D.meta.airtime.c.toFixed(2)} + ${D.meta.airtime.k.toFixed(5)} × ${fmtInt(ctx.dist)} mi (fitted on US flights)`],
      ["Cost per airborne hour", money(r.cph), `Form 41 curve for a ${r.hull}-seat airframe${r.hull !== r.seats ? ` (this one is fitted with ${r.seats})` : ""} × ${r.oh.bf.toFixed(2)} overhead level`],
      ["Flying cost a flight", money(r.fly), `hours × cost per hour${r.ulr ? ` × ${(1 + r.ulr).toFixed(2)} (over 16 hours)` : ""}`],
      ["Seat overheads a flight", money(r.seatOh), `${r.seats} seats × ($${r.oh.seat.toFixed(2)} + $${r.oh.asm.toFixed(4)} × ${fmtInt(ctx.dist)} mi)`],
      ["Passengers a flight", fmtInt(r.paxFl), `${fmtPct(r.lfEff)} of ${r.seats} seats${r.paxYr < r.wanted - 1 ? " (limited by travellers available)" : ""}`],
      ["Passenger costs a flight", money(r.paxFl * r.oh.pax), `passengers × $${r.oh.pax.toFixed(2)}`],
      ["Total cost a flight (one way)", money(r.costFl), "sum of the three"],
      ["Cost per seat flown", money(r.costFl / r.seats), "total ÷ seats"],
      [multi ? "Break-even economy fare" : "Break-even average fare", money(r.beY), multi ? `cost ÷ (seats filled × fare-weighted seats ${r.W.toFixed(0)})` : "cost ÷ passengers"],
      ...(multi ? [["Break-even fares by cabin", "", Object.entries(r.cabins).map(([c, n]) => `${CABIN[c]} ${money(r.beY * r.weight(c))}`).join(", ")]] : []),
      ["Fares used", "", fare == null ? "break-even (type a fare to test your own)" : fares],
      ["Average fare per passenger", money(r.avgFare), "revenue ÷ passengers"],
      ["Break-even seats filled at these fares", r.beLf > 1 || r.beLf < 0 ? "more than every seat" : fmtPct(r.beLf), "fixed cost ÷ (fare-weighted seats × fare − seats × passenger cost)"],
      ["Flights a year", fmtInt(r.flights), `${el("ge-wk").value} round trips × 2 × 52`],
      ["Revenue a year", money(r.revYr), "revenue a flight × flights"],
      ["Cost a year", money(r.costYr), "cost a flight × flights"],
      ["Result a year", `<span class="${r.revYr - r.costYr >= 0 ? "pos" : "negv"}">${money(r.revYr - r.costYr)}</span>`, fare == null ? "zero by construction at break-even" : "revenue − cost"],
    ];
    el("ge-out").innerHTML = `<table class="carrier-table workings"><thead><tr><th>Step</th><th class="n">Value</th><th>How</th></tr></thead><tbody>${
      rows.map(([k, v, h]) => `<tr><td>${esc(k)}</td><td class="n">${v}</td><td class="small">${esc(h)}</td></tr>`).join("")}</tbody></table>`;
  };
  const reset = () => {
    el("ge-ac").value = String(list.indexOf(S.def));
    el("ge-wk").value = "7"; el("ge-lf").value = "80"; el("ge-fare").value = ""; el("ge-ulr").value = "10";
    el("ge-dem").selectedIndex = 0;
    for (const c of ["F", "J", "W"]) el(`ge-r${c}`).value = RATIO[c];
    draw();
  };
  root.querySelectorAll("#ge-ac, #ge-wk, #ge-lf, #ge-dem, #ge-fare, #ge-ulr, .ge-ratios input").forEach((n) => n.addEventListener("input", draw));
  el("ge-reset").addEventListener("click", reset);
  draw();
}
