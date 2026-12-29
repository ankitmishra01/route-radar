// Route Radar: bootstrap, Route Checker wiring, backtest + method sections.
import { MapView } from "./geo.js";
import { SRC_NAME, US_CODES, oddsText, roundPax as roundEst, bindWhatIf, checkRoute, airPath, airAreas, exploreFrom, exploreGlobal, exploreGlobalHtml, exploreGlobalTip, exploreHtml, exploreTip, resolveAirport, routeSummary } from "./checker.js";
import { bindCombo } from "./combo.js";
import { METRO, buildIndex } from "./search.js";
import { initAirlines } from "./airlines.js";
import { initNational } from "./national.js";
import { initMarket } from "./market.js";
import { initForecast } from "./forecast.js";
import { initExplore, relatedLinks } from "./explore.js";
import { initCanada } from "./canada.js";
import { initUltra } from "./ultra.js";
import { initAbout, initValidation } from "./report.js";
import { airLine, loadAirspace } from "./airspace.js";
import { periodText, fmtYm } from "./global.js";
import { CSV_BTN, bindCSV, chanceCell, cityName, esc, fmtInt, fmtMi, fmtMoney, fmtPct, hideTip, poss, showTip, getJSON, clipLongTables } from "./util.js";

/** The months behind a source's count in a file with "windows" (India: domestic or international). */
function whenOf(D, obj, src, a, b) {
  let w = obj.windows?.[src];
  if (w && !("start" in w)) w = D.apt.get(a)?.co === "IN" && D.apt.get(b)?.co === "IN" ? w.dom : w.intl;
  return periodText(w, obj.year);
}
const LATEST = "the latest 12 months each source has published";
const WIN_NAME = { T100: "US", CAA: "UK", ANAC: "Brazil", BITRE: "Australia", TWCAA: "Taiwan", ESTAT: "Eurostat" };
/** " (US: the 12 months to Sep 2026; ...)" from meta.global.windows; refreshed every six months. */
function winList(D) {
  const w = D.meta.global?.windows;
  if (!w) return "";
  const parts = Object.entries(WIN_NAME).filter(([k]) => w[k]).map(([k, n]) => `${n}: ${periodText(w[k])}${k === "ESTAT" ? ", its newest route tables" : ""}`);
  if (w.DGCA?.intl) parts.push(`India international: ${periodText(w.DGCA.intl)}`);
  if (w.DGCA?.dom) parts.push(`India domestic: ${periodText(w.DGCA.dom)}`);
  return ` (${parts.join("; ")}; refreshed every January and July)`;
}

const brandCache = new Map();
const loadBrand = (b) => {
  if (!brandCache.has(b)) brandCache.set(b, d3.json(`data/brands/${b}.json`));
  return brandCache.get(b);
};

// First paint needs only meta, plus the airport table (data/airports.json, ~0.6 MB) on pages that
// draw or name airports from it (apts). The global airport table (~0.55 MB) that ranks search
// results loads on the first focus of a search box or the first check: reading D.searchReady
// starts it. The US pair, international and Canada–US files (~2.5 MB) load only when a US or
// Canadian airport is checked or a US section needs them: reading D.ready starts them (D.tbReady,
// the Canada–US file alone).
async function loadData({ apts = false } = {}) {
  const D = { served: new Set(), apt: new Map(), airports: null };
  // country names for every ISO code (the BTS names cover only countries with US flights)
  const dn = new Intl.DisplayNames(["en"], { type: "region" });
  D.countryName = new Proxy({}, { get: (_, code) => { try { return dn.of(String(code)); } catch { return String(code); } } });
  let aptP = null;
  D.loadApts = () => (aptP ||= d3.json("data/airports.json").then((airports) => {
    Object.assign(D, { airports, apt: new Map(airports.map((a) => [a.i, a])) });
    // search works at once; the global table (airport sizes) then ranks each city's main airport first
    D.searchIndex = buildIndex(airports, null, (c) => D.countryName[c]);
    return D;
  }));
  const [meta] = await Promise.all([d3.json("data/meta.json"), apts ? D.loadApts() : null]);
  D.meta = meta;
  let srch = null;
  Object.defineProperty(D, "searchReady", { get: () => (srch ||= D.loadApts()
    .then(() => getJSON("data/global/airports.json"))
    .then((g) => { D.searchIndex = buildIndex(D.airports, g, (c) => D.countryName[c]); })
    .catch(() => {})) });
  let tbP = null;
  Object.defineProperty(D, "tbReady", { get: () => (tbP ||= Promise.all([getJSON("data/transborder.json"), D.loadApts()])
    .then(([tb]) => { D.tb = tb; return D; })) });
  let us = null;
  Object.defineProperty(D, "ready", { get: () => (us ||= Promise.all([d3.json("data/pairs.json"), d3.json("data/intl.json"),
    getJSON("data/transborder.json"), d3.json("data/canada_airports.json"), D.loadApts()])
    .then(([pairs, intl, tb, caApts]) => {
      Object.assign(D, { pairs, intl, tb, caApts });
      const ci = Object.fromEntries(pairs.cols.map((c, i) => [c, i]));
      D.pairIndex = new Map(pairs.rows.map((r) => [`${r[ci.a]}-${r[ci.b]}`,
        { od: r[ci.od], mkt: r[ci.mkt], ns: r[ci.ns], fare: r[ci.fare], gc: r[ci.gc], grav: r[ci.grav], nb: r[ci.nb], ps: r[ci.ps] }]));
      D.prevSet = Object.fromEntries(Object.entries(pairs.prev).map(([b, v]) => [b, new Set(v)]));
      D.served = new Set(Object.values(pairs.brand_apts).flatMap((o) => Object.keys(o)));
      D.intlApts = new Set(intl.flatMap((r) => [r[0], r[1]]));
      D.tbRoutes = new Map(tb.routes.rows.map((r) => [`${r[0]}-${r[1]}`, r]));
      D.tbRank = new Map(Object.entries(tb.scores).sort((x, y) => y[1][0] - x[1][0] || (x[0] < y[0] ? -1 : 1)).map(([k], i) => [k, i + 1]));
      return D;
    })) });
  // US airline data is needed only when the US or Canada is on the route
  D.needsUS = (...apts) => apts.some((a) => a && (US_CODES.has(a.co) || a.co === "CA"));
  return D;
}

