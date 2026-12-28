// Airline view: network map + launch / cut / timing lists + monthly detail.
import { MapView } from "./geo.js";
import { downloadWorkbook, flownBase, newBase } from "./workbook.js";
import { CSV_BTN, bindCSV, breakEvenLf, esc, poss, fmtInt, fmtMoney, fmtPct, fmtSignedPct, hideTip, MONTHS, pairSeason, showTip } from "./util.js";

let map, D, loadBrand, state = { brand: null, tab: "launch", data: null, selected: null };

export async function initAirlines(data, loader) {
  D = data;
  loadBrand = loader;
  map = await new MapView(document.getElementById("airline-map"), { kind: "us" }).init();
  const picker = document.getElementById("airline-picker");
  const airlines = [...D.meta.airlines].sort((a, b) => b.pax - a.pax);
  picker.innerHTML = airlines.map((a) =>
    `<button role="tab" aria-selected="false" data-brand="${a.brand}">${esc(a.name)}</button>`).join("");
  picker.addEventListener("click", (e) => {
    const b = e.target.closest("button")?.dataset.brand;
    if (b) select(b);
  });
  document.querySelector(".airlines .tabs").addEventListener("click", (e) => {
    const t = e.target.closest("button")?.dataset.tab;
    if (!t) return;
    state.tab = t;
    document.querySelectorAll(".airlines .tabs button").forEach((x) => x.setAttribute("aria-selected", x.dataset.tab === t));
    renderList();
    drawMap();
  });
  const ended = Object.keys(D.meta.ended_brands || {});
  document.getElementById("airlines-sub").textContent =
    `Based on every domestic flight from ${D.meta.windows.live}. Launch and cut picks come from a model trained on what airlines actually did two years after each snapshot.` +
    (ended.length ? ` ${ended.map((b) => ({ HA: "Hawaiian (merged into Alaska)", NK: "Spirit" }[b] || b)).join(" and ")} stopped reporting flights during the window, so they have no picks.` : "") +
    (ended.includes("HA") ? " Hawaiian's own flights up to Dec 2025 are not on Alaska's page (Alaska's Form 41 leaves them out too), so former Hawaiian routes show about 9 months, not 12." : "");
  await select(airlines[0].brand);
}

async function select(brand) {
  state.brand = brand;
  state.selected = null;
  document.querySelectorAll("#airline-picker button").forEach((x) => x.setAttribute("aria-selected", x.dataset.brand === brand));
  state.data = await loadBrand(brand);
  renderSummary();
  renderList();
  drawMap(true);
  document.getElementById("route-detail").hidden = true;
}

function renderSummary() {
  const s = state.data.summary;
  const opm = s.reported_rev ? (s.reported_rev - s.reported_exp) / s.reported_rev : null;
  document.getElementById("airline-summary").innerHTML = `
    <div class="stat"><div class="v">${fmtInt(s.routes)}</div><div class="l">regular domestic routes</div></div>
    <div class="stat"><div class="v">${fmtInt(s.pax / 1e6)}M</div><div class="l">passengers a year</div></div>
    <div class="stat"><div class="v">${fmtPct(opm, 1)}</div><div class="l">domestic operating margin, as reported (${esc(s.pl_source.replace("Form 41 P-1.2 ", "").replace(/(\d{4})(\d)/g, "$1 Q$2"))})</div></div>
    <div class="stat"><div class="v">${fmtInt(s.losing_routes)}</div><div class="l">routes estimated to lose money</div></div>`;
}

function rowsFor(tab) {
  const d = state.data;
  if (tab === "launch") return d.launch;
  if (tab === "cut") return d.cut;
  if (tab === "timing") {
    return d.routes.filter((r) => r.trim && r.mpct != null && r.margin_m)
      .map((r) => ({ ...r, lost: r.margin_m.filter((m) => m < 0).reduce((s, m) => s - m, 0) }))
      .filter((r) => r.lost > 0 && r.margin > 0)  // profitable overall, losing in some months
      .sort((a, b) => b.lost - a.lost).slice(0, 25);
  }
  return d.routes.slice(0, 60);
}

