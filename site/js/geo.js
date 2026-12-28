// Map rendering on an aeronautical-chart base: projection fitting, arcs, animation.
import { reducedMotion } from "./util.js";

const WORLD = "https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-50m.json";
const STATES = "https://cdn.jsdelivr.net/npm/us-atlas@3.0.1/states-10m.json";
let basePromise = null, statesPromise = null;

/** Countries (every map). */
export function loadBase() {
  basePromise ||= d3.json(WORLD).then((w) => ({ land: topojson.feature(w, w.objects.countries) }));
  return basePromise;
}
/** US state lines: the US map draws them at once; the world map adds them after its first paint. */
export function loadStates() {
  statesPromise ||= d3.json(STATES).then((s) => topojson.mesh(s, s.objects.states, (a, b) => a !== b));
  return statesPromise;
}

export class MapView {
  constructor(svg, { kind = "world" } = {}) {
    this.svg = d3.select(svg);
    this.kind = kind;
    this.projection = kind === "world"
      ? d3.geoNaturalEarth1()
      : d3.geoConicConformal().parallels([33, 45]).rotate([96, 0]);
    this.path = d3.geoPath(this.projection);
    this.g = this.svg.append("g");
    this.gBase = this.g.append("g");
    this.gNet = this.g.append("g").attr("class", "netlayer");
    this.gLines = this.g.append("g");
    this.gTop = this.g.append("g");
    this.gLabels = this.g.append("g");
    this.redrawers = [];
    new ResizeObserver(() => this.resize()).observe(svg);
  }

  size() {
    const r = this.svg.node().getBoundingClientRect();
    return [Math.max(r.width, 300), Math.max(r.height, 200)];
  }

  async init() {
    const [base, states] = await Promise.all([loadBase(), this.kind === "us" ? loadStates() : null]);
    this.base = base;
    const [w, h] = this.size();
    this.svg.attr("viewBox", `0 0 ${w} ${h}`);
    this.gBase.append("path").datum({ type: "Sphere" }).attr("class", "sphere");
    this.gBase.append("path").datum(d3.geoGraticule10()).attr("class", "graticule");
    this.gBase.append("path").datum(base.land).attr("class", "land");
    // same place in the layer order either way; empty until the lines arrive
    const st = this.gBase.append("path").datum(states || { type: "MultiLineString", coordinates: [] }).attr("class", "states");
    if (!states) {
      const later = window.requestIdleCallback || ((f) => setTimeout(f, 200));
      later(() => loadStates().then((s) => st.datum(s).attr("d", this.path)).catch(() => {}));
    }
    this.fitTo({ type: "Sphere" }, 0);
    return this;
  }

  resize() {
    if (!this.base) return;
    const [w, h] = this.size();
    this.svg.attr("viewBox", `0 0 ${w} ${h}`);
    if (this.lastFit) this.fitTo(this.lastFit.obj, 0, this.lastFit.pad);
  }

  render() {
    this.gBase.selectAll("path").attr("d", this.path);
    if (this.drawNet) this.drawNet();
    for (const f of this.redrawers) f();
  }

  /** The inhabited world (no Antarctica), centred on Europe and Africa, kept clear of the search panel. */
  fitWorld(duration = 0) {
    // points along the edges of the inhabited band; the fixed rotation keeps the dateline at the edge
    const pts = d3.range(-168, 191, 6).flatMap((lon) => [[lon, -47], [lon, 72], [lon, 0]]);
    const box = { type: "MultiPoint", coordinates: pts, rotate: [-11, 0] };
    return this.fitTo(box, duration, () => this.openPad());
  }

  /** Contiguous US with Alaska's and Hawaii's main gateways in reach, kept clear of the side panel. */
  fitUS(duration = 0) {
    return this.fitTo({ type: "MultiPoint", coordinates: [[-124.5, 48.5], [-67, 45], [-80, 25], [-117, 32.5]] },
      duration, () => this.openPad());
  }