async function initChecker(D) {
  const map = await new MapView(document.getElementById("checker-map"), { kind: "world" }).init();
  const panel = document.getElementById("verdict");
  const from = document.getElementById("from"), to = document.getElementById("to");
  const exploreBtn = document.getElementById("explore-btn");
  let busy = 0;
  function exploreAirport(code) {
    exploreBtn.dataset.apt = code;
    document.getElementById("explore-apt").textContent = code;
    exploreBtn.hidden = false;
    exploreBtn.click();
  }
  for (const inp of [from, to]) {
    bindCombo(inp, () => D.searchIndex);
    inp.addEventListener("focus", () => D.searchReady, { once: true });  // rank results by airport size
  }
  // swap From and To; with only From filled, the button lists that airport's best new routes
  to.removeAttribute("required");
  const submitBtn = document.querySelector("#route-form button[type=submit]");
  const swap = document.createElement("button");
  Object.assign(swap, { type: "button", className: "swap", title: "Swap From and To", textContent: "⇅" });
  swap.setAttribute("aria-label", "Swap From and To");
  to.parentElement.append(swap);
  const syncBtn = () => { submitBtn.textContent = from.value.trim() && !to.value.trim() ? "Best new routes" : "Check route"; };
  swap.addEventListener("click", () => { [from.value, to.value] = [to.value, from.value]; syncBtn(); (from.value && to.value ? document.getElementById("route-form").requestSubmit() : from.focus()); });
  for (const inp of [from, to]) { inp.addEventListener("input", syncBtn); inp.addEventListener("change", syncBtn); }

  async function reveal(html) {
    panel.hidden = false;
    panel.classList.add("entering");
    panel.innerHTML = html;
    bindWhatIf(panel);
    panel.scrollTop = 0;
    requestAnimationFrame(() => requestAnimationFrame(() => panel.classList.remove("entering")));
  }

  async function run(A, B, { example = false } = {}) {
    const my = ++busy;
    map.gLines.selectAll("*").remove();
    map.dimNetwork(true);
    panel.classList.add("entering");
    let html = await checkRoute(D, A, B);
    if (A.i !== B.i) html += await relatedLinks(D, A, B);
    if (example) html = `<p class="example-note">Example: one of the model's top picks for a route no airline flies today. Pick any two airports to check your own.</p>` + html;
    else history.replaceState(null, "", `#check=${A.i}-${B.i}`);
    exploreBtn.hidden = false;
    document.getElementById("explore-apt").textContent = A.i;
    exploreBtn.dataset.apt = A.i;
    await map.course(A, B, { via: airPath(), areas: airAreas() });
    if (my === busy) reveal(html);
  }

  document.getElementById("route-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await D.searchReady;
    if (from.value.trim() && !to.value.trim()) {
      const A = resolveAirport(D, from.value);
      if (!A) { reveal(`<div class="route-name">Airport not found</div><p>Type a three-letter code such as NBO, or a city name such as Nairobi. “${esc(from.value)}” did not match.</p>`); return; }
      from.value = `${A.i} · ${A.c || ""}`;
      exploreAirport(A.i);
      return;
    }
    const A = resolveAirport(D, from.value), B = resolveAirport(D, to.value);
    if (D.needsUS(A, B)) await D.ready;
    if (!A || !B) {
      reveal(`<div class="route-name">Airport not found</div><p>Type a three-letter code such as JFK, or a city name such as Nashville.${!A ? ` “${esc(from.value)}” did not match.` : ""}${!B ? ` “${esc(to.value)}” did not match.` : ""}</p>`);
      return;
    }
    if (A.i === B.i) { reveal(`<div class="route-name">Pick two different airports</div>`); return; }
    from.value = `${A.i} · ${A.c || ""}`;
    to.value = `${B.i} · ${B.c || ""}`;
    run(A, B);
  });
  document.querySelector(".try").addEventListener("click", (e) => {
    const p = e.target.closest(".chip")?.dataset.pair;
    if (!p) return;
    const [a, b] = p.split("-");
    from.value = a; to.value = b;
    document.getElementById("route-form").requestSubmit();
  });
  exploreBtn.addEventListener("click", async () => {
    const apt = D.apt.get(exploreBtn.dataset.apt);
    if (D.needsUS(apt)) await D.ready;
    const my = ++busy;
    map.gTop.selectAll("*").remove();
    map.gLabels.selectAll("*").remove();
    map.clearRenderers();
    map.dimNetwork(true);
    // US airports: the airline model's launch picks; everywhere else: the global model
    const us = D.served.has(apt.i);
    const recs = us ? await exploreFrom(D, apt) : await exploreGlobal(D, apt);
    if (my !== busy) return;
    map.fan(apt, recs, "rec-launch", us ? exploreTip(D, apt) : exploreGlobalTip(D, apt));
    reveal(us ? exploreHtml(D, apt, recs) : exploreGlobalHtml(D, apt, recs));
  });

  // Opening view: the busiest routes in the world (published counts solid, estimates dashed)
  const net = await getJSON("data/global/network.json");
  const place = (a) => esc([a.c, D.countryName[a.co]].filter(Boolean).join(", "));
  const roundPax = (v) => fmtInt(v >= 1e6 ? Math.round(v / 1e5) * 1e5 : v >= 1e5 ? Math.round(v / 1e4) * 1e4 : Math.round(v / 1e3) * 1e3);
  const checkPair = (a, b) => { from.value = a; to.value = b; document.getElementById("route-form").requestSubmit(); };
  legend(net, exploreAirport, D);
  await map.fitWorld(0); // after the legend, so the map can keep clear of it
  map.network(net.rows, D.apt, {
    arc(e, l) {
      if (!e) return hideTip();
      const [a, b, pax, kind, x, lo, hi] = l.row;
      const head = `<b>${esc(a)}–${esc(b)}</b><br>${place(l.A)} to ${place(l.B)}`;
      const body = kind === "est"
        ? `<br><span class="tip-est">Estimated</span>: no published passenger count covers this pair, so the model puts it at ${lo != null ? `${roundPax(lo)}–${roundPax(hi)}` : `about ${roundPax(pax)}`} passengers a year. Many of these routes already fly.`
        : `<br>${fmtInt(pax)} passengers in ${esc(whenOf(D, net, x, a, b))}, counted by ${esc(SRC_NAME[x] || x)}.`;
      showTip(e, `${head}${body}<br><span class="tip-act">Click to check this route</span>`);
    },
    arcClick: (l) => { hideTip(); checkPair(l.row[0], l.row[1]); },
    hub(e, h) {
      if (!e) return hideTip();
      showTip(e, `<b>${esc(h.a.i)}</b> · ${place(h.a)}<br>${esc(h.a.n || "")}<br>${fmtInt(h.n)} of its routes on this map<br><span class="tip-act">Click for the likeliest new routes from ${esc(h.a.i)}</span>`);
    },
    hubClick: (h) => { hideTip(); exploreAirport(h.a.i); },
  });
  // a route or airport in the address: on load, and when a link on this page changes it
  // ("The best new routes from ..." under a check), scrolling back up to the checker
  const fromHash = (scroll) => {
    const m = location.hash.match(/^#check=([A-Z0-9]{3})-([A-Z0-9]{3})$/);
    const f = location.hash.match(/^#from=([A-Z0-9]{3})$/);
    if (m && D.apt.has(m[1]) && D.apt.has(m[2])) {
      from.value = m[1]; to.value = m[2];
      document.getElementById("route-form").requestSubmit();
    } else if (f && D.apt.has(f[1])) {
      from.value = f[1]; to.value = ""; syncBtn();
      exploreAirport(f[1]);
      to.focus({ preventScroll: true });
    } else return;
    if (scroll) document.getElementById("checker").scrollIntoView({ behavior: "smooth", block: "start" });
  };
  fromHash(false);
  window.addEventListener("hashchange", () => fromHash(true));
}

/** Map key: what the two line styles mean, with counts read from the data, plus the busiest
 * airports as buttons (the keyboard route to what a click on the map does). */
function legend(net, explore, D_) {
  const el = document.getElementById("map-legend");
  if (!el) return;
  const tot = new Map();
  for (const [a, b, pax] of net.rows) for (const c of [a, b]) tot.set(c, (tot.get(c) || 0) + pax);
  // the busiest airport in each part of the world, so the shortcuts are not all American
  const apt = (c) => D_.apt.get(c);
  const region = (a) => (a.lon < -30 ? (a.lat > 12 ? 0 : 1) : a.lon < 45 ? (a.lat > 36 || a.co === "ES" || a.co === "PT" ? 2 : 3) : a.lon < 63 ? 4 : a.lon < 92 ? 5 : a.lat > -10 ? 6 : 7);
  const best = new Map();
  for (const [c, p] of [...tot].sort((x, y) => y[1] - x[1])) { const a = apt(c); if (a && !best.has(region(a))) best.set(region(a), c); }
  const top = [...best].sort((x, y) => x[0] - y[0]).map(([, c]) => c);
  el.innerHTML = `<p class="lg-title">Busiest routes, latest 12 months</p>
    <p><svg width="28" height="8" aria-hidden="true"><line x1="1" y1="4" x2="27" y2="4" class="lg-pub"/></svg><span>${fmtInt(net.n_published)} with published passenger counts (US, UK, Europe, India, Brazil, Australia, Taiwan)</span></p>
    <p><svg width="28" height="8" aria-hidden="true"><line x1="1" y1="4" x2="27" y2="4" class="lg-est"/></svg><span>${fmtInt(net.n_estimated)} estimated, where no country publishes route data</span></p>
    <p class="lg-hint">${matchMedia("(hover: none)").matches ? "Tap a line to check the route, or an airport for its best new routes" : "Hover a line for its passengers; click it to check the route, or click an airport for its best new routes"}:
      ${top.map((c) => `<button type="button" class="lg-apt" data-apt="${esc(c)}">${esc(c)}</button>`).join(" ")}</p>`;
  el.addEventListener("click", (e) => { const c = e.target.closest(".lg-apt")?.dataset.apt; if (c) explore(c); });
  el.hidden = false;
}

/** Track record: dated picks frozen when published, scored as new DOT data arrives. */
async function initTrack(D) {
  const el = document.getElementById("track");
  const L = await getJSON("data/ledger/index.json").catch(() => null);
  if (!el || !L || !L.books.length) return;
  const names = Object.fromEntries(D.meta.airlines.map((a) => [a.brand, a.name]));
  const chip = (label, title, hit) => `<span class="pick${hit ? " hit" : ""}" title="${esc(title)}">${esc(label)}</span>`;
  el.innerHTML = L.books.map((b) => {
    const n = b.us.length + b.canada.length - (b.n_withdrawn || 0), hits = b.hits_us + b.hits_canada;
    const wd = b.canada.filter((p) => p.withdrawn);
    const wait = b.months_of_new_data === 0
      ? `No newer data yet: the US DOT publishes each month about three months later, so newer months start with the ${esc(nextLabel(b.data_through))} data; a pick needs three of them, so the earliest it can count is with the ${esc(ymLabel(b.data_through % 100 > 9 ? b.data_through + 91 : b.data_through + 3))} data.`
      : `${fmtInt(b.months_of_new_data)} month${b.months_of_new_data === 1 ? "" : "s"} of newer data checked, through ${esc(L.latest_data_label)}.`;
    const us = b.us.map((p) => chip(`${p.a}–${p.b}`, `${names[p.brand] || p.brand}, ${fmtPct(p.prob, 0)} launch score${p.launched ? `; launched ${ymLabel(p.launched)}` : p.launched_any ? "; started by another airline" : ""}`, p.launched)).join("");
    const ca = b.canada.map((p) => p.withdrawn
      ? `<span class="pick withdrawn" title="${esc(`Withdrawn ${p.withdrawn.date}: ${p.withdrawn.why}`)}">${esc(`${p.us}–${p.ca}`)}</span>`
      : chip(`${p.us}–${p.ca}`, `${fmtPct(p.p, 0)} launch score${p.launched ? `; launched ${ymLabel(p.launched)}` : ""}`, p.launched)).join("");
    return `<div class="track-book">
      <p class="track-head"><b>${fmtInt(hits)} of ${fmtInt(n)}</b> picks launched so far. Published ${esc(fmtDate(b.published))}, using data through ${esc(b.data_through_label)}. ${wait}</p>
      <div class="hit-row"><div class="hit-name"><b>US</b><span>each airline's top 2</span></div><span class="hit-picks">${us}</span></div>
      <div class="hit-row"><div class="hit-name"><b>Canada–US</b><span>top 20 pairs</span></div><span class="hit-picks">${ca}</span></div>
      <p class="small">A pick counts as launched when an airline schedules ${esc(b.rule)} (for US picks, it must be the airline named). Each list is saved in the public repository on the day it is published, so any later edit would show in its history.</p>
      ${wd.length ? `<p class="small">Withdrawn (struck through, not counted): ${wd.map((p) => esc(`${p.us}–${p.ca}`)).join(" and ")}, on ${esc(fmtDate(wd[0].withdrawn.date))}. ${esc(wd[0].withdrawn.why)}</p>` : ""}
    </div>`;
  }).join("") + await worldBooks();
}

/** The world region picks, frozen the same way and scored when a later year of counts is published. */
async function worldBooks() {
  const G = await getJSON("data/ledger/global-index.json").catch(() => null);
  if (!G || !G.books.length) return "";
  return G.books.map((b) => {
    const rows = b.regions.map((r) => `<div class="hit-row"><div class="hit-name"><b>${esc(r.name)}</b><span>top ${fmtInt(r.picks.length)}</span></div><span class="hit-picks">${
      r.picks.map((p) => p.withdrawn
        ? `<span class="pick withdrawn" title="${esc(`Withdrawn ${p.withdrawn.date}: ${p.withdrawn.why}`)}">${esc(`${p.a}–${p.b}`)}</span>`
        : `<span class="pick${(p.pax_seen || 0) >= 10000 ? " hit" : ""}" title="${esc(`${fmtPct(p.p, 0)} chance comparable pairs have a nonstop; about ${fmtInt(p.pax_est)} passengers a year estimated${p.pax_seen != null ? `; ${fmtInt(p.pax_seen)} counted` : ""}`)}">${esc(`${p.a}–${p.b}`)}</span>`).join("")}</span></div>`).join("");
    const wd = b.withdrawn || [];
    const head = b.pending
      ? `<b>${fmtInt(b.n)} world picks</b>${b.n_withdrawn ? ` (${fmtInt(b.n_withdrawn)} withdrawn)` : ""}, frozen ${esc(fmtDate(b.published))} from ${b.data_year} counts. ${b.hits ? `So far ${fmtInt(b.hits)} ${b.hits === 1 ? "has" : "have"} been counted at 10,000+ passengers in a source's newest 12 months (all after ${b.data_year}). ` : ""}${(b.sources_behind || []).length ? `The final score waits for ${esc(b.sources_behind.map((k) => SRC_NAME[k] || k).join(" and "))}, whose route figures still end in ${b.data_year}.` : `They are checked when the statistics agencies publish ${b.data_year + 1} totals.`}`
      : `<b>${fmtInt(b.hits)} of ${fmtInt(b.n)}</b> world picks launched, checked against ${b.observed_year} counts. Frozen ${esc(fmtDate(b.published))}.`;
    const wdNote = wd.length ? `<p class="small">Withdrawn (struck through, not counted), ${esc(fmtDate(wd[0].date))}: ${wd.map((w) => `${esc(`${w.a}–${w.b}`)} (${esc(w.why)})`).join("; ")}</p>` : "";
    return `<div class="track-book"><p class="track-head">${head}</p>${rows}${wdNote}<p class="small">A world pick counts when ${esc(b.rule)}. A pair listed in two regions counts once.</p></div>`;
  }).join("");
}
const ymLabel = (ym) => new Date(Math.floor(ym / 100), ym % 100 - 1, 1).toLocaleDateString("en-US", { month: "short", year: "numeric" });
const nextLabel = (ym) => ymLabel(ym % 100 === 12 ? ym + 89 : ym + 1);
const fmtDate = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("en-US", { day: "numeric", month: "short", year: "numeric" });

/** The current page is marked when the pages are written (scripts/build_pages.py); on narrow
 * screens, where the rail is a scrolling strip, bring that link into view. */
function initRail() {
  const nav = document.querySelector(".rail nav"), cur = nav?.querySelector('[aria-current="page"]');
  if (cur && nav.scrollWidth > nav.clientWidth) nav.scrollLeft = cur.getBoundingClientRect().left - nav.getBoundingClientRect().left - 12;
}

/** Reasons to trust the numbers, all read from the published data, none typed; the same figures fill
 * the landing page's headline and "How it works" (elements marked data-k). */
async function initProof(D) {
  const [wn, chk] = await Promise.all([getJSON("data/global/network.json"), d3.json("data/checks.json").catch(() => null)]);
  const agencies = new Set(wn.sources.map((s) => (s.startsWith("T100") ? "T100" : s))).size;
  const dataTo = fmtYm(Math.max(...Object.values(wn.windows || {}).flatMap((w) => ("end" in w ? [w.end] : Object.values(w).filter(Boolean).map((v) => v.end)))));
  const pat = D.meta.p_at_20?.launch;
  const items = [
    [fmtInt(D.airports.length), "airports you can check against each other, by city, airport or code", "check.html"],
    [fmtInt(wn.n_published_all), `routes counted by ${agencies} official sources, with data to ${dataTo}`, "method.html#m-data"],
  ];
  if (pat) items.push([fmtPct(pat.model), `of the model's top new-route picks came true, against ${fmtPct(pat.baseline)} for a rule of thumb`, "track-record.html"]);
  if (chk) items.push([fmtInt(chk.n), `automated data checks on every build; ${chk.check ? `${fmtInt(chk.check)} need attention` : "all passing"}`, "method.html"]);
  document.getElementById("proof-list").innerHTML = items.map(([big, txt, href]) =>
    `<li><a href="${href}"><b>${esc(big)}</b><span>${esc(txt)}</span></a></li>`).join("");
  const put = (k, v) => document.querySelectorAll(`[data-k="${k}"]`).forEach((el) => { el.textContent = v; });
  put("airports", fmtInt(D.airports.length));
  put("routes", fmtInt(wn.n_published_all));
  put("sources", String(agencies));
  if (chk) { put("checks", String(chk.n)); put("checks2", fmtInt(chk.n)); }
  const fresh = document.getElementById("hero-fresh");
  if (fresh) fresh.textContent = `Data to ${dataTo}${chk ? ` · ${fmtInt(chk.n)} checks ${chk.check ? "run" : "passed"}` : ""}`;
}

/** The landing page: a From/To box and the world's busiest routes that open the route checker, a
 * worked example from the checker's own code, and the forecast's score. */
async function initLanding(D) {
  const from = document.getElementById("from"), to = document.getElementById("to"), form = document.getElementById("hero-form");
  const go = (a, b) => { location.href = b ? `check.html#check=${a}-${b}` : `check.html#from=${a}`; };
  for (const inp of [from, to]) {
    bindCombo(inp, () => D.searchIndex);
    inp.addEventListener("focus", () => D.searchReady, { once: true });
  }
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const A = resolveAirport(D, from.value), B = resolveAirport(D, to.value);
    form.querySelector(".form-err")?.remove();
    if (!A || !B || A.i === B.i) {
      form.insertAdjacentHTML("beforeend", `<p class="form-err small">${!A || !B ? `Airport not found: type a code such as JFK or a city such as Nairobi.` : "Pick two different airports."}</p>`);
      return;
    }
    go(A.i, B.i);
  });
  document.querySelector(".hero .try")?.addEventListener("click", (e) => {
    const p = e.target.closest("[data-pair]")?.dataset.pair;
    if (p) { const [a, b] = p.split("-"); go(a, b); }
  });

  // the busiest routes in the world, as on the route checker's opening view
  const map = await new MapView(document.getElementById("hero-map"), { kind: "world" }).init();
  const net = await getJSON("data/global/network.json");
  const place = (a) => esc([cityName(a.i, a.c), D.countryName[a.co]].filter(Boolean).join(", "));
  await map.fitWorld(0);
  map.network(net.rows, D.apt, {
    arc(e, l) {
      if (!e) return hideTip();
      const [a, b, pax, kind, x, lo, hi] = l.row;
      showTip(e, `<b>${esc(a)}–${esc(b)}</b><br>${place(l.A)} to ${place(l.B)}<br>${kind === "est"
        ? `Estimated ${fmtInt(roundEst(lo ?? pax))}–${fmtInt(roundEst(hi ?? pax))} passengers a year`
        : `${fmtInt(pax)} passengers in ${esc(whenOf(D, net, x, a, b))}`}<br><span class="tip-act">Click to check this route</span>`);
    },
    arcClick: (l) => { hideTip(); go(l.row[0], l.row[1]); },
    hub(e, h) {
      if (!e) return hideTip();
      showTip(e, `<b>${esc(h.a.i)}</b> · ${place(h.a)}<br><span class="tip-act">Click for its likeliest new routes</span>`);
    },
    hubClick: (h) => { hideTip(); go(h.a.i); },
  });

  // forecast: the model's score on the past round, from the page's own data
  getJSON("data/forecast.json").then((F) => {
    const qs = F.past.questions, mean = (f) => qs.reduce((s, q) => s + f(q), 0) / qs.length;
    const sM = mean((q) => (q.model - q.outcome) ** 2), sB = mean((q) => (q.base - q.outcome) ** 2);
    document.getElementById("play-text").textContent = `${qs.length} real calls the model made for US airlines, ${qs.filter((q) => q.outcome).length} of which came true. It scored ${sM.toFixed(3)} (lower is better); a naive guess scores ${sB.toFixed(3)}. Set your own odds and see who wins.`;
  }).catch(() => {});

  // worked example: the world page's top gap, checked by the route checker's own sums, once in view
  const card = document.getElementById("example-card");
  const draw = async () => {
    const T = await getJSON("data/global/teasers.json");
    const A = D.apt.get(T.world?.a), B = D.apt.get(T.world?.b);
    const s = A && B ? await routeSummary(D, A, B) : null;
    if (!s) { card.innerHTML = `<p class="small">The example didn't load. <a href="check.html">Check a route</a> instead.</p>`; return; }
    const money = (v) => `${v < 0 ? "−" : ""}${fmtMoney(Math.abs(v))}`;
    const cty = (x) => D.countryName[x.co] || x.co;
    const tile = (big, txt) => `<div class="kf"><b>${big}</b><span>${txt}</span></div>`;
    card.innerHTML = `<div class="ex-head"><div><span class="ex-route">${esc(cityName(A.i, A.c))} – ${esc(cityName(B.i, B.c))}</span>
        <span class="ex-sub">${esc(A.i)}–${esc(B.i)} · ${esc(cty(A))} to ${esc(cty(B))} · ${fmtMi(s.dist)} · ${s.observed ? "flown today" : "no nonstop today"}</span></div>
        <a class="btn-solid" href="check.html#check=${esc(A.i)}-${esc(B.i)}">Open the full check</a></div>
      <div class="kf-row ex-figs">
        ${tile(fmtInt(s.pax), `travellers a year if a regular nonstop ran (likely ${fmtInt(s.lo)}–${fmtInt(s.hi)})`)}
        ${tile(`${Math.round(s.exists * 100)} in 100`, "comparable pairs of airports already have a regular nonstop")}
        ${s.best ? tile(esc(s.best.plane), `the plane that pays best, flown ${s.best.weekly} round trips a week`) : ""}
        ${s.best ? tile(money(s.best.yr), `profit a year at ${esc(poss(s.best.name))} costs and fares, the best of ${s.n} cost levels compared`) : ""}
      </div>
      <p class="small">The full check adds the one-stop alternatives, the aircraft that can fly it, a calculator to change the fare, plane and schedule, and every source.</p>`;
  };
  // drawn at once: one small fetch, and a card that says "Loading" until scrolled to reads as broken
  draw().catch((err) => { console.error(err); card.innerHTML = '<p class="small">The example didn\'t load. Try any route in the <a href="check.html">Route Checker</a>.</p>'; });
}