function renderList() {
  const el = document.getElementById("rec-list");
  const rows = rowsFor(state.tab);
  const name = state.data.summary.name;
  const notes = {
    launch: `Routes ${esc(name)} does not fly today, ranked by how likely an airline in its position is to launch them, among routes estimated to make money. Figures are estimates for a typical schedule.`,
    cut: `Routes ${esc(name)} flies today, ranked by risk of being dropped within two years.`,
    timing: `Routes that make money overall but lose it in some months. Trimming those months is often better than cutting the route.`,
    network: `${esc(poss(name))} busiest routes with estimated economics.`,
  };
  // the list scrolls, so its download sits at the top, under the note
  let html = `<p class="rec-note">${notes[state.tab]}</p>${rows.length ? `<p class="more-row csv-top">${CSV_BTN}</p>` : ""}`;
  rows.forEach((r, i) => {
    const key = `${r.a}-${r.b}`;
    let right = "", why = "";
    if (state.tab === "launch") {
      right = `<span class="${r.margin >= 0 ? "pos" : "negv"}">${fmtMoney(r.margin)}</span><small>est. margin / yr</small>`;
      why = `${r.reasons.join("; ")}${r.season ? ` · ${r.season}` : ""}${r.resume ? " · resumption" : ""}`;
    } else if (state.tab === "cut") {
      right = `<span class="${r.margin >= 0 ? "pos" : "negv"}">${fmtMoney(r.margin)}</span><small>${fmtPct(r.lf)} seats filled</small>`;
      why = `${r.reasons.join("; ")}${r.season ? ` · ${r.season}` : ""}`;
    } else if (state.tab === "timing") {
      right = `<span class="negv">${fmtMoney(-r.lost)}</span><small>lost in weak months</small>`;
      why = `Trim ${r.trim}. Full-year margin ${fmtMoney(r.margin)}.`;
    } else {
      right = `<span class="${r.margin >= 0 ? "pos" : "negv"}">${fmtMoney(r.margin)}</span><small>${fmtInt(r.pax)} passengers</small>`;
      why = `${fmtPct(r.lf)} seats filled · ${r.season || ""}`;
    }
    html += `<button class="rec${state.selected === key ? " on" : ""}" data-key="${key}">
      <span class="rank">${i + 1}</span><span class="name">${esc(r.a)}–${esc(r.b)}</span>
      <span class="num">${right}</span><span class="why">${esc(why)}</span></button>`;
  });
  if (!rows.length) html += `<p class="rec-note">Nothing to show here.</p>`;  el.innerHTML = html;
  // the download: the rows this list shows, values unformatted
  const pair = [["airline", () => name], ["from", "a"], ["to", "b"], ["distance_mi", "dist"]];
  const CSV = {
    launch: [...pair, ["launch_score", "prob"], ["est_margin_usd_a_year", "margin"], ["margin_share", "mpct"], ["chance_of_profit", "p_profit"],
      ["passengers_a_year", "pax"], ["seats_a_year", "seats"], ["round_trips_a_week", "weekly"], ["fare_usd", "fare"], ["revenue_usd", "rev"], ["cost_usd", "cost"],
      ["seats_filled_share", "lf"], ["break_even_share", "be_lf"], ["break_even_fare_usd", "be_fare"], ["margin_per_air_hour_usd", "mph"],
      ["season", "season"], ["resumption", (r) => (r.resume ? 1 : 0)], ["reasons", (r) => r.reasons.join("; ")]],
    cut: [...pair, ["cut_score", "prob"], ["est_margin_usd_a_year", "margin"], ["margin_share", "mpct"], ["passengers_a_year", "pax"],
      ["seats_filled_share", "lf"], ["revenue_usd", "rev"], ["cost_usd", "cost"], ["season", "season"], ["reasons", (r) => r.reasons.join("; ")]],
    timing: [...pair, ["lost_in_weak_months_usd", "lost"], ["full_year_margin_usd", "margin"], ["trim", "trim"]],
    network: [...pair, ["action", "act"], ["est_margin_usd_a_year", "margin"], ["margin_share", "mpct"], ["passengers_a_year", "pax"], ["seats_a_year", "seats"],
      ["seats_filled_share", "lf"], ["break_even_share", "be"], ["fare_usd", "fare"], ["revenue_usd", "rev"], ["cost_usd", "cost"], ["season", "season"]],
  };
  bindCSV(el, `${state.brand}-${state.tab === "network" ? "busiest" : state.tab}`, CSV[state.tab] || CSV.network, rows);
  el.onclick = (e) => {
    const k = e.target.closest(".rec")?.dataset.key;
    if (k) focusRoute(k);
  };
}

function aptOf(i) { return D.apt.get(i); }

