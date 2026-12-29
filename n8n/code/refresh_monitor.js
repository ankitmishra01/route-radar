// Refresh monitor: look at the latest run of the monthly refresh workflow and the published checks.
// Public GitHub API (no token needed for a public repo); remembers the last run it reported on.
const H = this.helpers;
const runs = await H.httpRequest({ url: 'https://api.github.com/repos/ankitmishra01/route-radar/actions/workflows/refresh.yml/runs?per_page=1',
  headers: { 'User-Agent': 'route-radar-n8n', Accept: 'application/vnd.github+json' }, json: true });
const run = (runs.workflow_runs || [])[0];
if (!run) return [{ json: { status: 'no_runs' } }];
const memo = $getWorkflowStaticData('global');
if (run.status !== 'completed') return [{ json: { status: 'running', run_id: run.id } }];
if (memo.lastRunId === run.id) return [{ json: { status: 'already_reported', run_id: run.id } }];
memo.lastRunId = run.id;
const checks = await H.httpRequest({ url: 'https://ankitmishra01.github.io/route-radar/data/checks.json', json: true });
const failing = (checks.items || []).filter((x) => x[2] === 'CHECK').map((x) => ({ num: x[0], area: x[1] }));
const ok = run.conclusion === 'success' && checks.check === 0;
return [{ json: { status: ok ? 'passed' : 'failed', run_id: run.id, run_url: run.html_url, conclusion: run.conclusion,
  started: run.run_started_at, checks: { total: checks.n, pass: checks.pass, info: checks.info, failing: checks.check }, failing_checks: failing } }];
