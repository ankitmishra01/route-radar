// Route Radar data tool: one entry point, several read-only queries over the published site data.
// Every answer is a short list read straight from https://ankitmishra01.github.io/route-radar/data/
const BASE = 'https://ankitmishra01.github.io/route-radar/data/';
const get = (path) => this.helpers.httpRequest({ url: BASE + path, json: true });
const BRANDS = { AA: 'American Airlines', DL: 'Delta Air Lines', UA: 'United Airlines', WN: 'Southwest Airlines',
  AS: 'Alaska Airlines', B6: 'JetBlue', NK: 'Spirit Airlines', F9: 'Frontier Airlines', G4: 'Allegiant Air',
  HA: 'Hawaiian Airlines', SY: 'Sun Country Airlines', MX: 'Breeze Airways', XP: 'Avelo Airlines' };
const inp = $input.first().json;
const tool = String(inp.tool || '').trim();
const norm = (s) => String(s || '').trim().toLowerCase();
const airline = norm(inp.airline), airport = String(inp.airport || '').trim().toUpperCase();
const region = norm(inp.region);
const brandMatch = (code) => !airline || norm(code) === airline || norm(BRANDS[code]).includes(airline);
const touches = (a, b) => !airport || a === airport || b === airport;
const pct = (x) => (x == null ? null : Math.round(x * 1000) / 10);
const SOURCE = 'Route Radar, ankitmishra01.github.io/route-radar';
let out;

if (tool === 'best_new_routes') {
  // world: ten likeliest new nonstops per region (pairs nobody flies today)
  const I = await get('global/ideas.json');
  const regs = I.regions.filter((r) => !region || norm(r.name).includes(region) || norm(r.key) === region);
  out = { what: 'Likeliest new nonstop routes nobody flies today, by region',
    columns: { travellers_a_year: 'estimated travellers a year if a regular nonstop ran',
      chance_pct: 'share of comparable airport pairs that have a nonstop', miles: 'great-circle distance' },
    regions_available: I.regions.map((r) => r.name),
    results: regs.map((r) => ({ region: r.name, routes: r.rows.filter((x) => touches(x[0], x[1])).slice(0, 10)
      .map((x) => ({ route: `${x[0]}-${x[1]}`, travellers_a_year: x[2], chance_pct: pct(x[3]), miles: x[4] })) })) };
} else if (tool === 'us_launch_ideas') {
  const N = await get('national.json');
  const c = Object.fromEntries(N.launch_cols.map((k, i) => [k, i]));
  const rows = N.launch.filter((r) => brandMatch(r[c.brand]) && touches(r[c.a], r[c.b])).slice(0, 10);
  out = { what: 'US airline routes the model says an airline is most likely to launch (live window Oct 2025-Sep 2026)',
    columns: { launch_chance_pct: 'model chance the airline starts the route within two years',
      profit_chance_pct: 'chance the route makes money at its likely schedule', fare: 'average one-way fare, USD',
      weekly: 'round trips a week assumed', miles: 'distance' },
    results: rows.map((r) => ({ airline: BRANDS[r[c.brand]] || r[c.brand], route: `${r[c.a]}-${r[c.b]}`,
      launch_chance_pct: pct(r[c.prob]), profit_chance_pct: pct(r[c.p_profit]), fare: r[c.fare], weekly: r[c.weekly], miles: r[c.dist] })) };
} else if (tool === 'us_route_actions') {
  const N = await get('national.json');
  const c = Object.fromEntries(N.action_cols.map((k, i) => [k, i]));
  const rows = N.actions.filter((r) => brandMatch(r[c.brand]) && touches(r[c.a], r[c.b]));
  const counts = {};
  rows.forEach((r) => { counts[r[c.action]] = (counts[r[c.action]] || 0) + 1; });
  out = { what: 'What the model would do with routes US airlines fly today (keep, grow, reprice, cut ...)',
    counts_by_action: counts,
    results: rows.slice(0, 10).map((r) => ({ airline: BRANDS[r[c.brand]] || r[c.brand], route: `${r[c.a]}-${r[c.b]}`,
      action: r[c.action], load_factor_pct: pct(r[c.lf]), break_even_load_factor_pct: pct(r[c.be_lf]), passengers: r[c.pax] })) };
} else if (tool === 'canada_us_ideas') {
  const T = await get('transborder.json');
  const c = Object.fromEntries(T.picks.cols.map((k, i) => [k, i]));
  const rows = T.picks.rows.filter((r) => (!airline || norm(r[c.best]).includes(airline)) && touches(r[c.us], r[c.ca])).slice(0, 10);
  out = { what: 'Canada-US routes nobody flies nonstop today, likeliest first',
    columns: { chance_pct: 'model chance the route gets a nonstop', best_airline: 'airline best placed to fly it',
      last_flown_passengers_a_year: 'passengers when it last had a nonstop, if ever', miles: 'distance' },
    results: rows.map((r) => ({ route: `${r[c.us]}-${r[c.ca]}`, cities: r[c.city_pair], chance_pct: pct(r[c.p]),
      best_airline: r[c.best], last_flown_passengers_a_year: r[c.hist_pax], miles: r[c.dist] })) };
} else if (tool === 'forecast_record') {
  const [L, G] = await Promise.all([get('ledger/index.json'), get('ledger/global-index.json')]);
  out = { what: 'Frozen, public forecast lists and how they are scoring (lists are never edited after release)',
    us_and_canada: L.books.map((b) => ({ file: b.file, data_through: b.data_through_label, published: b.published, rule: b.rule,
      months_of_new_data: b.months_of_new_data, us_picks: (b.us || []).length, us_hits: b.hits_us ?? null, canada_hits: b.hits_canada ?? null })),
    world: G.books.map((b) => ({ file: b.file, published: b.published, rule: b.rule, picks: b.n, withdrawn: b.n_withdrawn,
      hits: b.hits, still_pending: b.pending, sources_behind: b.sources_behind })) };
} else if (tool === 'data_freshness') {
  const [M, C] = await Promise.all([get('meta.json'), get('checks.json')]);
  out = { what: 'How current the data is and whether the last refresh passed its checks',
    generated: M.generated, live_window: M.windows.live, source_windows: M.global && M.global.windows,
    checks: { total: C.n, pass: C.pass, info: C.info, failing: C.check } };
} else {
  out = { error: `unknown tool "${tool}"`, tools: ['best_new_routes', 'us_launch_ideas', 'us_route_actions',
    'canada_us_ideas', 'forecast_record', 'data_freshness'] };
}
return [{ json: { source: SOURCE, ...out } }];