  /** Before any result: keep the map clear of the search panel, beside it or below it,
   * whichever leaves the bigger world (it is about twice as wide as it is tall). */
  openPad() {
    const [w, h] = this.size();
    const svg = this.svg.node().getBoundingClientRect();
    // a map outside the route checker (the landing page's) has no panel to keep clear of
    if (!this.svg.node().closest(".checker")) return { l: 8, r: 8, t: 8, b: 8 };
    const panel = document.querySelector(".plotter")?.getBoundingClientRect();
    if (!panel) return { l: 500, r: 40, t: 50, b: 60 };
    // phone layout: the panel sits above the map, so the whole box is free
    if (panel.bottom <= svg.top + 1 || panel.top >= svg.bottom - 1) return { l: 12, r: 12, t: 12, b: 12 };
    const right = panel.right - svg.left + 24, below = panel.bottom - svg.top + 16;
    const side = Math.min((w - right - 24) / 2, h - 60), under = Math.min((w - 48) / 2, h - below - 24);
    if (under < side) return { l: right, r: 24, t: 30, b: 30 };
    // below the panel: keep clear of the map legend too when it sits in that band
    const lg = document.querySelector(".map-legend")?.getBoundingClientRect();
    const r = lg && lg.width && lg.top < svg.bottom && lg.left > svg.left + w / 2 ? Math.max(24, svg.right - lg.left + 16) : 24;
    return { l: 24, r, t: below, b: 24 };
  }