function drawMap(refit = false) {
  const d = state.data;
  map.gLines.selectAll("*").remove();
  map.gTop.selectAll("*").remove();
  map.gLabels.selectAll("*").remove();
  map.clearRenderers();
  const net = d.routes.filter((r) => aptOf(r.a) && aptOf(r.b));
  const maxPax = d3.max(net, (r) => r.pax) || 1;
  const recs = (state.tab === "launch" ? d.launch : state.tab === "cut" ? d.cut : state.tab === "timing" ? rowsFor("timing") : [])
    .filter((r) => aptOf(r.a) && aptOf(r.b));
  const cls = state.tab === "launch" ? "rec-launch" : "rec-cut";
  const ls = (r) => map.line(aptOf(r.a), aptOf(r.b));
  const netSel = map.gLines.selectAll("path.net").data(net).join("path").attr("class", "net")
    .attr("stroke-width", (r) => 0.4 + 1.8 * Math.sqrt(r.pax / maxPax)).attr("opacity", recs.length ? 0.35 : 0.7);
  const recSel = map.gTop.selectAll("path.rec").data(recs).join("path").attr("class", `rec ${cls}`)
    .attr("stroke-dasharray", state.tab === "launch" ? "5 3" : null);
  const hitSel = map.gTop.selectAll("path.hit").data(recs.length ? recs : net).join("path").attr("class", "hit");
  // airports: the brand's bases, sized by departures
  const apts = Object.entries(D.pairs.brand_apts[state.brand] || {}).filter(([i]) => aptOf(i));
  const maxDep = d3.max(apts, ([, v]) => v) || 1;
  const big = apts.filter(([, v]) => v / maxDep > 0.12);
  const dots = map.gTop.selectAll("circle").data(apts).join("circle").attr("class", "apt")
    .attr("r", ([, v]) => 1.5 + 5 * Math.sqrt(v / maxDep));
  const labs = map.gLabels.selectAll("text").data(big).join("text").attr("class", "apt-label").text(([i]) => i);
  hitSel.on("mousemove", (e, r) => showTip(e, tipHtml(r))).on("mouseleave", hideTip)
    .on("click", (e, r) => focusRoute(`${r.a}-${r.b}`));
  map.onRender(() => {
    netSel.attr("d", (r) => map.path(ls(r)));
    recSel.attr("d", (r) => map.path(ls(r)));
    hitSel.attr("d", (r) => map.path(ls(r)));
    dots.attr("transform", ([i]) => `translate(${map.projection([aptOf(i).lon, aptOf(i).lat])})`);
    labs.attr("transform", ([i]) => {
      const [x, y] = map.projection([aptOf(i).lon, aptOf(i).lat]);
      return `translate(${x + 6},${y - 6})`;
    });
  });
  if (refit) {
    // fit to the lower 48 plus any airport carrying >2% of the brand's departures
    const pts = apts.filter(([, v]) => v / maxDep > 0.02).map(([i]) => [aptOf(i).lon, aptOf(i).lat]);
    map.fitTo({ type: "MultiPoint", coordinates: pts.length ? pts : [[-125, 25], [-67, 49]] }, 700);
  } else {
    map.render();
  }
}

function tipHtml(r) {
  const parts = [`<b>${esc(r.a)}–${esc(r.b)}</b>`];
  if (r.prob != null && state.tab === "launch") parts.push(`Est. ${fmtInt(r.pax)} passengers/yr`, `Est. margin ${fmtMoney(r.margin)}`, esc(r.season || ""));
  else parts.push(`${fmtInt(r.pax)} passengers/yr`, `${fmtPct(r.lf)} seats filled`, `Est. margin ${fmtMoney(r.margin)} (${fmtPct(r.mpct)})`);
  return parts.join("<br>");
}

function focusRoute(key) {
  state.selected = key;
  renderList();
  const [a, b] = key.split("-");
  map.gLines.selectAll("path.net").classed("focus", (r) => r.a === a && r.b === b);
  map.gTop.selectAll("path.rec").classed("focus", (r) => r.a === a && r.b === b).classed("dim", (r) => !(r.a === a && r.b === b));
  const r = state.data.routes.find((x) => x.a === a && x.b === b);
  const l = state.data.launch.find((x) => x.a === a && x.b === b);
  const c = state.data.cut.find((x) => x.a === a && x.b === b);
  renderDetail(a, b, r, l, c);
}

