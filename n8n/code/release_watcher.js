// Release watcher: has BTS published a T-100 month newer than the one Route Radar is built on?
// Reads three public pages; writes nothing. Remembers the last month it acted on (workflow static data)
// so a release triggers one refresh, not one a day.
const H = this.helpers;
const MONTHS = ['january','february','march','april','may','june','july','august','september','october','november','december'];
const page = await H.httpRequest({ url: 'https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FIM&QO_fu146_anzr=Nv4%20Pn44vr45',
  headers: { 'User-Agent': 'Mozilla/5.0 (route-radar release watcher)' } });
const m = /Latest Available Data:\s*([A-Za-z]+)\s+(\d{4})/.exec(String(page));
if (!m) return [{ json: { status: 'parse_failed', note: 'TranStats page layout changed: "Latest Available Data" not found' } }];
const bts = Number(m[2]) * 100 + MONTHS.indexOf(m[1].toLowerCase()) + 1;
const meta = await H.httpRequest({ url: 'https://ankitmishra01.github.io/route-radar/data/meta.json', json: true });
const site = meta.global.windows.T100.end;
const cfg = await H.httpRequest({ url: 'https://raw.githubusercontent.com/ankitmishra01/route-radar/main/src/route_radar/config.py' });
const c = String(cfg);
const lastYear = Number((/^DATA_LAST_YEAR\s*=\s*(\d{4})/m.exec(c) || [])[1])
  || Number((/^T100_YEARS = list\(range\(\d{4}, (\d{4})\)\)/m.exec(c) || [])[1]) - 1;  // before the constant existed
const memo = $getWorkflowStaticData('global');
let status = 'up_to_date';
if (bts > site) status = Math.floor(bts / 100) > lastYear ? 'year_bump_needed' : 'new_month';
if (status !== 'up_to_date' && memo.lastActedOn === bts) status = 'already_handled';
if (status === 'new_month' || status === 'year_bump_needed') memo.lastActedOn = bts;
return [{ json: { status, bts_latest: bts, bts_label: `${m[1]} ${m[2]}`, site_latest: site, data_last_year: lastYear,
  checked_at: new Date().toISOString() } }];
