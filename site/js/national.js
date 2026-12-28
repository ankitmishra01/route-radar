// "Across all airlines": best new routes and an action for every flown route, filterable and sortable.
import { CSV_BTN, bindCSV, esc, fmtInt, fmtMoney, fmtPct, getJSON } from "./util.js";

const ACTION_TEXT = {
  Cut: "loses money every month it flies, needs far more seats sold than it fills, and its connecting revenue does not cover the loss",
  Reprice: "fills at least as well as the airline's typical route yet still loses money: the fare is too low for the cost",
  Trim: "profitable over the year but loses money in some months: fly less then",
  Watch: "loses money over the year without meeting the cut test in all four ways of splitting overhead costs",
  EAS: "carries a federal Essential Air Service subsidy",
};

export function initNational(D, onPick) {
  return getJSON("data/national.json").then((N) => {
    const name = (b) => D.meta.brand_profile[b]?.name || b;
    const launch = N.launch.map((r) => Object.fromEntries(N.launch_cols.map((c, i) => [c, r[i]])));
    const acts = N.actions.map((r) => Object.fromEntries(N.action_cols.map((c, i) => [c, r[i]])));
    const brandSel = document.getElementById("nat-brand"), actSel = document.getElementById("nat-act"), aptIn = document.getElementById("nat-apt");
    brandSel.insertAdjacentHTML("beforeend", Object.keys(D.meta.brand_profile).sort((a, b) => name(a).localeCompare(name(b)))
      .map((b) => `<option value="${b}">${esc(name(b))}</option>`).join(""));
    actSel.insertAdjacentHTML("beforeend", Object.keys(ACTION_TEXT).filter((k) => N.action_counts[k])
      .map((k) => `<option value="${k}">${k} (${fmtInt(N.action_counts[k])})</option>`).join(""));
    const c = N.action_counts, total = Object.values(c).reduce((s, v) => s + v, 0);
    document.getElementById("nat-sub").textContent =
      `${fmtInt(launch.length)} new routes the model expects airlines to launch and estimates would make money, and an action for each of ${fmtInt(total)} routes flown today: ${fmtInt(c.Keep || 0)} keep, ${fmtInt(c.Trim || 0)} trim some months, ${fmtInt(c.Reprice || 0)} reprice, ${fmtInt(c.Cut || 0)} cut, ${fmtInt(c.Watch || 0)} watch, ${fmtInt(c.EAS || 0)} subsidized.`;
    document.getElementById("nat-launch-note").textContent = "Ranked by how closely each route matches routes airlines really launched. Margin is the first-year estimate on the airline's usual aircraft.";
    document.getElementById("nat-act-note").innerHTML = Object.entries(ACTION_TEXT).map(([k, v]) => `<span class="act act-${k}">${k}</span> ${esc(v)}.`).join(" ");

    const spec = {
      launch: { rows: launch, sort: ["prob", -1], cols: [
        ["Airline", (r) => esc(name(r.brand)), "brand"], ["Route", (r) => `${r.a}–${r.b}`, "a"],
        ["Fit", (r) => fmtPct(r.prob, 1), "prob", 1], ["Fare", (r) => fmtMoney(r.fare), "fare", 1],
        ["Must fill", (r) => (r.be_lf > 1 || r.be_lf < 0 ? "&gt;100%" : fmtPct(r.be_lf)), "be_lf", 1],
        ["Est. margin", (r) => fmtMoney(r.margin), "margin", 1],
        ["Chance of profit", (r) => (r.p_profit == null ? "–" : fmtPct(r.p_profit)), "p_profit", 1],
        ["Per air hour", (r) => fmtMoney(r.mph), "mph", 1]] },
      actions: { rows: acts, sort: ["margin", 1], cols: [
        ["Airline", (r) => esc(name(r.brand)), "brand"], ["Route", (r) => `${r.a}–${r.b}`, "a"],
        ["Action", (r) => `<span class="act act-${r.action}">${r.action}</span>`, "action"],
        ["Margin", (r) => fmtMoney(r.margin), "margin", 1], ["Filled", (r) => fmtPct(r.lf), "lf", 1],
        ["Break-even", (r) => (r.be_lf > 1 || r.be_lf < 0 ? "&gt;100%" : fmtPct(r.be_lf)), "be_lf", 1],
        ["Per air hour", (r) => fmtMoney(r.mph), "mph", 1],
        ["Subsidy", (r) => (r.sub ? fmtMoney(r.sub) : ""), "sub", 1]] },
      airports: { rows: N.airports.map((r) => Object.fromEntries(N.airport_cols.map((c, i) => [c, r[i]]))), sort: ["od", -1], cols: [
        ["Airport", (r) => esc(r.apt), "apt"], ["Travellers a year", (r) => fmtInt(r.od), "od", 1],
        ["Must connect", (r) => fmtPct(r.conn_share), "conn_share", 1], ["Nonstop routes", (r) => fmtInt(r.routes), "routes", 1],
        ["Airlines", (r) => fmtInt(r.airlines), "airlines", 1], ["Route margin", (r) => fmtMoney(r.margin), "margin", 1],
        ["Biggest airline", (r) => esc(name(r.top)), "top"]] },
    };
    // the download: every filtered row, in the table's order, values unformatted
    const air = [["airline", (r) => name(r.brand)], ["airline_code", "brand"], ["from", "a"], ["to", "b"]];
    const CSV = {
      launch: [...air, ["fit", "prob"], ["fare_usd", "fare"], ["must_fill_share", "be_lf"], ["est_margin_usd_a_year", "margin"],
        ["chance_of_profit", "p_profit"], ["margin_per_air_hour_usd", "mph"]],
      actions: [...air, ["action", "action"], ["margin_usd_a_year", "margin"], ["seats_filled_share", "lf"], ["break_even_share", "be_lf"],
        ["margin_per_air_hour_usd", "mph"], ["subsidy_usd_a_year", "sub"]],
      airports: [["airport", "apt"], ["travellers_a_year", "od"], ["must_connect_share", "conn_share"], ["nonstop_routes", "routes"],
        ["airlines", "airlines"], ["route_margin_usd_a_year", "margin"], ["biggest_airline", (r) => name(r.top)], ["biggest_airline_code", "top"]],
    };
    const PAGE = 25, limit = { launch: PAGE, actions: PAGE, airports: PAGE };  // short first, more on request
    const draw = (key) => {
      const s = spec[key], b = brandSel.value, a = aptIn.value.trim().toUpperCase(), act = actSel.value;
      let rows = key === "airports" ? s.rows.filter((r) => !a || r.apt === a)
        : s.rows.filter((r) => (!b || r.brand === b) && (!a || r.a === a || r.b === a) && (key === "launch" || !act || r.action === act));
      const [k, dir] = s.sort;
      rows = [...rows].sort((x, y) => (typeof x[k] === "string" ? x[k].localeCompare(y[k]) : (x[k] ?? -Infinity) - (y[k] ?? -Infinity)) * dir);
      const shown = rows.slice(0, limit[key]);
      document.getElementById(`nat-${key}`).innerHTML = `<table><thead><tr>${s.cols.map(([h, , f, n]) =>
        `<th class="${n ? "n" : ""}" data-k="${f}" ${f === k ? `aria-sort="${dir > 0 ? "ascending" : "descending"}"` : ""} tabindex="0">${h}${f === k ? (dir > 0 ? " ↑" : " ↓") : ""}</th>`).join("")}</tr></thead>
        <tbody>${shown.map((r, i) => `<tr tabindex="0" data-i="${i}">${s.cols.map(([, fn, , n]) => `<td class="${n ? "n" : ""}">${fn(r)}</td>`).join("")}</tr>`).join("")}</tbody></table>
        ${rows.length > shown.length ? `<p class="more-row"><span class="small">Top ${fmtInt(shown.length)} of ${fmtInt(rows.length)}</span> <button type="button" class="ghost more">Show ${fmtInt(Math.min(PAGE * 4, rows.length - shown.length))} more</button> ${CSV_BTN}</p>` : rows.length ? `<p class="more-row">${CSV_BTN}</p>` : `<p class="small">No routes match. Clear a filter.</p>`}`;
      const host = document.getElementById(`nat-${key}`);
      bindCSV(host, key, CSV[key], rows);
      host.querySelector(".more")?.addEventListener("click", () => { limit[key] += PAGE * 4; draw(key); });
      host.querySelectorAll("th").forEach((th) => {
        const go = () => { const f = th.dataset.k; s.sort = [f, s.sort[0] === f ? -s.sort[1] : (["brand", "a", "action", "apt", "top"].includes(f) ? 1 : -1)]; draw(key); };
        th.addEventListener("click", go);
        th.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
      });
      host.querySelectorAll("tbody tr").forEach((tr) => {
        const r = shown[+tr.dataset.i];
        const go = () => (key === "airports" ? onPick(r.apt, null) : onPick(r.a, r.b));
        tr.addEventListener("click", go);
        tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
      });
    };
    // filters live in the address (?airline=DL&apt=ATL&action=Cut), so a link can open a filtered view
    const q = new URLSearchParams(location.search);
    if (q.get("apt")) aptIn.value = q.get("apt").toUpperCase().slice(0, 4);
    if (q.get("airline") && [...brandSel.options].some((o) => o.value === q.get("airline"))) brandSel.value = q.get("airline");
    if (q.get("action") && [...actSel.options].some((o) => o.value === q.get("action"))) actSel.value = q.get("action");
    const sync = () => {
      const p = new URLSearchParams();
      if (brandSel.value) p.set("airline", brandSel.value);
      if (aptIn.value.trim()) p.set("apt", aptIn.value.trim().toUpperCase());
      if (actSel.value) p.set("action", actSel.value);
      history.replaceState(null, "", `${location.pathname}${p.toString() ? `?${p}` : ""}`);
    };
    const both = () => { sync(); Object.keys(limit).forEach((k) => (limit[k] = PAGE)); draw("launch"); draw("actions"); draw("airports"); };
    brandSel.addEventListener("change", both);
    actSel.addEventListener("change", () => { sync(); limit.actions = PAGE; draw("actions"); });
    aptIn.addEventListener("input", both);
    both();
  });
}