  /**
   * Today's network as great circles (width = passengers) and airports sized by traffic. Published
   * routes are ink blue, estimated ones amber and dashed. Drawn under everything else; it stays,
   * dimmed, while a route is checked. rows: [[a, b, pax, kind, ...], ...] (kind "est" = estimated);
   * apt: Map code -> {lon, lat}. on: {arc(evt|null, link), arcClick(link), hub(evt|null, hub), hubClick(hub)}.
   */
  network(rows, apt, on = {}) {
    const links = rows.map((row) => ({ A: apt.get(row[0]), B: apt.get(row[1]), pax: row[2], est: row[3] === "est", row }))
      .filter((l) => l.A && l.B);
    const w = d3.scaleSqrt().domain([0, d3.max(links, (l) => l.pax)]).range([0.4, 2.8]);
    const tot = d3.rollup(links.flatMap((l) => [[l.A, l], [l.B, l]]), (v) => ({
      pax: d3.sum(v, (x) => x[1].pax), n: v.length, est: v.every((x) => x[1].est) }), (x) => x[0]);
    const hubs = [...tot].map(([a, t]) => ({ a, ...t })).sort((x, y) => y.pax - x.pax).slice(0, this.size()[0] < 700 ? 30 : 80);
    const r = d3.scaleSqrt().domain([0, hubs[0]?.pax || 1]).range(this.size()[0] < 700 ? [1, 4.5] : [1.5, 7]);
    this.gNet.selectAll("*").remove();
    const paths = this.gNet.append("g").selectAll("path").data(links).join("path")
      .attr("class", (l) => (l.est ? "netarc est" : "netarc")).attr("stroke-width", (l) => w(l.pax));
    const hits = this.gNet.append("g").attr("class", "nethits").selectAll("path").data(links).join("path").attr("class", "nethit");
    const dots = this.gNet.append("g").selectAll("circle").data(hubs).join("circle")
      .attr("class", (h) => (h.est ? "nethub est" : "nethub")).attr("r", (h) => r(h.pax));
    const gLab = this.gNet.append("g");
    const hot = (l) => paths.classed("hot", (x) => x === l);
    hits.on("mousemove", (e, l) => { hot(l); on.arc?.(e, l); })
      .on("mouseleave", () => { hot(null); on.arc?.(null); })
      .on("click", (e, l) => on.arcClick?.(l));
    dots.on("mousemove", (e, h) => { paths.classed("hot", (x) => x.A === h.a || x.B === h.a); on.hub?.(e, h); })
      .on("mouseleave", () => { hot(null); on.hub?.(null); })
      .on("click", (e, h) => on.hubClick?.(h));
    let t = reducedMotion() ? 1 : 0;
    // labels: the busiest hub in each world region first, then the next busiest that fit, tested
    // against boxes in screen pixels so names never overlap
    const region = (a) => (a.lon < -30 ? (a.lat > 12 ? "na" : "sa") : a.lon < 45 ? (a.lat > 36 ? "eu" : "af")
      : a.lon < 63 ? "me" : a.lon < 92 ? "sas" : a.lat > 20 ? "eas" : a.lat > -10 ? "sea" : "oc");
    const placeLabels = () => {
      const [W] = this.size();
      const max = W < 700 ? 6 : 22;
      const first = [], seen = new Set();
      for (const h of hubs) { const g = region(h.a); if (!seen.has(g)) { seen.add(g); first.push(h); } }
      const order = [...first, ...hubs.filter((h) => !first.includes(h))];
      const boxes = [], named = [];
      for (const h of order) {
        if (named.length >= max) break;
        const p = this.projection([h.a.lon, h.a.lat]);
        if (!p) continue;
        const b = [p[0] + 5, p[1] - 15, p[0] + 5 + 24, p[1] - 3];
        const clash = boxes.some((o) => b[0] < o[2] + 3 && b[2] + 3 > o[0] && b[1] < o[3] + 2 && b[3] + 2 > o[1]);
        if (!clash) { boxes.push(b); named.push({ h, p }); }
      }
      gLab.selectAll("text").data(named, (d) => d.h.a.i).join("text").attr("class", "nethub-label")
        .text((d) => d.h.a.i).attr("transform", (d) => `translate(${d.p[0] + 5},${d.p[1] - 5})`);
    };
    this.drawNet = () => {
      const d = (l) => this.path(this.line(l.A, l.B));
      paths.attr("d", d);
      if (t < 1) paths.attr("stroke-dasharray", function () { const n = this.getTotalLength(); return `${n} ${n}`; })
        .attr("stroke-dashoffset", function (l, i) { const n = this.getTotalLength(); return n * (1 - Math.min(1, Math.max(0, t * 1.6 - (i / links.length) * 0.6))); });
      else { paths.attr("stroke-dasharray", (l) => (l.est ? "3 3" : null)).attr("stroke-dashoffset", null); hits.attr("d", d); }
      dots.attr("transform", (h) => `translate(${this.projection([h.a.lon, h.a.lat])})`).attr("opacity", Math.min(1, t * 2));
      placeLabels();
      gLab.attr("opacity", Math.max(0, t * 2 - 1));
    };
    this.drawNet();
    if (t >= 1) return Promise.resolve();
    // one orchestrated reveal: the busiest routes draw in first
    return new Promise((resolve) => {
      this.svg.transition("net").duration(1800).ease(d3.easeCubicOut)
        .tween("net", () => (k) => { t = k; this.drawNet(); })
        .on("end", () => { t = 1; this.drawNet(); resolve(); }).on("interrupt", () => { t = 1; this.drawNet(); resolve(); });
    });
  }

  dimNetwork(on) { this.gNet.classed("muted", on); }

  onRender(f) { this.redrawers.push(f); }
  clearRenderers() { this.redrawers = []; }

  /** Fit the projection to a GeoJSON object, animating scale/translate/rotation. */
  fitTo(obj, duration = 900, pad = null) {
    this.lastFit = { obj, pad };
    const [w, h] = this.size();
    // a padding function is measured again on every resize (the search panel changes size with the page)
    const p = (typeof pad === "function" ? pad() : pad) || { l: 24, r: 24, t: 24, b: 24 };
    const p0 = { s: this.projection.scale(), t: this.projection.translate(), r: this.projection.rotate() };
    if (this.kind === "world" && obj.rotate) {
      this.projection.rotate(obj.rotate);
    } else if (this.kind === "world" && obj.type !== "Sphere") {
      const c = d3.geoCentroid(obj);
      this.projection.rotate([-c[0], 0]);
    } else if (this.kind === "world") {
      this.projection.rotate([0, 0]);
    }
    this.projection.fitExtent([[p.l, p.t], [w - p.r, h - p.b]], obj);
    const p1 = { s: this.projection.scale(), t: this.projection.translate(), r: this.projection.rotate() };
    if (!duration || reducedMotion()) { this.render(); return Promise.resolve(); }
    const is = d3.interpolate(p0.s, p1.s), it = d3.interpolate(p0.t, p1.t), ir = d3.interpolate(p0.r, p1.r);
    return new Promise((resolve) => {
      // named transitions on this map's own SVG: an unnamed d3.transition() binds to the
      // document, so the two maps on the page would cancel each other's animations
      this.svg.transition("fit").duration(duration).ease(d3.easeCubicInOut)
        .tween("fit", () => (k) => {
          this.projection.scale(is(k)).translate(it(k)).rotate(ir(k));
          this.render();
        })
        .on("end", resolve).on("interrupt", resolve);
    });
  }