const fmtMiles = (m) => `${fmtInt(m)}\u00a0mi`;

/** Route cards under the search and the region-by-region lists, from data/global/ideas.json. */
async function initIdeas(D, pickRoute) {
  const I = await getJSON("data/global/ideas.json");
  const A = (c) => D.apt.get(c) || { i: c, c };
  // the city people know: the metro name where the airport's town is a suburb, without "(district)"
  const city = (c) => esc(METRO[c] || cityName(c, A(c).c));
  const countries = (a, b) => { const x = D.countryName[A(a).co] || A(a).co, y = D.countryName[A(b).co] || A(b).co; return esc(x === y ? x : `${x} to ${y}`); };
  const text = {
    gap: (k) => ["Biggest gap", `No nonstop in the latest data; about ${fmtInt(k.pax)} passengers a year if one ran (${oddsText(k.p)} comparable pairs have one)`],
    busiest: (k) => ["Busiest route counted", `${fmtInt(k.pax)} passengers in ${esc(whenOf(D, I, k.src, k.a, k.b))} (${SRC_NAME[k.src] || k.src})`],
    longest: (k) => ["Longest route counted", `${fmtMiles(k.dist)}, ${fmtInt(k.pax)} passengers in ${esc(whenOf(D, I, k.src, k.a, k.b))}`],
    estimated: (k) => ["Busiest route nobody publishes", `Estimated ${fmtInt(roundEst(k.lo))}–${fmtInt(roundEst(k.hi))} passengers a year`],
  };
  const tryEl = document.querySelector(".try");
  if (tryEl) tryEl.innerHTML = `<span class="try-label">Try</span>` + I.cards.map((k) => {
    const [label, fact] = text[k.kind](k);
    return `<button type="button" class="chip idea" data-pair="${esc(k.a)}-${esc(k.b)}" title="${esc(fact)}"><span class="idea-k">${esc(label)}</span>${city(k.a)}–${city(k.b)}</button>`;
  }).join("");

  // region tabs
  const tabs = document.getElementById("region-tabs"), body = document.getElementById("region-body");
  if (!tabs) return;
  document.getElementById("regions-sub").innerHTML = `The ten likeliest new nonstops in each region: pairs nobody flies today, ranked by travellers a year times the chance comparable pairs have a nonstop. Click a route for the full check.
    <details class="how"><summary>How the list is made</summary><p>Pairs with no regular nonstop in ${LATEST} that an official source would count if they flew (so we know they don't), that no airport's timetable lists today and that no other airport in either city links. Ranked by the passengers a nonstop would carry times how often comparable pairs have one. Pairs no agency covers are left out, because they may already fly. The passenger estimate counts each end's year-round nonstops abroad, since long flights fill partly with people changing planes. "Nearby" names a better-connected airport in the same country, within 400 km of one end, that already flies to the other city: travellers there drive or connect to it today, so a new nonstop would mostly take from it.</p></details>`;
  // closed airspace a home airline must go around (export note in each row's 7th place)
  const AS = I.regions.some((R) => R.rows.some((r) => r[6])) ? await loadAirspace().catch(() => null) : null;
  const airTxt = (r) => airLine(r[6], AS, (c) => D.countryName[c] || c);
  const show = (key) => {
    const R = I.regions.find((r) => r.key === key);
    tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-selected", b.dataset.key === key ? "true" : "false"));
    body.innerHTML = !R.rows.length ? `<p class="small">No pair here passes the tests.</p>` :
      `<table class="carrier-table region-table route-list"><thead><tr><th>Route</th><th class="n">Distance</th><th class="n">Travellers a year if flown</th><th class="n">Comparable pairs with a nonstop</th></tr></thead><tbody>
      ${R.rows.map((row) => { const [a, b, pax, p, mi, hub] = row, at = airTxt(row); return `<tr data-pair="${esc(a)}-${esc(b)}" tabindex="0"><td><span class="rt">${city(a)} – ${city(b)}</span><span class="rt-sub">${esc(a)}–${esc(b)} · ${countries(a, b)}</span>${hub ? `<span class="rt-hub">${city(hub[1])} (${esc(hub[1])}), ${fmtInt(hub[2])} km from ${esc(hub[0])}, already flies to ${city(hub[0] === a ? b : a)}</span>` : ""}${at ? `<span class="rt-air">${esc(at)}</span>` : ""}</td><td class="n">${fmtMiles(mi)}</td><td class="n big-n">${fmtInt(pax)}</td>${chanceCell(p)}</tr>`; }).join("")}
      </tbody></table><p class="more-row">${CSV_BTN}</p>`;
    const plain = (c) => METRO[c] || cityName(c, A(c).c);
    if (R.rows.length) bindCSV(body, `new-routes-${R.key}`, [["region", () => R.name], ["from", 0], ["from_city", (r) => plain(r[0])],
      ["from_country", (r) => D.countryName[A(r[0]).co]], ["to", 1], ["to_city", (r) => plain(r[1])], ["to_country", (r) => D.countryName[A(r[1]).co]],
      ["distance_mi", 4], ["passengers_a_year_if_flown", 2], ["comparable_pairs_with_nonstop", 3],
      ["nearby_airport_already_flying", (r) => (r[5] ? `${r[5][1]} (${r[5][2]} km from ${r[5][0]})` : "")],
      ["closed_airspace", (r) => airTxt(r)]], R.rows);
  };
  tabs.innerHTML = I.regions.map((r) => `<button role="tab" data-key="${esc(r.key)}" aria-selected="false">${esc(r.name)}</button>`).join("");
  tabs.addEventListener("click", (e) => { const k = e.target.closest("button")?.dataset.key; if (k) show(k); });
  const go = (e) => { const tr = e.target.closest("tr[data-pair]"); if (!tr) return; const [a, b] = tr.dataset.pair.split("-"); pickRoute(a, b); };
  body.addEventListener("click", go);
  body.addEventListener("keydown", (e) => { if (e.key === "Enter") go(e); });
  show("af");
}

