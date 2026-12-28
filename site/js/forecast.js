// Forecast page: can a visitor forecast airline route decisions better than the model?
// Round 1 replays the backtest's top picks (outcomes known, revealed on request); round 2 asks
// open questions, kept in this browser (localStorage) and shareable as a link (URL hash).
// Play money only: nothing is sent anywhere. Data: data/forecast.json (export.forecast_data).
import { esc, fmtInt, fmtPct, getJSON } from "./util.js";

const STORE = "rr-forecast-v1";
const KIND = { launch: "new route", cut: "route to drop", world: "new route, any airline" };
const brier = (p, y) => (p - y) ** 2;
const mean = (xs) => xs.reduce((s, x) => s + x, 0) / xs.length;
const f2 = (x) => x.toFixed(3);

function place(q) {
  const one = (code, city) => (city && city !== code ? `${esc(city)} (${esc(code)})` : esc(code));
  return `${one(q.a, q.ca)} – ${one(q.b, q.cb)}`;
}

function slider(q, v, label) {
  return `<div class="fc-in"><input type="range" min="0" max="100" step="5" value="${v}" data-id="${esc(q.id)}"
    aria-label="${esc(label)}: your probability"><output>${v == null ? "–" : `${v}%`}</output></div>`;
}

function row(q, ask, v, extra = "") {
  const who = q.kind === "world" ? q.region : q.airline;
  return `<div class="fc-q" data-id="${esc(q.id)}">
    <div class="fc-txt"><span class="fc-who">${esc(who)} · ${KIND[q.kind]}</span>
      <b class="fc-route">${place(q)}</b><span class="fc-ask">${esc(ask)}</span>${extra}</div>
    ${slider(q, v ?? 50, `${who}, ${q.a}–${q.b}`)}
    <div class="fc-out" hidden></div>
  </div>`;
}

function group(title, rules, body) {
  return `<div class="fc-group"><h3>${esc(title)}</h3>${rules.map((r) => `<p class="small fc-rule">${esc(r)}</p>`).join("")}<div class="fc-grid">${body}</div></div>`;
}

function bindOutputs(host, onSet) {
  host.addEventListener("input", (e) => {
    const t = e.target;
    if (t.type !== "range") return;
    t.nextElementSibling.textContent = `${t.value}%`;
    t.closest(".fc-q").classList.remove("unset");
    onSet?.(t.dataset.id, +t.value);
  });
}