  line(a, b) {
    return { type: "LineString", coordinates: [[a.lon, a.lat], [b.lon, b.lat]] };
  }

  /** Draw the checked course: magenta great-circle that draws itself, then a plane flies it. */
  async course(a, b, { duration = 1600, via = null, areas = [] } = {}) {
    this.gTop.selectAll("*").remove();
    this.gLabels.selectAll("*").remove();
    // closed airspace the airline must go around: shaded, with the straight course it cannot take
    const shade = areas.flatMap((r) => r.polys.map((p) => {
      const g = { type: "Polygon", coordinates: [p.ring] };
      return d3.geoArea(g) > 2 * Math.PI ? { type: "Polygon", coordinates: [p.ring.slice().reverse()] } : g;
    }));
    const zones = this.gTop.selectAll("path.air-zone").data(shade).join("path").attr("class", "air-zone");
    const direct = via ? this.gTop.append("path").datum(this.line(a, b)).attr("class", "course-direct") : null;
    const ls = via ? { type: "LineString", coordinates: via } : this.line(a, b);
    const halo = this.gTop.append("path").datum(ls).attr("class", "course-halo");
    const path = this.gTop.append("path").datum(ls).attr("class", "course");
    const dots = this.gTop.selectAll("circle").data([a, b]).join("circle").attr("class", "apt").attr("r", 5);
    const labels = this.gLabels.selectAll("text").data([a, b]).join("text").attr("class", "apt-label")
      .text((d) => d.i);
    const plane = this.gTop.append("path").attr("class", "plane")
      .attr("d", "M0,-7 L2,-2 L9,1 L9,3 L2,1.5 L1.5,6 L4,8 L4,9 L0,8 L-4,9 L-4,8 L-1.5,6 L-2,1.5 L-9,3 L-9,1 L-2,-2 Z")
      .attr("opacity", 0);
    // along the flown path, one great-circle leg at a time
    const pts = ls.coordinates, legs = pts.slice(1).map((q, i) => d3.geoDistance(pts[i], q));
    const total = legs.reduce((x, y) => x + y, 0) || 1;
    const interp = (t) => {
      let d = t * total;
      for (let i = 0; i < legs.length; i++) {
        if (d <= legs[i] || i === legs.length - 1) return d3.geoInterpolate(pts[i], pts[i + 1])(legs[i] ? Math.min(1, d / legs[i]) : 0);
        d -= legs[i];
      }
      return pts[pts.length - 1];
    };
    let progress = reducedMotion() ? 1 : 0;
    const draw = () => {
      zones.attr("d", this.path);
      if (direct) direct.attr("d", this.path);
      halo.attr("d", this.path);
      path.attr("d", this.path);
      dots.attr("transform", (d) => `translate(${this.projection([d.lon, d.lat])})`);
      labels.attr("transform", (d) => {
        const [x, y] = this.projection([d.lon, d.lat]);
        return `translate(${x + 8},${y - 8})`;
      });
      const len = path.node().getTotalLength() || 0;
      path.attr("stroke-dasharray", `${len} ${len}`).attr("stroke-dashoffset", len * (1 - progress));
      halo.attr("stroke-dasharray", `${len} ${len}`).attr("stroke-dashoffset", len * (1 - progress));
      if (progress > 0 && progress < 1) {
        const p = this.projection(interp(progress));
        const q = this.projection(interp(Math.min(progress + 0.01, 1)));
        const ang = (Math.atan2(q[1] - p[1], q[0] - p[0]) * 180) / Math.PI + 90;
        plane.attr("opacity", 1).attr("transform", `translate(${p}) rotate(${ang}) scale(1.3)`);
      } else {
        plane.attr("opacity", 0);
      }
    };
    this.clearRenderers();
    this.onRender(draw);
    await this.fitTo({ type: "MultiPoint", coordinates: via || [[a.lon, a.lat], [b.lon, b.lat]] },
      900, this.coursePad());
    if (reducedMotion()) { draw(); return; }
    await new Promise((resolve) => {
      this.svg.transition("fly").duration(duration).ease(d3.easeSinInOut)
        .tween("fly", () => (k) => { progress = k; draw(); })
        .on("end", resolve).on("interrupt", resolve);
    });
    progress = 1;
    draw();
  }