function initBacktest(D) {
  const bt = D.meta.backtest, pk = D.meta.p_at_20 || {};
  const asOf = bt.launch.test_window.split("– ")[1];
  document.getElementById("bt-sub").textContent =
    `We turned the clock back to ${asOf}: the model saw only data up to then and picked the routes each airline should start and stop. Then we checked what the airlines really did by ${bt.launch.outcome_window}.`;
  const chart = (kind, title, desc, baseName) => {
    const rows = [
      ["Route Radar", pk[kind]?.model, "model"],
      [baseName, pk[kind]?.baseline, "base"],
      ["Picked at random", pk[kind]?.random, "rand"],
    ];
    const max = Math.max(...rows.map((r) => r[1] || 0), 0.05);
    const m = pk[kind]?.model, b = pk[kind]?.baseline, rd = pk[kind]?.random;
    const times = (x, y) => (y > 0 ? `${x / y >= 10 ? Math.round(x / y) : (x / y).toFixed(1).replace(/\.0$/, "")}×` : "far above");
    const g = bt[kind];
    return `<div class="bt-chart"><h3>${esc(title)}</h3><p>${esc(desc)}</p>
      <div class="bt-headline"><span class="big">${fmtPct(m)}</span><span>came true, <b>${times(m, b)}</b> the rule of thumb and <b>${times(m, rd)}</b> a random pick</span></div>
      ${rows.map(([lab, v, cls]) => `<div class="bt-row ${cls}"><span class="lab">${esc(lab)}</span><span class="val">${fmtPct(v)}</span>
        <span class="track"><span class="fill" style="width:${(100 * (v || 0)) / max}%"></span></span></div>`).join("")}
      <details><summary class="small">More detail for data scientists</summary><p class="small">Ranking quality across all ${fmtInt(g.n_test)} candidates, not just the top 20: average precision ${g.model.ap.toFixed(3)} for Route Radar, ${g.baseline.ap.toFixed(3)} for the rule of thumb and ${g.random.ap.toFixed(3)} at random. ${g.gbm.ap > g.model.ap
        ? `A gradient-boosted tree model scored slightly higher (${g.gbm.ap.toFixed(3)}). Route Radar keeps its logistic regression because every pick can be explained and the same model runs in your browser.`
        : `A gradient-boosted tree model scored ${g.gbm.ap.toFixed(3)}, no better, so the simpler model that can explain each pick was kept.`}</p></details></div>`;
  };
  document.getElementById("bt-charts").innerHTML =
    chart("launch", "New routes: did the airline start flying them?", "Out of each airline's top 20 suggested new routes, the share it was flying regularly two years later.", "Rule of thumb: biggest markets with no flight") +
    chart("cut", "Weak routes: did the airline drop them?", "Out of each airline's top 20 suggested cuts, the share it had stopped flying two years later.", "Rule of thumb: emptiest flights");

  const folds = (k) => bt[k].folds || [];
  if (folds("launch").length > 1) {
    const row = (k, f, i) => `<tr${i === 0 ? ' class="grp"' : ""}><td>${i === 0 ? (k === "launch" ? "New routes" : "Cuts") : ""}</td><td>${esc(f.test_window.split("– ")[1])}</td><td>${esc(f.outcome_window)}</td><td class="n model-col">${fmtPct(f.p_at_20_model)}</td><td class="n">${fmtPct(f.p_at_20_baseline)}</td><td class="n">${fmtPct(f.p_at_20_random)}</td><td class="n">${f.model.auc.toFixed(2)}</td></tr>`;
    document.getElementById("bt-folds").innerHTML = `<h3>Did it work in other years too?</h3>
      <p class="small">We ran the same test from two starting points. It beat the rule of thumb both times. The earlier one (${esc(folds("launch")[0].test_window.split("– ")[1])}) fell in the COVID recovery, when airlines were rebuilding their networks, so it was harder to call. The last column scores the whole ranking, not just the top 20: 0.5 is a coin toss, 1.0 is perfect.</p>
      <table class="carrier-table"><thead><tr><th>Picks</th><th>Model's data ends</th><th>Checked against</th><th class="n model-col">Route Radar top 20</th><th class="n">Rule of thumb</th><th class="n">Random</th><th class="n">Ranking score (AUC)</th></tr></thead>
      <tbody>${["launch", "cut"].flatMap((k) => folds(k).map((f, i) => row(k, f, i))).join("")}</tbody></table><p class="more-row">${CSV_BTN}</p>`;
    bindCSV(document.getElementById("bt-folds"), "backtests", [["picks", (x) => (x.k === "launch" ? "New routes" : "Cuts")],
      ["model_data_ends", (x) => x.f.test_window.split("– ")[1]], ["checked_against", (x) => x.f.outcome_window],
      ["route_radar_top_20_share", (x) => x.f.p_at_20_model], ["rule_of_thumb_share", (x) => x.f.p_at_20_baseline],
      ["random_share", (x) => x.f.p_at_20_random], ["ranking_score_auc", (x) => x.f.model.auc]],
    ["launch", "cut"].flatMap((k) => folds(k).map((f) => ({ k, f }))));
  }
  drawCalibration(bt);

  {
    const names = Object.fromEntries(D.meta.airlines.map((a) => [a.brand, a.name]));
    const blocks = Object.entries(D.meta.bt_top10 || {}).map(([b, rows]) => ({
      name: names[b] || b, n: rows.filter((r) => r[2]).length, hits: rows.map(([a, bb, h]) => ({ a, b: bb, hit: !!h })),
    })).sort((a, b) => b.n - a.n || (a.name < b.name ? -1 : 1)).slice(0, 6);
    document.getElementById("bt-hits").innerHTML = `<h3>The actual picks: each airline's top 10 new routes as of ${esc(asOf)}</h3>
      <p class="small"><span class="pick hit">Green</span> = flying it regularly by ${esc(bt.launch.outcome_window)}. <span class="pick">Grey</span> = not yet, which is not always wrong: some may still launch.</p>
      <div class="hit-rows">${blocks.map((b) => `<div class="hit-row"><div class="hit-name"><b>${esc(b.name)}</b><span>${b.n} of 10</span></div>
        <div class="hit-picks">${b.hits.map((h) => `<span class="pick${h.hit ? " hit" : ""}" title="${h.hit ? "Launched" : "Not yet"}">${esc(h.a)}–${esc(h.b)}</span>`).join("")}</div></div>`).join("")}</div>`;
  }
}

