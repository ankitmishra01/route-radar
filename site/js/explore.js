// "Keep exploring": the links between pages, each led by the finding the page opens with (from
// data/global/teasers.json, written from the same rows the pages show), so a link is a reason to click.
import { esc, fmtInt, fmtMoney, getJSON } from "./util.js";

let TP = null;
const teasers = () => (TP ||= getJSON("data/global/teasers.json").catch(() => ({})));

/** Under a route check: the pages that cover these two airports, opened on that airport. */
export async function relatedLinks(D, A, B) {
  const T = await teasers();
  const home = (k) => new Set(T[k]?.home_cc || (k === "in" ? ["IN"] : []));
  const IN = home("in"), EU = home("eu");
  const items = [];
  const add = (href, text) => { if (!items.some((x) => x[0] === href)) items.push([href, text]); };
  for (const X of [A, B]) {
    const name = esc(X.c || X.i);
    if (IN.has(X.co)) add(`india.html?apt=${X.i}`, `Every route at ${name} (${X.i}), costed, and its next new route`);
    else if (EU.has(X.co)) add(`europe.html?apt=${X.i}`, `Every route at ${name} (${X.i}), costed, and its next new route`);
    else if (X.co === "US") add(`us-routes.html?apt=${X.i}`, `What US airlines should do at ${name} (${X.i})`);
    if (X.co === "CA") add("canada.html", "Canada–US: which airlines are winning back cross-border travel");
  }
  add(`check.html#from=${A.i}`, `The best new routes from ${esc(A.c || A.i)}`);
  if (A.co !== B.co) add("world.html", "The likeliest new routes in every region of the world");
  return `<nav class="related" aria-label="Related pages"><h3>Keep exploring</h3><ul>${items.slice(0, 4).map(([h, t]) => `<li><a href="${h}">${t}</a></li>`).join("")}</ul></nav>`;
}

export async function initExplore(D) {
  const host = document.getElementById("explore");
  if (!host) return;
  const keys = (host.dataset.next || "").split(" ").filter(Boolean);
  if (!keys.length) { host.closest("section").hidden = true; return; }
  const T = await teasers(); // links still work without the numbers
  const route = (p) => `${esc(p.ca)}–${esc(p.cb)}`;
  const brand = (b) => D.meta.brand_profile?.[b]?.name || b;
  const pat = D.meta.p_at_20?.launch;
  const CARDS = {
    check: ["Check a route", "check.html",
      `Pick any two of <b class="xc-napts">${D.airports ? fmtInt(D.airports.length) : ""}</b> airports. See the travellers, the plane and the profit in a second.`, "Check a route"],
    index: ["Check a route", "check.html",
      `Pick any two of <b class="xc-napts">${D.airports ? fmtInt(D.airports.length) : ""}</b> airports. See the travellers, the plane and the profit in a second.`, "Check a route"],
    world: ["New routes worldwide", "world.html",
      T.world ? `<b>${fmtInt(T.world.pax)}</b> people a year would fly ${route(T.world)}. No airline does.` : "The likeliest new nonstops in every region of the world.",
      "See the best gap in every region"],
    ultra: ["Ultra-long-haul", "world.html#ultra",
      T.ultra ? `${route(T.ultra)}, <b>${fmtInt(T.ultra.dist)} miles</b>, tops the list of ultra-long routes with no nonstop between the two cities yet.` : "Which 20-hour flights could work next.",
      "See which could pay"],
    india: ["India", "india.html",
      T.in ? `${route(T.in.new)}: <b>${fmtInt(T.in.new.pax)}</b> travellers a year and no nonstop. The biggest gap next to India's ${fmtInt(T.in.routes)} counted routes.` : "Every Indian route, costed.",
      "See every Indian route, costed"],
    europe: ["Europe", "europe.html",
      T.eu ? `${route(T.eu.new)}: <b>${fmtInt(T.eu.new.pax)}</b> travellers a year and no nonstop. One of the biggest gaps next to Europe's ${fmtInt(T.eu.routes)} counted routes.` : "Every European route, costed.",
      "See every European route, costed"],
    "us-routes": ["All US routes", "us-routes.html",
      T.us ? `${esc(brand(T.us.brand))}${/s$/.test(brand(T.us.brand)) ? "'" : "'s"} best next route: ${esc(T.us.ca)} (${esc(T.us.a)})–${esc(T.us.cb)} (${esc(T.us.b)}), about <b>${fmtMoney(T.us.margin)}</b> a year.` : "The best new route for every US airline.",
      `See all ${T.us ? fmtInt(T.us.n) : ""} launch picks`.replace("  ", " ")],
    airlines: ["Airline plans", "airlines.html",
      "For each US airline: the routes to launch, the routes losing money, and the months to fly less.", "Pick an airline"],
    canada: ["Canada–US", "canada.html",
      "Which airlines are winning back Canada–US travel since 2019, route by route.", "See the cross-border race"],
    "track-record": ["Track record", "track-record.html",
      pat ? `<b>${Math.round(pat.model * 100)}%</b> of the model's top new-route picks came true. The usual rule of thumb: ${Math.round(pat.baseline * 100)}%.` : "Past picks, checked against what airlines did.",
      "See every prediction, checked"],
    forecast: ["Forecast", "forecast.html",
      "Say how likely each airline route call was, then see whether you forecast better than the model.", "Take the challenge"],
    method: ["Method and data", "method.html",
      "Where every number comes from, how sure each estimate is, and what the model cannot know.", "Read how it works"],
    validation: ["Validation report", "validation.html",
      "Each model's purpose, data, out-of-sample tests, monitoring and limits, set out the way model-risk guidelines ask for.", "Read the report"],
    about: ["About this build", "about.html",
      "Who built Route Radar, and how one economist and Claude Code built it with a check on every number.", "See how it was built"],
  };
  host.innerHTML = keys.filter((k) => CARDS[k]).map((k) => {
    const [page, href, line, cta] = CARDS[k];
    return `<a class="xc" href="${href}"><span class="xc-page">${esc(page)}</span><span class="xc-line">${line}</span><span class="xc-cta">${esc(cta)}</span></a>`;
  }).join("");
  // pages that don't load the airport table for themselves fetch it (for its count) only when
  // these links come near the screen; without it, the count the teasers file carries
  const nApts = host.querySelector(".xc-napts:empty");
  if (nApts && D.loadApts) {
    const io = new IntersectionObserver((es) => {
      if (!es.some((e) => e.isIntersecting)) return;
      io.disconnect();
      D.loadApts().then(() => { nApts.textContent = fmtInt(D.airports.length); })
        .catch(() => { nApts.textContent = T.airports ? fmtInt(T.airports) : ""; });
    }, { rootMargin: "600px 0px" });
    io.observe(host);
  } else if (nApts) nApts.textContent = T.airports ? fmtInt(T.airports) : "";
}