function renderDetail(a, b, r, l, c) {
  const el = document.getElementById("route-detail");
  const name = state.data.summary.name;
  const A = aptOf(a), B = aptOf(b);
  let left = `<div><h3>${esc(a)}–${esc(b)}: ${esc(A?.c || "")} to ${esc(B?.c || "")}</h3>`;
  if (l) {
    left += `<p>${esc(name)} does not fly this today. If it did, Route Radar estimates <b>${fmtInt(l.pax)}</b> passengers a year, <b>${fmtMoney(l.rev)}</b> revenue and <b>${fmtMoney(l.margin)}</b> operating margin (${fmtPct(l.mpct)}).</p>
      <p>Per seat, one way: average fare <b>${fmtMoney(l.fare)}</b>, cost <b>${fmtMoney(l.cps)}</b>, so ${fmtPct(l.be_lf)} of seats must sell to break even; expected ${fmtPct(l.lf)} on ${l.weekly >= 7 ? (l.weekly / 7).toFixed(1) + " round trips a day" : l.weekly.toFixed(1) + " round trips a week"}. Break-even fare at the airline's usual load factor: ${fmtMoney(l.be_fare)}.</p>
      <p>Why: ${esc(l.reasons.join("; "))}.</p><p>${esc(l.season ? "Timing: " + l.season + "." : "")} ${l.peak ? `Demand peaks ${esc(l.peak)}.` : ""}</p>
      <p class="small">Today ${fmtInt(l.od / 365)} people a day travel between these airports; ${fmtInt(l.comp)} airlines fly it nonstop.</p>`;
  } else if (r) {
    left += actionReason(r, name);
    left += `<p>${fmtInt(r.pax)} passengers a year, ${fmtPct(r.lf)} of seats filled. Estimated revenue <b>${fmtMoney(r.rev)}</b>, cost <b>${fmtMoney(r.cost)}</b>, margin <b class="${r.margin >= 0 ? "pos" : "negv"}">${fmtMoney(r.margin)}</b> (${fmtPct(r.mpct)}).</p>`;
    if (r.pax && r.lf && r.rev && r.cost) {
      const seats = r.pax / r.lf, fare = r.rev / r.pax, cps = r.cost / seats;
      const pc = D.meta.brand_profile[state.brand]?.ind_pax || 0;
      const be = breakEvenLf(cps, fare, r.lf, pc);
      left += `<p>Per seat, one way: average fare <b>${fmtMoney(fare)}</b>, cost <b>${fmtMoney(cps)}</b>. Break-even needs ${be > 1 ? "more than every seat" : fmtPct(be)} sold; it fills ${fmtPct(r.lf)}. ${r.margin < 0 ? `To break even at today's load it needs about ${fmtMoney(cps / r.lf - fare)} more per passenger${be <= 1 ? `, or ${fmtInt(Math.max(be * seats - r.pax, 0))} more passengers a year` : ""}.` : ""}</p>`;
    }
    if (c) left += `<p>Cut risk: ${esc(c.reasons.join("; "))}. Passengers ${fmtSignedPct(c.yoy)} on last year.</p>`;
    left += `<p>Timing: ${esc(r.season || "")}.</p><p class="small">Fares ${r.src === "tickets" ? "from the ticket sample on this route" : "estimated from the airline's fare curve (thin ticket sample)"}. ${r.reg > 0.5 ? "Flown mostly by a regional partner." : ""}</p>`;
  }
  if (r || l) left += `<p><button type="button" class="btn-quiet" id="dl-xlsx">Download the workings (Excel)</button> <span class="small">Change the fare, schedule, aircraft or cost rates; every result is a formula.</span></p>`;
  left += `</div>`;
  let right = "";
  if (r) right = `<div class="month-chart"><h3>Estimated margin by month</h3>${marginChart(r)}<h3 style="margin-top:14px">Seats filled by month</h3>${lfChart(r)}</div>`;
  else if (l) {
    const s = pairSeason(A, B);
    if (s) right = `<div class="month-chart"><h3>Demand at both ends by month</h3>${indexChart(s.idx)}</div>`;
  }
  el.innerHTML = left + right;
  el.hidden = false;
  const btn = el.querySelector("#dl-xlsx");
  if (btn) btn.addEventListener("click", () => {
    const prof = D.meta.brand_profile[state.brand];
    const base = r && !l ? flownBase(r, prof) : newBase({ ...l, gauge: l.gauge, weekly: l.weekly }, prof, D.meta);
    btn.disabled = true;
    downloadWorkbook({
      airline: name, code: state.brand, a, b, from: A?.c || a, to: B?.c || b, kind: r && !l ? "flown" : "new",
      window: D.meta.windows.live, base,
      months: r && !l ? r.pax_m.map((p, i) => ({ pax: p, seats: r.seats_m?.[i], margin: r.margin_m[i] })) : null,
      notes: r && !l ? [`Route Radar's action for this route: ${r.act || "n/a"}.`] : [`Launch likelihood score ${fmtPct(l.prob, 1)}. Reasons: ${l.reasons.join("; ")}.`],
    }).catch((e) => { btn.textContent = `Download failed: ${e.message}`; }).finally(() => { btn.disabled = false; });
  });
}