// Calibration: does a 10% score mean 10% of such routes really launched (or were cut)?
function drawCalibration(bt) {
  const host = document.getElementById("bt-calib");
  if (!host || !bt.launch.calibration) return;
  host.innerHTML = `<h3>Can its scores be read as odds?</h3>
    <p class="small">We sorted every candidate route into ten equal groups by score. Each dot is one group: across, the model's average score; up, how often the launch or cut really happened. Dots near the dashed line mean a score of 10% really did come true about 1 time in 10.</p>
    <p class="calib-read" id="calib-read"></p>
    <div class="calib"><div id="calib-launch"></div><div id="calib-cut"></div></div>`;
  const ratio = (k) => d3.sum(bt[k].calibration, (r) => r.obs * r.n) / d3.sum(bt[k].calibration, (r) => r.pred * r.n);
  const read = (k, name) => { const q = ratio(k); return q > 1.25 ? `${name} happened about ${q.toFixed(1)} times as often as the scores said, so read those scores as a ranking (higher is likelier), not as exact odds`
    : q < 0.8 ? `${name} happened less often than the scores said (about ${fmtPct(q, 0)} as often), so treat those scores as a ranking` : `scores for ${name} sit close to the line and can be read as odds`; };
  const said = `${read("launch", "launches")}; ${read("cut", "cuts")}.`;
  document.getElementById("calib-read").textContent = said[0].toUpperCase() + said.slice(1);
  for (const [kind, color, title] of [["launch", "var(--launch)", "Launch picks"], ["cut", "var(--cut)", "Cut picks"]]) {
    const rows = bt[kind].calibration;
    const W = 340, H = 260, m = { t: 26, r: 12, b: 40, l: 46 };
    const max = Math.max(d3.max(rows, (r) => Math.max(r.pred, r.obs)) * 1.08, 0.02);
    const x = d3.scaleLinear([0, max], [m.l, W - m.r]).nice(), y = d3.scaleLinear([0, max], [H - m.b, m.t]).nice();
    const top = Math.min(x.domain()[1], y.domain()[1]);
    const svg = d3.select(`#calib-${kind}`).append("svg").attr("viewBox", `0 0 ${W} ${H}`)
      .attr("role", "img").attr("aria-label", `${title}: predicted vs observed rate by score decile`);
    svg.append("text").attr("x", m.l).attr("y", 14).attr("font-weight", 600).attr("fill", "var(--ink)").text(title);
    svg.append("g").attr("class", "grid").selectAll("line").data(y.ticks(4)).join("line")
      .attr("x1", m.l).attr("x2", W - m.r).attr("y1", y).attr("y2", y);
    svg.append("g").attr("class", "axis").attr("transform", `translate(0,${H - m.b})`)
      .call(d3.axisBottom(x).ticks(4).tickFormat(d3.format(".0%")));
    svg.append("g").attr("class", "axis").attr("transform", `translate(${m.l},0)`)
      .call(d3.axisLeft(y).ticks(4).tickFormat(d3.format(".0%")));
    svg.append("text").attr("class", "axis").attr("x", W - m.r).attr("y", H - 6).attr("text-anchor", "end")
      .attr("font-size", 12).attr("fill", "var(--ink-2)").text("Model score");
    svg.append("text").attr("x", m.l + 4).attr("y", m.t + 2).attr("font-size", 12).attr("fill", "var(--ink-2)").text("Really happened");
    svg.append("line").attr("x1", x(0)).attr("y1", y(0)).attr("x2", x(top)).attr("y2", y(top))
      .attr("stroke", "var(--ink-3)").attr("stroke-dasharray", "4 4").attr("stroke-width", 1.5);
    svg.append("path").datum(rows).attr("fill", "none").attr("stroke", color).attr("stroke-width", 2)
      .attr("d", d3.line((r) => x(r.pred), (r) => y(r.obs)));
    svg.append("g").selectAll("circle").data(rows).join("circle")
      .attr("cx", (r) => x(r.pred)).attr("cy", (r) => y(r.obs)).attr("r", 4.5)
      .attr("fill", color).attr("stroke", "var(--land)").attr("stroke-width", 2);
    svg.append("g").selectAll("circle").data(rows).join("circle")  // larger hit targets
      .attr("cx", (r) => x(r.pred)).attr("cy", (r) => y(r.obs)).attr("r", 12).attr("fill", "transparent")
      .on("mousemove", (ev, r) => showTip(ev, `<b>Group ${r.decile} of 10</b><br>Average score ${fmtPct(r.pred, 1)}<br>Really happened ${fmtPct(r.obs, 1)} (${fmtInt(r.hits)} of ${fmtInt(r.n)})`))
      .on("mouseleave", hideTip);
    const tbl = `<details><summary class="small">Table</summary><table class="carrier-table"><thead><tr><th>Group</th><th class="n">Avg. score</th><th class="n">Happened</th><th class="n">Routes</th></tr></thead><tbody>${rows.map((r) =>
      `<tr><td>${r.decile}</td><td class="n">${fmtPct(r.pred, 1)}</td><td class="n">${fmtPct(r.obs, 1)}</td><td class="n">${fmtInt(r.n)}</td></tr>`).join("")}</tbody></table><p class="more-row">${CSV_BTN}</p></details>`;
    document.getElementById(`calib-${kind}`).insertAdjacentHTML("beforeend", tbl);
    bindCSV(document.getElementById(`calib-${kind}`), `calibration-${kind}`, [["group", "decile"], ["average_score", "pred"],
      ["share_that_happened", "obs"], ["happened", "hits"], ["routes", "n"]], rows);
  }
}

