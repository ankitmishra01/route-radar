// Monthly digest inputs: a short list of facts, each already a plain sentence with its numbers,
// so the model rewrites them and cannot misread a raw field (it once read a row count as "observations").
const H = this.helpers;
const B = 'https://ankitmishra01.github.io/route-radar/data/';
const [T, ledger, meta, checks] = await Promise.all(['global/teasers.json', 'ledger/index.json', 'meta.json', 'checks.json']
  .map((p) => H.httpRequest({ url: B + p, json: true })));
const n = (x) => Number(x).toLocaleString('en-US');
const pct = (x) => `${Math.round(x * 100)}%`;
const BRANDS = { XP: 'Avelo Airlines', MX: 'Breeze Airways', G4: 'Allegiant Air', NK: 'Spirit Airlines', F9: 'Frontier Airlines',
  WN: 'Southwest Airlines', B6: 'JetBlue', AS: 'Alaska Airlines', AA: 'American Airlines', DL: 'Delta Air Lines', UA: 'United Airlines', SY: 'Sun Country Airlines' };
const book = ledger.books[ledger.books.length - 1];
const facts = [
  `The data runs to ${meta.windows.live.split('–').pop().trim()} (US DOT T-100); the site was last rebuilt on ${meta.generated}.`,
  `Of the US routes the model gives at least an even chance of launching within two years, the most profitable is ${T.us.ca}–${T.us.cb} (${T.us.a}–${T.us.b}) for ${BRANDS[T.us.brand] || T.us.brand}, at a ${pct(T.us.prob)} chance.`,
  `Worldwide, the biggest route nobody flies nonstop is ${T.world.ca}–${T.world.cb}, about ${n(T.world.pax)} travellers a year if one ran.`,
  `From India, the biggest unflown route is ${T.in.new.ca}–${T.in.new.cb}, about ${n(T.in.new.pax)} travellers a year.`,
  `From Europe, the biggest unflown route is ${T.eu.new.ca}–${T.eu.new.cb}, about ${n(T.eu.new.pax)} travellers a year.`,
  `The forecast list frozen on ${book.published} (data to ${book.data_through_label}) has ${(book.us || []).length} US picks; `
    + (book.months_of_new_data ? `with ${book.months_of_new_data} months of new data, ${book.hits_us ?? 0} have launched so far.` : 'no newer data has been published yet, so none can be scored.'),
  checks.check === 0 ? `All ${checks.n} automated data checks passed.` : `${checks.check} of ${checks.n} automated data checks need attention.`,
];
return [{ json: { generated: meta.generated, facts } }];