// One action per flown route, with the numbers behind it (rules in economics.route_action).
const ACTION_NAME = { Keep: "Keep", Trim: "Trim some months", Reprice: "Reprice", Cut: "Cut", Watch: "Watch", EAS: "Subsidized (EAS)" };
function actionReason(r, name) {
  if (!r.act) return "";
  const be = r.be, fill = fmtPct(r.lf), beTxt = be > 1 ? "more than every seat" : fmtPct(be);
  const losing = r.margin_m.map((v, i) => (v < 0 && (r.seats_m?.[i] || 0) > 0 ? MONTHS[i] : null)).filter(Boolean);
  const lossM = d3.sum(r.margin_m.filter((v) => v < 0));
  const flown = (r.seats_m || []).filter((v) => v > 0).length || 12;
  const usual = D.meta.brand_profile[state.brand]?.med_lf;
  let why;
  switch (r.act) {
    case "Keep": why = `Makes money in every month it flies: it fills ${fill} of seats and needs ${beTxt} to break even.`; break;
    case "Trim": why = `Makes ${fmtMoney(r.margin)} over the year but loses ${fmtMoney(-lossM)} in ${losing.join(", ")}. Flying less in those months keeps most of the profit and removes most of the loss.`; break;
    case "Reprice": why = `Fills ${fill} of seats, at least ${poss(name)} usual ${fmtPct(usual)}, yet loses ${fmtMoney(-r.margin)} a year: it needs ${beTxt} sold at today's average fare of ${fmtMoney(r.rev / r.pax)}. The seats sell; the fare is too low for what the route costs.`; break;
    case "Cut": why = `Loses money in all ${flown} months it flies (${fmtMoney(-r.margin)} a year). It fills ${fill} but needs ${beTxt}, its connecting passengers bring only ${fmtMoney(r.bey || 0)} to other flights, and the cut model ranks it in ${poss(name)} top quarter. That holds under all four ways of splitting ${poss(name)} overhead costs.`; break;
    case "Watch": why = `Loses ${fmtMoney(-r.margin)} a year (fills ${fill}, needs ${beTxt}) but does not meet every cut test: ${[
      losing.length < flown ? `it makes money in ${flown - losing.length} months` : null,
      (r.bey || 0) >= -r.margin ? `its connecting passengers bring ${fmtMoney(r.bey)} to other flights, more than the loss` : null,
      be < r.lf + D.meta.action_rules.cut_lf_gap ? "break-even is within 10 points of what it fills" : null,
      r.cv > 0 && r.cv < 4 ? `it is a cut under ${r.cv} of 4 ways of splitting overhead costs, not all` : null,
    ].filter(Boolean).join("; ") || "the cut model does not rank it high"}.`; break;
    case "EAS": why = `The DOT pays ${fmtMoney(r.sub)} a year under Essential Air Service for this route. Before the subsidy it ${r.margin >= 0 ? "makes" : "loses"} ${fmtMoney(Math.abs(r.margin))}; after it, ${fmtMoney(r.margin + r.sub)}.`; break;
    default: why = "";
  }
  const conn = r.conn > 0.05 ? ` ${fmtPct(r.conn)} of its passengers connect; their other flights earn ${fmtMoney(r.bey)} a year.` : "";
  return `<p class="callout"><span class="act act-${r.act}">${ACTION_NAME[r.act] || r.act}</span> ${esc(why)}${esc(conn)}</p>`;
}

