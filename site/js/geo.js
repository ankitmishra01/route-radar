// Map rendering on an aeronautical-chart base: projection fitting, arcs, animation.
import { reducedMotion } from "./util.js";

const WORLD = "https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-50m.json";
const STATES = "https://cdn.jsdelivr.net/npm/us-atlas@3.0.1/states-10m.json";
let basePromise = null;

export function loadBase() {
  if (!basePromise) {
    basePromise = Promise.all([d3.json(WORLD), d3.json(STATES)]).then(([w, s]) => ({
      land: topojson.feature(w, w.objects.countries),
      states: topojson.mesh(s, s.objects.states, (a, b) => a !== b),
    }));
  }
  return basePromise;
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
    const base = await loadBase();
    this.base = base;
    const [w, h] = this.size();
    this.svg.attr("viewBox", `0 0 ${w} ${h}`);
    this.gBase.append("path").datum({ type: "Sphere" }).attr("class", "sphere");
    this.gBase.append("path").datum(d3.geoGraticule10()).attr("class", "graticule");
    this.gBase.append("path").datum(base.land).attr("class", "land");
    this.gBase.append("path").datum(base.states).attr("class", "states");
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
    return this.fitTo(box, duration, this.openPad());
  }

  /** Contiguous US with Alaska's and Hawaii's main gateways in reach, kept clear of the side panel. */
  fitUS(duration = 0) {
    return this.fitTo({ type: "MultiPoint", coordinates: [[-124.5, 48.5], [-67, 45], [-80, 25], [-117, 32.5]] },
      duration, this.openPad());
  }

  /** Before any result: keep the map clear of the search panel, beside it or below it,
   * whichever leaves the bigger world (it is about twice as wide as it is tall). */
  openPad() {
    const [w, h] = this.size();
    if (w < 900) return { l: 20, r: 20, t: 30, b: 30 };
    const svg = this.svg.node().getBoundingClientRect();
    const panel = document.querySelector(".plotter")?.getBoundingClientRect();
    if (!panel) return { l: 500, r: 40, t: 50, b: 60 };
    const right = panel.right - svg.left + 24, below = panel.bottom - svg.top + 16;
    const side = Math.min((w - right - 24) / 2, h - 60), under = Math.min((w - 48) / 2, h - below - 24);
    return under >= side ? { l: 24, r: 24, t: below, b: 24 } : { l: right, r: 24, t: 30, b: 30 };
  }

  /**
   * Today's network as faint great circles (thicker = more passengers) and airports sized by
   * traffic. Drawn under everything else; it stays, dimmed, while a route is checked.
   * rows: [[a, b, pax, kind], ...] (kind "est" = estimated, drawn dashed); apt: Map code -> {lon, lat}.
   */
  network(rows, apt) {
    const links = rows.map(([a, b, pax, kind]) => ({ A: apt.get(a), B: apt.get(b), pax, est: kind === "est" }))
      .filter((l) => l.A && l.B);
    const w = d3.scaleSqrt().domain([0, d3.max(links, (l) => l.pax)]).range([0.25, 2.4]);
    const tot = d3.rollup(links.flatMap((l) => [[l.A, l.pax], [l.B, l.pax]]), (v) => d3.sum(v, (x) => x[1]), (x) => x[0]);
    const hubs = [...tot].map(([a, pax]) => ({ a, pax })).sort((x, y) => y.pax - x.pax).slice(0, 60);
    const r = d3.scaleSqrt().domain([0, hubs[0]?.pax || 1]).range([0, 7]);
    this.gNet.selectAll("*").remove();
    const paths = this.gNet.selectAll("path").data(links).join("path").attr("class", (l) => (l.est ? "netarc est" : "netarc"))
      .attr("stroke-width", (l) => w(l.pax));
    const dots = this.gNet.selectAll("circle").data(hubs).join("circle").attr("class", "nethub").attr("r", (h) => r(h.pax));
    // label the busiest hubs, skipping any within 9 degrees of one already labelled, so every
    // region gets names instead of a pile-up over Europe
    const small = this.size()[0] < 700;
    const named = [];
    for (const h of hubs) {
      if (named.length >= (small ? 7 : 16)) break;
      if (named.every((n) => Math.hypot(n.a.lon - h.a.lon, n.a.lat - h.a.lat) > (small ? 22 : 9))) named.push(h);
    }
    const labs = this.gNet.selectAll("text").data(named).join("text").attr("class", "nethub-label").text((h) => h.a.i);
    let t = reducedMotion() ? 1 : 0;
    this.drawNet = () => {
      paths.attr("d", (l) => this.path(this.line(l.A, l.B)));
      if (t < 1) paths.attr("stroke-dasharray", function () { const n = this.getTotalLength(); return `${n} ${n}`; })
        .attr("stroke-dashoffset", function (l, i) { const n = this.getTotalLength(); return n * (1 - Math.min(1, Math.max(0, t * 1.6 - (i / links.length) * 0.6))); });
      else paths.attr("stroke-dasharray", (l) => (l.est ? "3 3" : null)).attr("stroke-dashoffset", null);
      dots.attr("transform", (h) => `translate(${this.projection([h.a.lon, h.a.lat])})`).attr("opacity", Math.min(1, t * 2));
      labs.attr("transform", (h) => { const [x, y] = this.projection([h.a.lon, h.a.lat]); return `translate(${x + 6},${y - 5})`; })
        .attr("opacity", Math.max(0, t * 2 - 1));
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
    const p = pad || { l: 24, r: 24, t: 24, b: 24 };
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
  async course(a, b, { duration = 1600 } = {}) {
    this.gTop.selectAll("*").remove();
    this.gLabels.selectAll("*").remove();
    const ls = this.line(a, b);
    const halo = this.gTop.append("path").datum(ls).attr("class", "course-halo");
    const path = this.gTop.append("path").datum(ls).attr("class", "course");
    const dots = this.gTop.selectAll("circle").data([a, b]).join("circle").attr("class", "apt").attr("r", 5);
    const labels = this.gLabels.selectAll("text").data([a, b]).join("text").attr("class", "apt-label")
      .text((d) => d.i);
    const plane = this.gTop.append("path").attr("class", "plane")
      .attr("d", "M0,-7 L2,-2 L9,1 L9,3 L2,1.5 L1.5,6 L4,8 L4,9 L0,8 L-4,9 L-4,8 L-1.5,6 L-2,1.5 L-9,3 L-9,1 L-2,-2 Z")
      .attr("opacity", 0);
    const interp = d3.geoInterpolate([a.lon, a.lat], [b.lon, b.lat]);
    let progress = reducedMotion() ? 1 : 0;
    const draw = () => {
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
    await this.fitTo({ type: "MultiPoint", coordinates: [[a.lon, a.lat], [b.lon, b.lat]] },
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
    this.fitTo({ type: "MultiPoint", coordinates: pts }, 900, this.coursePad()).then(() => {
      if (reducedMotion()) { draw(); return; }
      this.svg.transition("fan").duration(1800).ease(d3.easeLinear).tween("fan", () => (k) => { t = k; draw(); });
    });
  }
}