function initMethod(D) {
  const m = D.meta, g = m.gravity[Object.keys(m.gravity).pop()];
  const sb = m.sizing_backtest[m.sizing_backtest.chosen], e = m.effects;
  const airlines = m.airlines.map((a) => {
    const est = a.rev - a.cost, rep = a.reported_rev - a.reported_exp;
    return `<tr><td>${esc(a.name)}</td><td>${fmtInt(a.routes)}</td><td>${(a.casm).toFixed(1)}¢</td><td>${fmtPct(rep / a.reported_rev, 1)}</td><td>${fmtPct(est / a.rev, 1)}</td></tr>`;
  }).join("");
  document.getElementById("method-body").innerHTML = `
  <p>Route Radar works in three steps. It works out what every US route earns and costs today. It learns from past years which routes airlines tend to start and which they drop. Then it applies both to every route an airline could fly. US routes come from public US Department of Transportation data, plus Statistics Canada for Canada–US trips; the world map adds the official counts and timetables listed under Data sources.</p>

  <h3 id="m-money">1. What every route earns and costs</h3>
  <p><b>Money in.</b> Passengers on the route times the average fare they paid. Travellers who connect pay one ticket for several flights, so their fare is split across the flights by distance.</p>
  <p><b>Money out.</b> Two parts:</p>
  <ul>
    <li><b>Flying the plane:</b> hours in the air times what that airline says it costs to fly that aircraft type for an hour (fuel, crew, maintenance, the plane itself).</li>
    <li><b>Everything else</b> (airports, ground staff, sales, head office): the airline's remaining reported costs, shared out by seats flown, passengers carried and distance flown.</li>
  </ul>
  <p><b>The check.</b> Because every dollar of each airline's reported revenue and cost is shared out, the routes add up to what the airline told the government:</p>
  <table><thead><tr><th>Airline</th><th>Routes</th><th>Cost per seat-mile</th><th>Margin it reported</th><th>Margin from adding up its routes</th></tr></thead><tbody>${airlines}</tbody></table><p class="more-row">${CSV_BTN}</p>
  <p class="small">The small gaps are the revenue and cost of scheduled routes flown too rarely to count as regular routes (under 3 months of 8+ round trips), which this table leaves out. Charter flights are not in either column. Margins are before government subsidies.</p>
  <p><b>Connecting revenue.</b> A small route can lose money on its own yet feed passengers who then pay for the airline's long flights. Route Radar shows that revenue for every route and never suggests a cut when it would lose more than it saves.</p>

  <h3 id="m-learn">2. Learning from what airlines did</h3>
  <p>Two models look at thousands of past routes, one at routes airlines started and one at routes they dropped. They find the patterns, such as a big market with no flight, a strong airline at both ends, or a flight that is always half empty. Today's picks learn from every past year whose two-year outcome is already known. Each pick on this site lists the reasons that pushed it up, and the same model runs in your browser for the Route Checker.</p>
  <p>To estimate how many people would fly a new route, a demand model compares every pair of airports: bigger cities and shorter distances mean more travel. Two effects were then measured from real history, by comparing airport pairs that gained a flight with similar pairs that did not:</p>
  <ul>
    <li>A first nonstop flight: travel between the two airports grows by about <b>${fmtPct(Math.expm1(e.stimulation.effect))}</b> (likely range ${fmtPct(Math.expm1(e.stimulation.lo))}–${fmtPct(Math.expm1(e.stimulation.hi))}, from ${fmtInt(e.stimulation.n_treated)} real cases).</li>
    <li>One more airline on a route: travel grows ${fmtPct(Math.expm1(e.entry_pax_any.effect))} and fares fall about ${fmtPct(-Math.expm1(e.entry_fares_any.effect))}.</li>
  </ul>
  <p>These are patterns, not experiments, because airlines choose where to fly. They are used because they made the estimates closer to what really happened.${(() => {
    const sp = m.effects_diagnostics?.by_span; if (!sp) return "";
    const k = Object.keys(sp).sort().pop(), v = sp[k];
    return ` They are pooled over ${Object.keys(sp).length} periods and shrink over time: over ${esc(k.replace("->", "–"))} alone, a first nonstop added about ${fmtPct(Math.expm1(v.stimulation.effect))} and one more airline changed fares by ${fmtPct(Math.expm1(v.entry_fares_any.effect), 1)} (<a href="validation.html#v-unc">checks</a>).`;
  })()}</p>
  <p>${m.pax_interval ? `Every passenger estimate for a new US route comes with an 80% range set by how wrong the same method was on past launches; on launches it had never seen, the range held the real number ${fmtPct(m.pax_interval.test.coverage)} of the time.` : ""}</p>

  <h3 id="m-sure">3. How sure is each estimate?</h3>
  <p>We sized the ${fmtInt(sb.n)} routes airlines really launched after ${esc(m.windows.test)} and compared with what they carried. On a typical route the estimate was close (${fmtPct(Math.abs(Math.expm1(-sb.median_log_err)))} ${sb.median_log_err > 0 ? "too low" : "too high"}), but single routes vary a lot: only ${fmtPct(sb.within_1_5x)} landed within a factor of 1.5 of the real number (two-thirds to one and a half times). Routes we said would make money did so ${fmtPct(sb.profitable_when_predicted)} of the time; routes we said would lose money made money only ${fmtPct(sb.profitable_when_not_predicted)} of the time.</p>
  <p>That is why each new route shows a <b>chance it makes money</b>. It is read off those real launches: among routes with a similar estimated margin, how many made money (from ${fmtPct(d3.min(m.profit_calibration.bands, (b) => b.made_money))} in the lowest band to ${fmtPct(d3.max(m.profit_calibration.bands, (b) => b.made_money))} in the highest). Trust that number more than the dollar figure.</p>

  <h3 id="m-suggest">What it suggests</h3>
  <ul>
    <li><b>New routes:</b> the routes an airline is most likely to start that should still make money after counting what it loses elsewhere. A nonstop pulls in travellers who today connect on the same airline, so those connecting tickets are subtracted (assuming half the freed seats are resold). Routes are also ranked by profit per hour in the air, because planes, not seats, are what airlines run short of.</li>
    <li><b>Routes flown today:</b> one action each. <b>Keep</b>. <b>Trim</b>: makes money over the year but loses it in some months. <b>Reprice</b>: full flights, fare too low. <b>Watch</b>: loses money but doesn't pass every cut test. <b>Cut</b>: loses money every month, can't fill enough seats, its connecting revenue doesn't cover the loss, and that holds however overhead costs are shared out. <b>Subsidized</b>: kept flying by the federal Essential Air Service program.</li>
    <li><b>When to fly:</b> month-by-month results show which months lose money, so a route can be cut back seasonally instead of dropped.</li>
  </ul>

  <h3 id="m-air">Closed airspace and terrain</h3>
  <p>Airlines cannot always fly the shortest line. Pakistan's airspace has been closed to Indian airlines since April 2025, and India's to Pakistani airlines. Russia bars airlines from Europe, North America and their allies. Some war zones are closed to everyone, and airlines route around the Tibetan plateau because the ground is too high for a safe emergency descent. Each rule below has a source and the date it was last checked. A build fails its checks when any rule goes more than 45 days without a fresh check, or passes the end of its current notice.</p>
  <p>For every route, Route Radar finds each end's own airlines' shortest legal path around the areas closed to them. The figures use the end whose airlines have the shorter path, and the check shows both. Travel time, cost, aircraft range and fare use the miles flown. Passenger demand uses the straight-line distance, because travellers' demand does not depend on the airline's route. A route where neither end's airlines have a path under 2.5 times the straight line is shown as having no legal nonstop today and left out of the new-route lists. The paths are the shortest around each area, so real airways and winds add more.</p>
  <div id="m-air-rules" class="small">Loading the rules…</div>
  <p class="small">Each check also says what could change a route's case: an airspace reopening (with the miles it would save), both ends being national capitals (capital pairs are three to five times as likely to have a nonstop as other pairs of large airports at the same distance, counted from the data: <a href="data/global/capitals.json">capitals.json</a>), and whether the country's long-haul gateways already fly to the other end, which makes the route likelier from an airline based at the other end.${(() => { const S = D.meta.global?.second_city; if (!S) return ""; const pc = ([n, d]) => `${Math.round((100 * n) / Math.max(d, 1))}%`;
    return ` A gateway route does not rule out a second city (Mumbai and Bengaluru fly to London alongside Delhi): on ${fmtInt(S.pairs)} pairs where a bigger airport in the same country already flies to the destination, ${pc([S.linked, S.pairs])} of second cities have their own regular nonstop, from ${pc(S.low)} of those with under a tenth of the gateway's network abroad to ${pc(S.high)} of those with three quarters or more, counted from the data (<a href="data/global/second_city.json">second_city.json</a>).`; })()} When a route would lose money, the check also shows what would make it pay: how much higher fares or lower costs would break even, how many travellers it would take and how likely that is from the range, and the result at the top of the range, at the highest fares US airlines charge, and at other airlines' published costs and fares, each with the plane and schedule that earn the most.</p>

  <h3 id="m-limits">What it doesn't know</h3>
  <ul>
    <li>Airport-specific fees, crew bases, gate and slot costs, and whether a spare plane exists. Federal distance limits at LaGuardia and Reagan National are applied.</li>
    <li>Ticket data comes out about a year late, so today's routes are priced with fares from a year earlier, then matched to what each airline reported.</li>
    <li>International checks use traffic and aircraft range only: there is no public fare data for them. Canada–US gets its own launch model and traffic tables, but no margins: Canadian airlines publish no route costs.</li>
    <li><b>Anywhere else in the world:</b> pairs with no US airport show passenger counts for ${LATEST} where the UK Civil Aviation Authority, Brazil's ANAC, Australia's BITRE, India's DGCA, Taiwan's CAA or Eurostat publishes them${winList(D)}. Otherwise they get an estimate of yearly passengers if a regular nonstop ran, learned from ${fmtInt(D.meta.global.training_routes)} real routes flown in those months in those places, with a likely range. The model weighs each end's population, income, size and distance, and how many year-round nonstops abroad each end already has, because long flights fill partly with people changing planes (Delhi–Paris works where Delhi–Nice doesn't). Tested on whole regions the model never saw (${esc(D.meta.global.regions.join("; "))}), the range is set so 8 in 10 real routes fell inside it. A route check also names any airport within 400 km of either end that already flies to the other city (Ottawa–Delhi: Montreal and Toronto); a new nonstop there would mostly take travellers from it. Fares outside the US are estimated from US airlines' own average international fares at the same trip length, and costs can be scaled to another airline's published cost per seat-km: both are estimates, labelled where they appear. Estimates for pairs far from any region with route data (Africa, much of Asia) rest on comparisons with routes elsewhere.</li>
    <li><b>India and Europe pages:</b> DGCA, Eurostat and the UK CAA count passengers by route, not by airline, so each route is one market for all airlines together. Profit is estimated for the plane and weekly schedule that would earn the most carrying those passengers, using the US cost and fare curves scaled to one airline's published cost per seat-km and revenue per passenger-km, each compared at that airline's own average trip length: ${(D.meta.global?.econ?.market_levels || []).map((l) => `${esc(l.name)} ${esc(l.year)} (${esc(l.source)})`).join("; ")}. Air India publishes no unit costs, so it is not offered. Real airlines share routes, carry connecting passengers and cargo, and price by season, so treat each figure as an order of magnitude.</li>
    <li>Canada publishes no traffic by route except to the US. Pairs with a Canadian airport add Statistics Canada's visitor counts by airport and country (table 24-10-0055) and Canadians' trips abroad (24-10-0081), plus each airport's traffic (23-10-0253). Statistics Canada's Canada–US city-pair trip counts stop at 2018.</li>
    <li>Airport rules are applied: LaGuardia's and Reagan National's distance limits, and Toronto City (YTZ), where only turboprops may fly.</li>
    <li>Connecting revenue assumes those passengers would be lost with the route. Some would rebook with the same airline, so the real figure is lower.</li>
    <li>New routes are costed at ${D.meta.min_weekly_rt} or more round trips a week, so small markets pay for their empty seats.</li>
  </ul>

  <details id="m-data"><summary>Data sources and technical detail</summary>
  <ul class="small">
    <li><b>Flights:</b> BTS T-100 Domestic Segment, monthly since January 2018 (seats, passengers, departures). Regional partners such as SkyWest are credited to the airline that sells their seats. International: T-100 International Segment.</li>
    <li><b>Tickets and fares:</b> BTS DB1B, a 10% sample of domestic tickets, giving true origin-to-destination demand.</li>
    <li><b>Costs and revenue:</b> Form 41 Schedule P-1.2 (quarterly profit and loss) and P-5.2 (aircraft operating cost and airborne hours by type). Aircraft sizes an airline doesn't fly use a cost curve fitted across ${fmtInt(m.cost_curve.n_types)} types.</li>
    <li><b>Subsidies:</b> DOT Essential Air Service reports (November 2026). Airports: OurAirports.</li>
    <li><b>Canada–US:</b> T-100 International Segment for every airline since 2018 (Air Canada, WestJet, Porter, Flair, Transat and US airlines; Jazz and Rouge counted with Air Canada, Encore and Swoop with WestJet) and Statistics Canada table 23-10-0256-01 (Canada–US journeys by city pair, 2018, the last year published). The launch model is a logistic regression on airport size on each side, past service, 2018 city-pair trips, distance and sun destinations, backtested on data frozen at Sep 2023 and Sep 2024.</li>
    <li><b>Models:</b> launch and cut are logistic regressions, backtested ${m.folds.length} times on data frozen at each test date. Demand is a Poisson gravity model with airport fixed effects; pairs with a nonstop carry about ${Math.exp(g.nonstop_share).toFixed(1)} times as much traffic as similar pairs without (an association, used as one input). Effects are difference-in-differences over ${esc(e.spans.join(", ").replaceAll("->", "→"))}; fare effect ${fmtPct(-Math.expm1(e.entry_fares_low_cost.effect))} for low-cost and ${fmtPct(-Math.expm1(e.entry_fares_network.effect))} for network newcomers.</li>
    <li><b>Fares:</b> market fares in the Route Checker are moved to today's prices with the airline-fare CPI (×${m.fare_cpi.factor.toFixed(3)}). Cut tests are repeated under four overhead splits (the airline's own expense lines, all by seats, all by passengers, all by seat-miles).</li>
    <li><b>Database:</b> every table is in one DuckDB file you can open from Python, R or SQL. See the repository README.</li>
  </ul></details>`;
  loadAirspace().then((S) => {
    const fmtD = (d) => (d ? new Date((d.length === 7 ? d + "-15" : d) + "T12:00:00Z").toLocaleDateString("en-GB", { ...(d.length === 7 ? {} : { day: "numeric" }), month: "long", year: "numeric", timeZone: "UTC" }) : "");
    const who = (r) => (r.barred === "all" ? "Everyone" : r.barred.length > 6 ? `${r.barred.length} countries' airlines` : r.barred.map((c) => D.countryName[c] || c).join(", "));
    document.getElementById("m-air-rules").innerHTML = `<table><thead><tr><th>Area</th><th>Who cannot cross it</th><th>Since</th><th>Checked</th></tr></thead><tbody>${S.rules.map((r) =>
      `<tr><td><a href="${esc(r.source)}">${esc(r.name.split(",")[0])}</a></td><td>${r.kind === "terrain" ? "Avoided by all airlines (terrain)" : esc(who(r))}</td><td>${r.since ? esc(fmtD(r.since)) : r.kind === "terrain" ? "" : "Long-standing"}${r.until ? `, notice to ${esc(fmtD(r.until))}` : ""}</td><td>${esc(fmtD(r.checked))}</td></tr>`).join("")}</tbody></table>`;
  }).catch(() => { document.getElementById("m-air-rules").textContent = "The rules file did not load."; });
  bindCSV(document.getElementById("method-body"), "airline-margins", [["airline", "name"], ["routes", "routes"], ["cost_per_seat_mile_cents", "casm"],
    ["margin_reported", (a) => (a.reported_rev - a.reported_exp) / a.reported_rev], ["margin_from_its_routes", (a) => (a.rev - a.cost) / a.rev]], m.airlines);
}