function marginChart(r) {
  const w = 520, h = 190, m = { l: 52, r: 8, t: 8, b: 22 };
  const vals = r.margin_m.map((v) => v ?? 0);
  const ext = d3.max(vals.map(Math.abs)) || 1;
  const y = d3.scaleLinear().domain([-ext, ext]).nice().range([h - m.b, m.t]);
  const x = d3.scaleBand().domain(d3.range(12)).range([m.l, w - m.r]).padding(0.25);
  const ticks = y.ticks(4);
  let s = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Estimated operating margin by month">`;
  s += ticks.map((t) => `<g class="grid"><line x1="${m.l}" x2="${w - m.r}" y1="${y(t)}" y2="${y(t)}"/></g><text x="${m.l - 6}" y="${y(t) + 4}" text-anchor="end" font-size="11" fill="#4d5f78">${fmtMoney(t)}</text>`).join("");
  s += `<line x1="${m.l}" x2="${w - m.r}" y1="${y(0)}" y2="${y(0)}" stroke="#c2c2c2"/>`;
  vals.forEach((v, i) => {
    const y0 = y(0), y1 = y(v);
    const top = Math.min(y0, y1), hh = Math.max(1, Math.abs(y1 - y0));
    const flown = (r.pax_m[i] || 0) > 0;
    s += `<rect x="${x(i)}" y="${top}" width="${x.bandwidth()}" height="${hh}" rx="3" fill="${!flown ? "#e7e7e7" : v >= 0 ? "#2370cd" : "#dc3c3d"}"><title>${MONTHS[i]}: ${flown ? fmtMoney(v) : "not flown"}</title></rect>`;
    s += `<text x="${x(i) + x.bandwidth() / 2}" y="${h - 6}" text-anchor="middle" font-size="11" fill="#4d5f78">${MONTHS[i][0]}</text>`;
  });
  return s + `</svg><p class="small">Blue: estimated profit. Red: estimated loss. Gray: not flown.</p>`;
}

function lfChart(r) {
  const w = 520, h = 120, m = { l: 52, r: 8, t: 8, b: 22 };
  const x = d3.scaleBand().domain(d3.range(12)).range([m.l, w - m.r]).padding(0.25);
  const y = d3.scaleLinear().domain([0.4, 1]).range([h - m.b, m.t]);
  let s = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Share of seats filled by month">`;
  [0.5, 0.75, 1].forEach((t) => { s += `<g class="grid"><line x1="${m.l}" x2="${w - m.r}" y1="${y(t)}" y2="${y(t)}"/></g><text x="${m.l - 6}" y="${y(t) + 4}" text-anchor="end" font-size="11" fill="#4d5f78">${t * 100}%</text>`; });
  const pts = r.lf_m.map((v, i) => (v == null ? null : [x(i) + x.bandwidth() / 2, y(Math.max(0.4, v)), v, i])).filter(Boolean);
  s += `<path d="${d3.line()(pts.map((p) => [p[0], p[1]]))}" fill="none" stroke="#257de0" stroke-width="2"/>`;
  s += pts.map((p) => `<circle cx="${p[0]}" cy="${p[1]}" r="4" fill="#257de0" stroke="#fff" stroke-width="2"><title>${MONTHS[p[3]]}: ${fmtPct(p[2])}</title></circle>`).join("");
  d3.range(12).forEach((i) => { s += `<text x="${x(i) + x.bandwidth() / 2}" y="${h - 6}" text-anchor="middle" font-size="11" fill="#4d5f78">${MONTHS[i][0]}</text>`; });
  return s + "</svg>";
}

function indexChart(idx) {
  const w = 520, h = 150, m = { l: 52, r: 8, t: 8, b: 22 };
  const x = d3.scaleBand().domain(d3.range(12)).range([m.l, w - m.r]).padding(0.25);
  const y = d3.scaleLinear().domain([0, Math.max(1.4, d3.max(idx))]).range([h - m.b, m.t]);
  let s = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Demand index by month">`;
  s += `<line x1="${m.l}" x2="${w - m.r}" y1="${y(1)}" y2="${y(1)}" stroke="#c2c2c2" stroke-dasharray="3 3"/><text x="${m.l - 6}" y="${y(1) + 4}" text-anchor="end" font-size="11" fill="#4d5f78">avg</text>`;
  idx.forEach((v, i) => {
    s += `<rect x="${x(i)}" y="${y(v)}" width="${x.bandwidth()}" height="${y(0) - y(v)}" rx="3" fill="${v >= 1 ? "#257de0" : "#9dc8f7"}"><title>${MONTHS[i]}: ${(v * 100).toFixed(0)}% of an average month</title></rect>`;
    s += `<text x="${x(i) + x.bandwidth() / 2}" y="${h - 6}" text-anchor="middle" font-size="11" fill="#4d5f78">${MONTHS[i][0]}</text>`;
  });
  return s + `</svg>`;
}