function initPast(P) {
  const list = document.getElementById("fc-past-list");
  const qs = P.questions;
  const asks = {
    launch: () => `Did it fly this route regularly in ${P.outcome_window}?`,
    cut: () => `Did it drop this route by ${P.outcome_window}?`,
  };
  list.innerHTML = ["launch", "cut"].map((k) => group(k === "launch" ? "New routes" : "Routes to drop", [P.rules[k]],
    qs.filter((q) => q.kind === k).map((q) => row(q, asks[k]())).join(""))).join("");
  bindOutputs(list);
  const btn = document.getElementById("fc-reveal"), again = document.getElementById("fc-again");
  const res = document.getElementById("fc-result");
  btn.addEventListener("click", () => {
    const you = new Map([...list.querySelectorAll("input[type=range]")].map((i) => [i.dataset.id, +i.value / 100]));
    let beat = 0, tie = 0;
    for (const q of qs) {
      const p = you.get(q.id), bY = brier(p, q.outcome), bM = brier(q.model, q.outcome);
      if (bY < bM) beat++; else if (bY === bM) tie++;
      const el = list.querySelector(`.fc-q[data-id="${CSS.escape(q.id)}"]`);
      const out = el.querySelector(".fc-out");
      out.innerHTML = `<span class="fc-tag ${q.outcome ? "yes" : "no"}">${q.outcome ? "Happened" : "Did not happen"}</span>
        <span>You ${fmtPct(p)}</span><span>Model ${fmtPct(q.model)}</span>
        <span class="fc-win">${bY < bM ? "You were closer" : bY > bM ? "Model was closer" : "Tied"}</span>`;
      out.hidden = false;
      el.classList.add(bY < bM ? "won" : "lost");
      el.querySelector("input").disabled = true;
    }
    const sY = mean(qs.map((q) => brier(you.get(q.id), q.outcome)));
    const sM = mean(qs.map((q) => brier(q.model, q.outcome)));
    const sB = mean(qs.map((q) => brier(q.base, q.outcome)));
    const hits = qs.filter((q) => q.outcome).length;
    res.innerHTML = `<p class="fc-verdict">You beat the model on <b>${fmtInt(beat)} of ${fmtInt(qs.length)}</b> questions${tie ? ` (tied on ${fmtInt(tie)})` : ""}.
      ${sY < sM ? "Over the whole round, your forecasts were better." : sY > sM ? "Over the whole round, the model's were better." : "Over the whole round, you tied."}</p>
      <div class="figs"><div><b>${f2(sY)}</b><span>Your Brier score</span></div>
      <div><b>${f2(sM)}</b><span>The model's</span></div>
      <div><b>${f2(sB)}</b><span>Naive: every route at its base rate</span></div></div>
      <p class="small">Lower is better. ${fmtInt(hits)} of the ${fmtInt(qs.length)} calls came true.</p>`;
    btn.hidden = true; again.hidden = false;
    res.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
  again.addEventListener("click", () => {
    for (const el of list.querySelectorAll(".fc-q")) {
      el.classList.remove("won", "lost");
      el.querySelector(".fc-out").hidden = true;
      const i = el.querySelector("input");
      i.disabled = false; i.value = 50; i.nextElementSibling.textContent = "50%";
    }
    res.innerHTML = ""; btn.hidden = false; again.hidden = true;
  });
}

const readStore = () => { try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch { return {}; } };
const writeStore = (o) => { try { localStorage.setItem(STORE, JSON.stringify(o)); } catch { /* private mode */ } };

function fromHash(ids) {
  const m = location.hash.match(/^#f=([^&]*)/);
  if (!m) return null;
  const out = {};
  for (const part of decodeURIComponent(m[1]).split(",")) {
    const [id, v] = part.split(":");
    const n = Number(v);
    if (ids.has(id) && Number.isInteger(n) && n >= 0 && n <= 100 && n % 5 === 0) out[id] = n;
  }
  return out;
}

function initOpen(O) {
  const list = document.getElementById("fc-open-list");
  const qs = O.questions, ids = new Set(qs.map((q) => q.id));
  const shared = fromHash(ids);
  let mine = Object.fromEntries(Object.entries(readStore()).filter(([k]) => ids.has(k)));
  const shown = shared || mine;
  const asks = {
    launch: () => "Will it start flying this route?",
    cut: () => "Will it drop this route?",
    world: () => "Will any airline start flying it nonstop?",
  };
  const rules = (k) => [...new Set(qs.filter((q) => q.kind === k).flatMap((q) => [q.rule, q.check]))];
  const body = (k) => qs.filter((q) => q.kind === k).map((q) => row(q, asks[k](), shown[q.id],
    `<span class="fc-model">Model: ${fmtPct(q.model)}</span>`)).join("");
  list.innerHTML = group("New US routes", rules("launch"), body("launch"))
    + group("US routes to drop", rules("cut"), body("cut"))
    + group("New routes worldwide", rules("world"), body("world"));
  for (const el of list.querySelectorAll(".fc-q")) {
    if (shown[el.dataset.id] == null) { el.classList.add("unset"); el.querySelector("output").textContent = "–"; }
  }
  const saved = document.getElementById("fc-saved"), banner = document.getElementById("fc-shared");
  const status = () => {
    const n = Object.keys(mine).length;
    saved.textContent = n ? `${fmtInt(n)} of ${fmtInt(qs.length)} forecasts saved in this browser only.` : "Move a slider to make a forecast. It is saved in this browser only.";
  };
  let viewingShared = !!shared;
  if (viewingShared) {
    banner.hidden = false;
    banner.textContent = `Showing ${fmtInt(Object.keys(shared).length)} forecasts from a shared link. Move any slider to keep them as yours, saved in this browser.`;
  }
  bindOutputs(list, (id, v) => {
    if (viewingShared) {  // adopt the shared set, then leave the link
      mine = { ...shared };
      viewingShared = false;
      banner.hidden = true;
      history.replaceState(null, "", location.pathname + location.search);
    }
    mine[id] = v;
    writeStore(mine);
    status();
  });
  status();
  const link = document.getElementById("fc-link");
  document.getElementById("fc-share").addEventListener("click", async () => {
    const src = viewingShared ? shared : mine;
    const keys = qs.map((q) => q.id).filter((id) => src[id] != null);
    if (!keys.length) { saved.textContent = "Make at least one forecast first."; return; }
    const url = `${location.origin}${location.pathname}#f=${keys.map((id) => `${id}:${src[id]}`).join(",")}`;
    link.value = url; link.hidden = false; link.select();
    try { await navigator.clipboard.writeText(url); saved.textContent = "Link copied. It holds your forecasts; nothing is stored anywhere else."; }
    catch { saved.textContent = "Copy the link above. It holds your forecasts; nothing is stored anywhere else."; }
  });
  document.getElementById("fc-clear").addEventListener("click", () => {
    mine = {}; writeStore(mine); viewingShared = false; banner.hidden = true; link.hidden = true;
    if (location.hash) history.replaceState(null, "", location.pathname + location.search);
    for (const el of list.querySelectorAll(".fc-q")) {
      el.classList.add("unset");
      const i = el.querySelector("input"); i.value = 50; i.nextElementSibling.textContent = "–";
    }
    status();
  });
}

export async function initForecast(D) {
  const F = await getJSON("data/forecast.json");
  const P = F.past, O = F.open;
  const hits = P.questions.filter((q) => q.outcome).length;
  const nAir = new Set(P.questions.map((q) => q.brand)).size;
  document.getElementById("fc-lede").innerHTML = `From data for ${esc(P.test_window)}, the model picked one new route and one route to drop for each of ${fmtInt(nAir)} US airlines: <b>${fmtInt(P.questions.length)} calls</b>. <b>${fmtInt(hits)}</b> came true in ${esc(P.outcome_window)}. Put your own probability on each, then see who forecast better.`;
  document.getElementById("fc-sub").textContent = "Play money only: no sign-up, and nothing you enter leaves this browser. Each forecast is scored with the Brier score, the squared gap between your probability and what happened (1 if it happened, 0 if not), averaged over the round. Lower is better; saying 50% every time scores 0.250.";
  document.getElementById("fc-past-note").textContent = `${P.selection} The model's probabilities and the outcomes stay hidden until you press Reveal.`;
  document.getElementById("fc-open-note").textContent = `${O.selection} Nobody knows these outcomes yet. The model's probability is shown next to each.`;
  const br = P.base_rate;
  document.getElementById("fc-method").innerHTML = `How the questions were chosen: by the fixed rules above, never by hand. The model's probabilities in round 1 come from the backtest: a model trained only on data before ${esc(P.test_window)}, as on the <a href="track-record.html">Track record</a> page. The naive forecast gives every question the share of all candidates that came true in that backtest: ${fmtPct(br.launch, 1)} of possible new routes and ${fmtPct(br.cut, 1)} of routes flown. Round 1's answers sit in this page's public data file (data/forecast.json), as with any static site; round 2's are not known to anyone yet.`;
  initPast(P);
  initOpen(O);
  // a shared link opened over this page (same document): read it afresh
  window.addEventListener("hashchange", () => { if (location.hash.startsWith("#f=")) location.reload(); });
}
