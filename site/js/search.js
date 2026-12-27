// Airport search for the Route Checker: every airport the site can check, matched on code, city,
// airport name, country or a common former city name, main airports first. No DOM here, so
// scripts/check_search.mjs can test the same code the page runs.

// Former or alternative city names people still type
const ALIASES = {
  bombay: "Mumbai", calcutta: "Kolkata", madras: "Chennai", bangalore: "Bengaluru", poona: "Pune",
  peking: "Beijing", canton: "Guangzhou", saigon: "Ho Chi Minh City", rangoon: "Yangon",
  "new delhi": "Delhi", "sao paulo": "São Paulo", "bogota": "Bogotá", "nyc": "New York", "la": "Los Angeles",
};

// Main airports whose official town is a suburb, so they show for the city people type
export const METRO = {
  NRT: "Tokyo", KIX: "Osaka", ICN: "Seoul", GMP: "Seoul", EWR: "New York", CGK: "Jakarta", TPE: "Taipei",
  GIG: "Rio de Janeiro", GRU: "Sao Paulo", EZE: "Buenos Aires", LGW: "London", STN: "London", LTN: "London",
  BVA: "Paris", CRL: "Brussels", MXP: "Milan", BGY: "Milan", DWC: "Dubai", YYZ: "Toronto", YUL: "Montreal",
  IAD: "Washington", DCA: "Washington", BWI: "Washington", KUL: "Kuala Lumpur", PKX: "Beijing", WAW: "Warsaw",
  SVO: "Moscow", DME: "Moscow", VKO: "Moscow", MEL: "Melbourne", AKL: "Auckland", JNB: "Johannesburg", DPS: "Bali",
};

export const fold = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
  .replace(/[^a-z0-9]+/g, " ").trim();

/**
 * airports: the site's airport list ({i, n, c, co, ...}); gRows: global/airports.json, whose
 * size measures rank a city's airports (published passengers, large-airport flag, how many
 * reporting countries it reaches); countryName: code -> English name.
 */
export function buildIndex(airports, gTable, countryName) {
  const g = new Map();
  if (gTable) {
    const ci = Object.fromEntries(gTable.cols.map((c, i) => [c, i]));
    for (const r of gTable.rows) g.set(r[ci.iata], { wd: r[ci.wd], large: r[ci.large], conn: r[ci.conn], pop: r[ci.pop] });
  }
  return airports.map((a) => {
    const s = g.get(a.i) || {};
    const country = countryName(a.co) || a.co || "";
    // airport size: published passengers where known, else large-airport flag and reach
    const w = (s.wd || 0) + (s.large ? 4e6 : 0) + (s.conn || 0) * 3e5 + (a.x ? 0 : 2e6) + (s.pop || 0) * 1e-3;
    const city = fold(a.c), metro = fold(METRO[a.i]);
    return { a, code: a.i, city, metro, cityWords: city.split(" "), name: fold(a.n), country: fold(country), countryLabel: country, w };
  });
}

function tier(e, q, qc) {
  if (qc && e.code === qc) return 0;
  // the city, or a town that starts with it ("Paris (Roissy-en-France)", "Sydney (Mascot)")
  if (e.city === q || e.metro === q || e.city.startsWith(q + " ")) return 1;
  if (e.city.startsWith(q) || e.metro.startsWith(q)) return 2;
  if (e.cityWords.some((w) => w.startsWith(q)) || (q.length >= 3 && e.name.split(" ").some((w) => w.startsWith(q)))) return 3;
  if (q.length >= 4 && (e.name.includes(q) || e.city.includes(q))) return 4;
  if (q.length >= 3 && e.country.startsWith(q)) return 5;
  return -1;
}

/** Up to n matches for what was typed, best first. */
export function search(index, raw, n = 8) {
  let q = fold(raw);
  if (!q) return [];
  // "HYD · Hyderabad, India" (a picked suggestion) and "HYD" both mean the code
  const head = String(raw).trim().slice(0, 3).toUpperCase();
  // a code alone, or a picked suggestion ("HYD · Hyderabad"); "New Delhi" is not the code NEW
  const qc = /^[A-Za-z0-9]{3}(\s*·|$)/.test(String(raw).trim()) ? head : null;
  if (ALIASES[q]) q = fold(ALIASES[q]);
  const out = [];
  for (const e of index) {
    const t = tier(e, q, qc);
    if (t >= 0) out.push([t, -e.w, e.code, e]);
  }
  out.sort((x, y) => x[0] - y[0] || x[1] - y[1] || (x[2] < y[2] ? -1 : 1));
  return out.slice(0, n).map((x) => x[3]);
}

/** The airport meant by a typed value: an exact code, else the best match. */
export function resolve(index, raw) {
  return search(index, raw, 1)[0]?.a || null;
}

export function label(e) {
  const a = e.a;
  const place = a.co === "US" && a.r?.startsWith("US-") ? `${a.c}, ${a.r.slice(3)}` : [a.c, e.countryLabel].filter(Boolean).join(", ");
  return { value: `${a.i} · ${a.c || a.n}`, place, name: a.n };
}