  coursePad() {
    const [w] = this.size();
    if (w < 900) return { l: 40, r: 40, t: 40, b: 40 };
    // keep the course clear of the two floating panels (search across the top, or beside it)
    const svg = this.svg.node().getBoundingClientRect();
    const panel = document.querySelector(".plotter")?.getBoundingClientRect();
    // the result panel: 500px wide, 40px from the edge
    const r = Math.min(600, w * 0.48);
    if (panel && panel.width > 520) return { l: 40, r, t: panel.bottom - svg.top + 30, b: 50 };
    return { l: Math.min(520, w * 0.36), r, t: 90, b: 90 };
  }

  /** Fan of candidate routes out of one airport, drawn one after another. */
  fan(origin, dests, cls = "rec-launch", onHover = null) {
    this.gLines.selectAll("*").remove();
    const lines = dests.map((d) => ({ d, ls: this.line(origin, d.apt) }));
    const sel = this.gLines.selectAll("path.fan").data(lines).join("path").attr("class", `fan ${cls}`);
    const hits = this.gLines.selectAll("path.hit").data(lines).join("path").attr("class", "hit");
    const dots = this.gLines.selectAll("circle").data(lines).join("circle").attr("class", "apt").attr("r", 3.5);
    const labs = this.gLines.selectAll("text").data(lines).join("text").attr("class", "apt-label").text((x) => x.d.apt.i);
    const home = this.gLines.append("circle").attr("class", "apt").attr("r", 6).attr("stroke-width", 2);
    const homeLab = this.gLines.append("text").attr("class", "apt-label").text(origin.i).style("font-size", "14px");
    if (onHover) hits.on("mousemove", (e, x) => onHover(e, x.d)).on("mouseleave", () => onHover(null));
    let t = reducedMotion() ? 1 : 0;
    const draw = () => {
      sel.attr("d", (x) => this.path(x.ls)).each(function (x, i) {
        const len = this.getTotalLength();
        const local = Math.max(0, Math.min(1, t * lines.length * 0.6 - i * 0.5));
        d3.select(this).attr("stroke-dasharray", `${len} ${len}`).attr("stroke-dashoffset", len * (1 - local));
      });
      hits.attr("d", (x) => this.path(x.ls));
      const [hx, hy] = this.projection([origin.lon, origin.lat]);
      home.attr("transform", `translate(${hx},${hy})`);
      homeLab.attr("transform", `translate(${hx + 9},${hy + 16})`);
      dots.attr("transform", (x) => `translate(${this.projection([x.d.apt.lon, x.d.apt.lat])})`);
      labs.attr("transform", (x) => {
        const [px, py] = this.projection([x.d.apt.lon, x.d.apt.lat]);
        return `translate(${px + 6},${py - 6})`;
      });
    };
    this.onRender(draw);
    const pts = [[origin.lon, origin.lat], ...dests.map((d) => [d.apt.lon, d.apt.lat])];
    this.fitTo({ type: "MultiPoint", coordinates: pts }, 900, () => this.coursePad()).then(() => {
      if (reducedMotion()) { draw(); return; }
      this.svg.transition("fan").duration(1800).ease(d3.easeLinear).tween("fan", () => (k) => { t = k; draw(); });
    });
  }
}
