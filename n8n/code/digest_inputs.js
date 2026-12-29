// Monthly digest inputs: the headline numbers a short "what changed" note is written from.
const H = this.helpers;
const B = 'https://ankitmishra01.github.io/route-radar/data/';
const [teasers, ledger, meta, checks] = await Promise.all(['global/teasers.json', 'ledger/index.json', 'meta.json', 'checks.json']
  .map((p) => H.httpRequest({ url: B + p, json: true })));
const book = ledger.books[ledger.books.length - 1];
return [{ json: { generated: meta.generated, live_window: meta.windows.live, teasers,
  forecast_book: { file: book.file, months_of_new_data: book.months_of_new_data, us_picks: (book.us || []).length,
    us_hits: book.hits_us ?? null, canada_hits: book.hits_canada ?? null },
  checks: { total: checks.n, failing: checks.check } } }];