// links shared before the site had separate pages pointed at sections of one page: send them on
const MOVED = { regions: "world.html", ultra: "world.html#ultra", airlines: "airlines.html", national: "us-routes.html",
  canada: "canada.html", backtest: "track-record.html", track: "track-record.html", method: "method.html" };
const moved = MOVED[location.hash.slice(1)];
if (moved && document.body.dataset.page === "index") location.replace(moved);
// the route checker lived on the home page until Dec 2026: send route and airport links on to it
if (document.body.dataset.page === "index" && /^#(check|from|to)=/.test(location.hash)) location.replace(`check.html${location.hash}`);

// sections built after load (method page): a #link to one opens any <details> around it and scrolls there
function revealHash() {
  const id = decodeURIComponent(location.hash.slice(1));
  if (!id || /[=&]/.test(id)) return;
  const el = document.getElementById(id);
  if (!el) return;
  for (let d = el.closest("details"); d; d = d.parentElement?.closest("details")) d.open = true;
  if (el.tagName === "DETAILS") el.open = true;
  requestAnimationFrame(() => el.scrollIntoView({ block: "start" }));
}

(async function main() {
  const has = (id) => !!document.getElementById(id);
  try {
    const home = has("checker-map"), landing = has("hero-form");
    // the airport table up front only where the page draws or names airports from it at once
    const D = await loadData({ apts: home || landing || has("region-tabs") });
    if (home) await initChecker(D);
    // a route picked on any page opens in the Route Checker (on the home page, in place)
    const pickRoute = (a, b) => {
      if (!home) { location.href = b ? `check.html#check=${a}-${b}` : `check.html#from=${a}`; return; }
      document.getElementById("from").value = a;
      document.getElementById("to").value = b || "";
      document.getElementById("checker").scrollIntoView();
      if (b) document.getElementById("route-form").requestSubmit();
      else document.getElementById("to").focus();  // an airport: pick where to fly
    };
    initRail();
    clipLongTables();
    const quiet = (p) => p?.catch?.((err) => console.error(err));
    if (has("proof-list")) quiet(initProof(D));
    if (has("bt-sub")) initBacktest(D);
    if (has("track")) quiet(initTrack(D));
    if (has("method-body")) { initMethod(D); revealHash(); window.addEventListener("hashchange", revealHash); }
    if (has("about-proof")) quiet(initAbout(D));
    if (has("validation-body")) quiet(initValidation(D));
    if (landing) quiet(initLanding(D));
    if (home || landing || has("region-tabs")) quiet(initIdeas(D, pickRoute));
    if (has("national")) quiet(initNational(D, pickRoute));
    if (has("market")) quiet(initMarket(D, pickRoute));
    if (has("forecast")) quiet(initForecast(D));
    if (has("explore")) quiet(initExplore(D));
    if (has("ultra")) quiet(initUltra(D, pickRoute));
    if (has("canada")) quiet(D.tbReady.then(() => initCanada(D, pickRoute)));
    if (has("airlines")) quiet(D.ready.then(() => initAirlines(D, loadBrand)));
  } catch (err) {
    console.error(err);
    document.querySelector("main").insertAdjacentHTML("afterbegin",
      `<p class="small load-error">The data didn't load (${esc(err.message)}). Reload the page; if it keeps failing, the data files are missing from this deployment.</p>`);
  }
})();
