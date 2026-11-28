// Site Analysis Tool: browser interface. All work happens in the local Python engine.
const $ = (id) => document.getElementById(id);
const SITE_RED = "#E3241B";
const EMPTY = { type: "FeatureCollection", features: [] };
let state = null;
let map = null;
let drawing = null;   // array of [lon, lat] while drawing
let fittedFor = null; // site we last zoomed to
let poller = null;
let heightsShown = false;
let animPoller = null;
let annTool = null;   // the Annotation tool being drawn with, or null
let align = null;     // { pending, local: [], world: [] } during two-point alignment
let me = null;        // the signed-in account, when sign-in is on
let filesShown = false;
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const download = (name) => `<a href="/api/download?name=${encodeURIComponent(name)}" download>${esc(name)}</a>`;

// ------------------------------------------------------------------ server calls
async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { "X-Site-Analysis": "1", ...(opts.headers || {}) } });
  const type = res.headers.get("Content-Type") || "";
  const body = type.includes("json") ? await res.json() : await res.text();
  if (res.status === 401 && body.signin) location.reload();  // signed out: show the sign-in page
  if (!res.ok) throw new Error(body.error || body);
  return body;
}
const post = (path, data) =>
  api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });

function toast(msg, error = false, ms = 4500) {
  const t = $("toast");
  t.innerHTML = msg;
  t.className = "show" + (error ? " error" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.className = ""), ms);
}
async function run(fn) {
  try { return await fn(); } catch (e) { toast(e.message, true, 8000); }
}

// ------------------------------------------------------------------ map
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// The dark interface turns the greyscale base map round, so streets read light on dark; the red line stays red
function themeMap() {
  if (!map || !map.getLayer("buildings-fill")) return;
  const dark = window.siteTheme.dark();
  map.setPaintProperty("osm", "raster-brightness-min", dark ? 0.88 : 0);
  map.setPaintProperty("osm", "raster-brightness-max", dark ? 0.08 : 0.97);
  map.setPaintProperty("osm", "raster-contrast", dark ? 0.1 : 0.2);
  map.setPaintProperty("buildings-fill", "fill-color",
    ["match", ["get", "source"], "estimated", "#F2B01E", "set", css("--ink"), css("--ink-2")]);
  map.setPaintProperty("buildings-line", "line-color", css("--ink"));
  map.setPaintProperty("study-line", "line-color", css("--ink-2"));
}

function markTheme() {
  for (const b of document.querySelectorAll("[data-theme-choice]"))
    b.setAttribute("aria-pressed", String(b.dataset.themeChoice === window.siteTheme.choice()));
}

function feature(geom) { return geom ? { type: "Feature", properties: {}, geometry: geom } : EMPTY; }

function initMap() {
  map = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: { osm: { type: "raster", tileSize: 256, maxzoom: 19,
        tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
        attribution: "© OpenStreetMap contributors" } },
      // Neutral base, as in the House Style: colour is kept for the Site
      // Greyscale but at full strength, so street names stay readable while drawing the red line
      layers: [{ id: "osm", type: "raster", source: "osm",
        paint: { "raster-saturation": -1, "raster-contrast": 0.2, "raster-brightness-max": 0.97 } }],
    },
    center: [-3.6, 55.6], zoom: 5.2,
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
  map.on("load", () => {
    for (const id of ["study", "site", "draft"]) map.addSource(id, { type: "geojson", data: EMPTY });
    map.addSource("buildings", { type: "geojson", data: EMPTY });
    map.addLayer({ id: "buildings-fill", type: "fill", source: "buildings", layout: { visibility: "none" },
      paint: { "fill-color": ["match", ["get", "source"], "estimated", "#F2B01E", "set", css("--ink"), css("--ink-2")],
               "fill-opacity": 0.45 } });
    map.addLayer({ id: "buildings-line", type: "line", source: "buildings", layout: { visibility: "none" },
      paint: { "line-color": css("--ink"), "line-width": 0.6 } });
    map.on("click", "buildings-fill", (e) => { if (!drawing) editHeight(e); });
    map.on("mouseenter", "buildings-fill", () => { if (!drawing) map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "buildings-fill", () => { if (!drawing) map.getCanvas().style.cursor = ""; });
    map.addSource("models", { type: "geojson", data: EMPTY });
    map.addLayer({ id: "models-fill", type: "fill", source: "models",
      paint: { "fill-color": ["case", ["==", ["get", "role"], "proposal"], "#FFFFFF", "#DEDED9"], "fill-opacity": 0.9 } });
    map.addLayer({ id: "models-line", type: "line", source: "models", paint: { "line-color": "#1A1A1A", "line-width": 1.6 } });
    map.addSource("annotations", { type: "geojson", data: EMPTY });
    map.addLayer({ id: "ann-fill", type: "fill", source: "annotations", filter: ["==", "$type", "Polygon"],
      paint: { "fill-color": ["get", "hue"], "fill-opacity": ["case", ["==", ["get", "meaning"], "constraint"], 0.28, 0.16] } });
    // MapLibre can't vary a dash pattern by feature, so Desire Lines (dashed) get their own layer
    map.addLayer({ id: "ann-line", type: "line", source: "annotations", filter: ["!=", ["get", "tool"], "desire"],
      paint: { "line-color": ["get", "hue"], "line-width": 2.2 } });
    map.addLayer({ id: "ann-desire", type: "line", source: "annotations", filter: ["==", ["get", "tool"], "desire"],
      paint: { "line-color": ["get", "hue"], "line-width": 2.2, "line-dasharray": [2, 1] } });
    map.addLayer({ id: "ann-pt", type: "circle", source: "annotations", filter: ["==", "$type", "Point"],
      paint: { "circle-radius": 5, "circle-color": ["get", "hue"], "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 } });
    map.addLayer({ id: "study-line", type: "line", source: "study",
      paint: { "line-color": css("--ink-2"), "line-width": 1.2, "line-dasharray": [3, 2] } });
    map.addLayer({ id: "site-fill", type: "fill", source: "site", paint: { "fill-color": SITE_RED, "fill-opacity": 0.12 } });
    map.addLayer({ id: "site-line", type: "line", source: "site", paint: { "line-color": SITE_RED, "line-width": 2.5 } });
    map.addLayer({ id: "draft-line", type: "line", source: "draft",
      paint: { "line-color": SITE_RED, "line-width": 2, "line-dasharray": [2, 1] } });
    map.addLayer({ id: "draft-pts", type: "circle", source: "draft", filter: ["==", "$type", "Point"],
      paint: { "circle-radius": 4, "circle-color": "#fff", "circle-stroke-color": SITE_RED, "circle-stroke-width": 2 } });
    themeMap();
    render();
  });
  map.on("click", (e) => {
    if (align && align.local.length === 2) return alignMapClick(e);
    if (!drawing) return;
    drawing.push([e.lngLat.lng, e.lngLat.lat]);
    showDraft();
    // Tools that finish on their own: one point (Label, Marker) or two (Key View)
    if (annTool && (["label", "marker"].includes(annTool) || (annTool === "keyview" && drawing.length === 2))) finishDrawing();
  });
  map.on("dblclick", (e) => {
    if (!drawing) return;
    e.preventDefault();
    finishDrawing();
  });
}

// ------------------------------------------------------------------ building heights
async function loadBuildings() {
  const fc = await api("/api/buildings");
  map.getSource("buildings").setData(fc);
  $("heights-info").textContent = `${fc.features.length} buildings in the Study Area, ${fc.estimated} Estimated ` +
    `(yellow). Click one to set its height.`;
}
function showHeights(on) {
  if (!map.getLayer("buildings-fill")) return toast("The map is still loading. Try again in a moment.");
  heightsShown = on;
  for (const id of ["buildings-fill", "buildings-line"]) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  $("heights-toggle").textContent = on ? "Hide" : "Show";
  if (on) run(loadBuildings);
}
function editHeight(e) {
  const p = e.features[0].properties;
  const html = `<div class="popup-h"><b>${p.kind === "yes" ? "Building" : p.kind}</b>
    <div class="muted">${p.height} m · ${p.source_label}</div>
    <label>Height <input id="h-value" type="number" min="0.5" max="400" step="0.5" value="${p.height}"> m</label>
    <div class="row"><button id="h-save" class="primary">Save</button>
    ${p.source === "set" ? '<button id="h-reset">Use data</button>' : ""}</div></div>`;
  const pop = new maplibregl.Popup({ closeButton: true }).setLngLat(e.lngLat).setHTML(html).addTo(map);
  const save = (height) => run(async () => {
    await post("/api/buildings/height", { id: p.id, height });
    pop.remove(); await loadBuildings(); toast(height === null ? "Height back to the data." : `Height set to ${height} m.`);
  });
  $("h-save").onclick = () => save(Number($("h-value").value));
  if ($("h-reset")) $("h-reset").onclick = () => save(null);
}

function showDraft() {
  const pts = drawing.map((c) => ({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: c } }));
  const line = drawing.length > 1
    ? [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [...drawing, drawing[0]] } }]
    : [];
  map.getSource("draft").setData({ type: "FeatureCollection", features: [...line, ...pts] });
}

function startDrawing(tool = null) {
  annTool = tool;
  drawing = [];
  map.doubleClickZoom.disable();
  map.getCanvas().style.cursor = "crosshair";
  $("draw-hint").hidden = false;
  $("draw-hint").textContent = !tool ? "Click to add corners · Double-click to finish · Esc to cancel"
    : tool === "zone" ? "Click round the Zone · Double-click to finish · Esc to cancel"
    : ["arrow", "desire"].includes(tool) ? "Click along the line, ending at the arrowhead · Double-click to finish"
    : tool === "keyview" ? "Click where you stand, then the direction you look"
    : "Click where it goes";
  (tool ? document.querySelector(`#ann-tools [data-tool="${tool}"]`) : $("site-draw")).classList.add("active");
}
function stopDrawing() {
  drawing = null;
  map.doubleClickZoom.enable();
  map.getCanvas().style.cursor = "";
  $("draw-hint").hidden = true;
  for (const b of document.querySelectorAll("#site-draw, #ann-tools button")) b.classList.remove("active");
  annTool = null;
  map.getSource("draft").setData(EMPTY);
}
async function finishDrawing() {
  // a double-click also fires two clicks: drop the duplicate last vertex
  const pts = drawing.filter((c, i) => i === 0 || c[0] !== drawing[i - 1][0] || c[1] !== drawing[i - 1][1]);
  if (annTool) {
    const tool = annTool;
    const need = { zone: 3, arrow: 2, desire: 2, keyview: 2, label: 1, marker: 1 }[tool];
    if (pts.length < need) return toast(`Needs at least ${need} points.`, true);
    stopDrawing();
    return run(async () => {
      state = await post("/api/annotation/add", { tool, coordinates: tool === "zone" ? [...pts, pts[0]] : pts,
        theme: $("ann-theme").value, meaning: $("ann-meaning").value, text: $("ann-text").value });
      $("ann-text").value = ""; render(); toast(`${state.annotation_tools[tool]} added.`);
    });
  }
  if (pts.length < 3) return toast("A Site needs at least three corners.", true);
  stopDrawing();
  await run(async () => { state = await post("/api/site/draw", { coordinates: [...pts, pts[0]] }); render(); toast("Site saved."); });
}

// ------------------------------------------------------------------ panel
const fmtDate = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

function setOptions(sel, values, labels = (v) => v) {
  const current = sel.value;
  sel.innerHTML = values.map((v) => `<option value="${v}">${labels(v)}</option>`).join("");
  if (values.map(String).includes(current)) sel.value = current;
}

function render() {
  if (!state) return;
  const a = state.appraisal;
  $("version").textContent = `Version ${state.version}`;
  if ("user" in state) me = state.user;
  $("account").hidden = !me;
  $("account-name").textContent = me ? `Signed in as ${me}` : "";
  if (!$("appr-folder").value) $("appr-folder").value = state.default_folder;
  $("appr-current").innerHTML = a ? `${a.name}<small>${a.folder}${a.jurisdiction ? " · " + a.jurisdiction : ""}</small>` : "";

  const hasSite = !!(a && a.site);
  const snaps = a ? a.snapshots : {};
  const hasContext = !!(snaps.study && snaps.location);
  $("s-site").classList.toggle("disabled", !a);
  $("s-study").classList.toggle("disabled", !hasSite);
  $("s-context").classList.toggle("disabled", !hasSite);
  $("s-diagrams").classList.toggle("disabled", !hasContext);
  $("s-data").classList.toggle("disabled", !hasContext);
  $("s-anim").classList.toggle("disabled", !hasContext);
  const ds = (a && a.datasets) || {};
  $("s-notes").classList.toggle("disabled", !hasSite);
  setOptions($("sv-kind"), Object.keys(state.survey_kinds), (k) => state.survey_kinds[k]);
  const hm = ds["historic"];
  $("hist-info").textContent = hm ? `${hm.title}${hm.source === "nls" ? " (NLS)" : ""}` : "None yet. A map image with its world file (.jgw, .pgw, .tfw), in British National Grid.";
  $("nls-licence").checked = !!state.nls_licence;
  setOptions($("nls-series"), Object.keys(state.nls_series), (k) => state.nls_series[k]);
  $("nls-series").disabled = $("nls-fetch").disabled = !state.nls_licence;
  setOptions($("model-role"), Object.keys(state.model_roles), (k) => `Import as ${state.model_roles[k]}`);
  $("model-list").innerHTML = (a && a.models || []).map((m) => `<li><span class="grow">${m.name}<br><span class="muted">${m.triangles.toLocaleString("en-GB")} triangles${m.aligned ? " · aligned" : ""}</span></span>
    <select data-model-role="${m.id}">${Object.entries(state.model_roles).map(([k, v]) => `<option value="${k}"${k === m.role ? " selected" : ""}>${v}</option>`).join("")}</select>
    <button data-remove-model="${m.id}" title="Remove">×</button></li>`).join("");
  setOptions($("d-outlines"), Object.keys(state.outline_styles), (k) => state.outline_styles[k]);
  if (a) $("d-outlines").value = a.outlines;
  $("sv-list").innerHTML = (a && a.surveys || []).map((s) => `<li><span class="grow">${s.name}<br><span class="muted">${state.survey_kinds[s.kind]}${s.consultant ? " · " + s.consultant : ""}${s.aligned ? " · aligned" : ""}</span></span>
    <button data-layers="${s.id}">Layers</button><button data-remove-survey="${s.id}" title="Remove">×</button></li>`).join("");
  if (!$("ann-tools").children.length) {
    $("ann-tools").innerHTML = Object.entries(state.annotation_tools).map(([k, v]) => `<button data-tool="${k}">${v}</button>`).join("");
    setOptions($("ann-theme"), state.themes.map((t) => t.key), (k) => state.themes.find((t) => t.key === k).name);
    $("ann-theme").value = "ped";
  }
  const anns = a ? a.annotations.features : [];
  $("ann-list").innerHTML = anns.map((f) => `<li><span class="sw" style="background:${f.properties.hue}"></span>
    <span class="grow">${f.properties.label}${f.properties.meaning ? " · " + f.properties.meaning : ""}${f.properties.text ? " · " + f.properties.text : ""}</span>
    <button data-remove-ann="${f.properties.id}" title="Remove">×</button></li>`).join("");
  if (map && map.getSource("annotations")) map.getSource("annotations").setData(a ? a.annotations : EMPTY);
  if (map && map.getSource("models")) map.getSource("models").setData(a && a.model_footprints ? a.model_footprints : EMPTY);
  const t = ds["terrain-import"] || ds["terrain"];
  $("terrain-info").textContent = ds["terrain-import"] ? `Imported from ${ds["terrain-import"].original}, ${ds["terrain-import"].cell} m grid`
    : ds["terrain"] ? `Terrain Tiles, ${ds["terrain"].cell} m grid, approximate (±5 m). Import LiDAR or OS Terrain 50 (.asc) for better.`
    : "None yet. Fetched with the context, or import a .asc grid.";
  const aspecs = Object.fromEntries(state.animations.map((s) => [s.kind, s]));
  setOptions($("a-kind"), state.animations.map((s) => s.kind), (v) => aspecs[v].label);
  renderOptionsInto($("a-options"), aspecs[$("a-kind").value]);
  const an = state.anim;
  $("a-make").disabled = an.running;
  $("a-info").textContent = an.running ? `${an.message}…` : an.error ? an.error : an.message;
  $("a-info").style.color = an.error && !an.running ? SITE_RED : "";
  const w = a && a.datasets && a.datasets.wind;
  $("wind-info").textContent = w ? `${w.station || w.original}${w.period ? ", " + w.period : ""} · ${w.readings.toLocaleString("en-GB")} readings`
    : "None yet. A Met Office MIDAS Open hourly file, or a CSV with direction and speed columns.";

  $("site-info").textContent = hasSite
    ? `${a.site_source === "drawn" ? "Drawn" : "Imported from " + a.site_source} · ${a.site_area_m2.toLocaleString("en-GB")} m²` : "";
  if (a) { $("study").value = a.study_distance; $("study-out").textContent = `${a.study_distance} m`; }

  const job = state.job;
  $("ctx-refresh").disabled = job.running;
  $("ctx-refresh").textContent = hasContext ? "Refresh context" : "Fetch context";
  $("ctx-info").textContent = job.running ? `${job.message}… this can take a minute or two.`
    : job.error ? job.error
    : hasContext ? `OpenStreetMap snapshot from ${fmtDate(snaps.study.retrieved)}.` : "";
  $("ctx-info").style.color = job.error && !job.running ? SITE_RED : "";

  const specs = Object.fromEntries(state.diagram_specs.map((s) => [s.kind, s]));
  setOptions($("d-kind"), state.diagram_specs.map((s) => s.kind), (v) => specs[v].label);
  const dspec = specs[$("d-kind").value];
  setOptions($("d-frame"), (dspec && dspec.frames) || state.frames, (v) => v === "four-up" ? "4-up strip" : v[0].toUpperCase() + v.slice(1));
  renderOptions(specs[$("d-kind").value]);
  const ex = a ? a.exports : [];
  $("d-info").innerHTML = ex.length ? `${ex.length} files in exports · <a href="#" id="open-exports">Open folder</a> · ` +
    `<a href="#" id="show-files">${filesShown ? "Hide files" : "Download"}</a>` +
    (filesShown ? `<ul id="d-files">${ex.map((n) => `<li>${download(n)}</li>`).join("")}</ul>` : "") : "";
  if ($("show-files")) $("show-files").onclick = (e) => { e.preventDefault(); filesShown = !filesShown; render(); };
  if ($("open-exports")) $("open-exports").onclick = (e) => { e.preventDefault(); run(() => post("/api/open-exports")); };

  if (map && map.getSource("site")) {
    map.getSource("site").setData(feature(hasSite ? a.site : null));
    map.getSource("study").setData(feature(hasSite ? a.study_area : null));
    if (hasSite && fittedFor !== JSON.stringify(a.site)) {
      fittedFor = JSON.stringify(a.site);
      const ring = a.study_area.coordinates[0];
      const lons = ring.map((c) => c[0]), lats = ring.map((c) => c[1]);
      map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 60, duration: 600 });
    }
  }
}

async function refresh() { state = await api("/api/state"); render(); return state; }

function pollJob() {
  clearInterval(poller);
  poller = setInterval(async () => {
    await refresh();
    if (!state.job.running) {
      clearInterval(poller);
      if (state.job.error) toast(state.job.error, true, 9000); else toast("Context fetched.");
    }
  }, 1500);
}

// Each Diagram declares its own options (scale, date, time...): draw a select for each, keeping choices
function renderOptions(spec) { renderOptionsInto($("d-options"), spec); }
function renderOptionsInto(box, spec) {
  if (!spec) { box.innerHTML = ""; return; }
  if (box.dataset.kind !== spec.kind) {
    box.dataset.kind = spec.kind;
    box.innerHTML = spec.options.map((o) =>
      `<label>${o.label}<select data-opt="${o.name}">` +
      o.choices.map((c) => `<option value="${c.value}"${c.value === o.default ? " selected" : ""}>${c.label}</option>`).join("") +
      `</select></label>`).join("");
  }
}

function pollAnim() {
  clearInterval(animPoller);
  animPoller = setInterval(async () => {
    await refresh();
    if (!state.anim.running) {
      clearInterval(animPoller);
      const made = state.anim.file && state.anim.file.split(/[\/]/).pop();
      if (state.anim.error) toast(state.anim.error, true, 9000);
      else toast(made ? `Saved ${download(made)}` : esc(state.anim.message), false, 7000);
    }
  }, 2000);
}

// ------------------------------------------------------------------ two-point alignment
function startAlign(res) {
  align = { pending: res.pending, local: [], world: [], name: res.name };
  $("preview-title").textContent = `Align ${res.name}`;
  $("preview-notes").textContent = "Click point A on the drawing (it snaps to the nearest corner).";
  $("preview-body").className = "align";
  $("preview-body").innerHTML = res.svg;
  $("preview").hidden = false;
  const svg = $("preview-body").querySelector("svg");
  svg.addEventListener("click", (e) => {
    if (!align || align.local.length >= 2) return;
    const pt = svg.createSVGPoint();
    pt.x = e.clientX; pt.y = e.clientY;
    const p = pt.matrixTransform(svg.getScreenCTM().inverse());
    align.local.push([p.x, -p.y]);
    const vb = svg.viewBox.baseVal;
    const r = Math.max(vb.width, vb.height) / 120;
    svg.insertAdjacentHTML("beforeend", `<circle cx="${p.x}" cy="${p.y}" r="${r}" fill="#E3241B"/>` +
      `<text x="${p.x + r * 1.5}" y="${p.y - r}" font-size="${r * 3}" fill="#E3241B">${align.local.length === 1 ? "A" : "B"}</text>`);
    if (align.local.length === 1) $("preview-notes").textContent = "Now click point B, far from A.";
    else {
      $("preview").hidden = true;
      $("draw-hint").hidden = false;
      $("draw-hint").textContent = "Click point A on the map";
    }
  });
}
function alignMapClick(e) {
  align.world.push([e.lngLat.lng, e.lngLat.lat]);
  if (align.world.length === 1) { $("draw-hint").textContent = "Now click point B on the map"; return; }
  $("draw-hint").hidden = true;
  const a = align;
  align = null;
  $("preview-body").className = "";
  run(async () => {
    const res = await post("/api/align", { pending: a.pending, local: a.local, world: a.world });
    state = res; fittedFor = null; render();
    toast(`${a.name} placed: scale ${res.aligned.scale}, turned ${res.aligned.turn}°.`, false, 8000);
  });
}

// ------------------------------------------------------------------ survey layers
async function editLayers(id) {
  const s = await api("/api/survey?id=" + encodeURIComponent(id));
  const opts = (sel) => s.targets.map(([v, l]) => `<option value="${v}"${v === sel ? " selected" : ""}>${l}</option>`).join("");
  $("preview-title").textContent = `Layers in ${s.name}`;
  $("preview-notes").textContent = s.consultant ? `Remembered for ${s.consultant}.` : "Add the surveyor's name on import to remember these.";
  $("preview-body").className = "";
  $("preview-body").innerHTML = `<div><table class="layers"><tr><th>CAD layer</th><th>Items</th><th>Shown as</th></tr>` +
    Object.entries(s.layers).map(([l, n]) => `<tr><td>${l}</td><td>${n}</td><td><select data-layer="${l.replace(/"/g, "&quot;")}">${opts(s.mapping[l])}</select></td></tr>`).join("") +
    `</table><p><button id="layers-save" class="primary">Save</button></p></div>`;
  $("preview").hidden = false;
  $("layers-save").onclick = () => run(async () => {
    const mapping = {};
    for (const sel of document.querySelectorAll("#preview-body select[data-layer]")) mapping[sel.dataset.layer] = sel.value;
    state = await post("/api/survey/mapping", { id, mapping });
    $("preview").hidden = true; render(); toast("Layers saved.");
  });
}

function diagramQuery() {
  const q = { kind: $("d-kind").value, frame: $("d-frame").value };
  for (const sel of document.querySelectorAll("#d-options select")) q[sel.dataset.opt] = sel.value;
  return q;
}

// ------------------------------------------------------------------ wiring
function wire() {
  for (const b of document.querySelectorAll("[data-theme-choice]")) b.onclick = () => window.siteTheme.set(b.dataset.themeChoice);
  document.addEventListener("themechange", () => { markTheme(); themeMap(); });
  markTheme();
  $("signout").onclick = (e) => { e.preventDefault(); run(async () => { await post("/api/logout"); location.reload(); }); };
  $("appr-new").onclick = () => run(async () => {
    const name = $("appr-name").value.trim();
    let folder = $("appr-folder").value.trim();
    if (name && folder === state.default_folder) folder = `${folder}\\${name}`;
    state = await post("/api/appraisal", { action: "new", name, folder }); render(); toast("Appraisal created.");
  });
  $("appr-open").onclick = () => run(async () => {
    state = await post("/api/appraisal", { action: "open", folder: $("appr-folder").value.trim() }); render(); toast("Appraisal opened.");
  });
  $("site-draw").onclick = () => (drawing ? stopDrawing() : startDrawing());
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (drawing) stopDrawing();
    if (align) { align = null; $("draw-hint").hidden = true; $("preview").hidden = true; toast("Alignment cancelled."); }
  });
  $("site-file").onchange = (e) => run(async () => {
    const file = e.target.files[0];
    if (!file) return;
    const res = await api("/api/site/import", { method: "POST", headers: { "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" }, body: await file.arrayBuffer() });
    e.target.value = "";
    if (res.needs_alignment) return startAlign(res);
    state = res; render(); toast(`Site imported from ${file.name}.`);
  });
  $("wind-file").onchange = (e) => run(async () => {
    const file = e.target.files[0];
    if (!file) return;
    state = await api("/api/wind/import", { method: "POST", headers: { "X-Filename": file.name, "Content-Type": "text/csv" }, body: await file.arrayBuffer() });
    e.target.value = "";
    render(); toast(`Wind data imported from ${file.name}.`);
  });
  $("heights-toggle").onclick = () => showHeights(!heightsShown);
  $("terrain-file").onchange = (e) => run(async () => {
    const file = e.target.files[0];
    if (!file) return;
    toast("Reading the grid…");
    state = await api("/api/terrain/import", { method: "POST", headers: { "X-Filename": file.name, "Content-Type": "text/plain" }, body: await file.arrayBuffer() });
    e.target.value = "";
    render(); toast(`Ground levels imported from ${file.name}.`);
  });
  $("a-kind").onchange = render;
  $("hist-file").onchange = (e) => run(async () => {
    const files = [...e.target.files];
    e.target.value = "";
    const img = files.find((f) => /\.(jpe?g|png|tiff?)$/i.test(f.name));
    const wld = files.find((f) => /\.(jgw|pgw|tfw|wld)$/i.test(f.name));
    if (!img || !wld) return toast("Choose the map image and its world file together (hold Ctrl to pick both).", true);
    state = await api("/api/historic/import", { method: "POST", body: await img.arrayBuffer(),
      headers: { "X-Filename": encodeURIComponent(img.name), "X-World": encodeURIComponent(await wld.text()),
                 "X-Title": encodeURIComponent($("hist-title").value), "Content-Type": "application/octet-stream" } });
    render(); toast(`Historic map imported from ${img.name}.`);
  });
  $("nls-licence").onchange = () => run(async () => {
    state = await post("/api/settings", { nls_licence: $("nls-licence").checked }); render();
  });
  $("nls-fetch").onclick = () => run(async () => {
    toast("Fetching NLS map tiles…");
    state = await post("/api/historic/fetch", { series: $("nls-series").value }); render(); toast("Historic map fetched.");
  });
  $("ann-tools").onclick = (e) => {
    const tool = e.target.dataset.tool;
    if (!tool) return;
    if (drawing) stopDrawing();
    const t = $("ann-theme").value;
    if (["zone", "arrow"].includes(tool) && !t) return toast("Choose a Theme first.", true);
    startDrawing(tool);
  };
  const toggleMeaning = () => ($("ann-meaning").style.visibility = "visible");
  toggleMeaning();
  $("ann-list").onclick = (e) => {
    const id = e.target.dataset.removeAnn;
    if (id) run(async () => { state = await post("/api/annotation/remove", { id }); render(); });
  };
  $("sv-list").onclick = (e) => {
    if (e.target.dataset.removeSurvey) {
      const id = e.target.dataset.removeSurvey;
      if (confirm("Remove this survey from the Appraisal?")) run(async () => { state = await post("/api/survey/remove", { id }); render(); });
    } else if (e.target.dataset.layers) run(() => editLayers(e.target.dataset.layers));
  };
  $("model-list").onclick = (e) => {
    const id = e.target.dataset.removeModel;
    if (id && confirm("Remove this model from the Appraisal?")) run(async () => { state = await post("/api/model/remove", { id }); render(); });
  };
  $("model-list").onchange = (e) => {
    const id = e.target.dataset.modelRole;
    if (id) run(async () => { state = await post("/api/model/role", { id, role: e.target.value }); render(); });
  };
  $("model-file").onchange = (e) => run(async () => {
    const file = e.target.files[0];
    if (!file) return;
    toast("Reading the model…");
    const res = await api("/api/model/import", { method: "POST", body: await file.arrayBuffer(),
      headers: { "X-Filename": encodeURIComponent(file.name), "X-Role": $("model-role").value,
                 "Content-Type": "application/octet-stream" } });
    e.target.value = "";
    if (res.needs_alignment) return startAlign(res);
    state = res; render(); toast(`${file.name} placed by its own coordinates.`);
  });
  $("d-outlines").onchange = () => run(async () => {
    state = await post("/api/style", { outlines: $("d-outlines").value }); render();
    toast("Building outlines changed for every Diagram in this Appraisal.");
  });
  $("sv-file").onchange = (e) => run(async () => {
    const file = e.target.files[0];
    if (!file) return;
    toast("Reading the drawing…");
    const res = await api("/api/survey/import", { method: "POST", body: await file.arrayBuffer(),
      headers: { "X-Filename": encodeURIComponent(file.name), "X-Kind": $("sv-kind").value,
                 "X-Consultant": encodeURIComponent($("sv-consultant").value), "Content-Type": "application/octet-stream" } });
    e.target.value = "";
    if (res.needs_alignment) return startAlign(res);
    state = res; render(); toast(`${file.name} placed in British National Grid. Check its layers.`);
  });
  $("a-make").onclick = () => run(async () => {
    const q = { kind: $("a-kind").value };
    for (const sel of document.querySelectorAll("#a-options select")) q[sel.dataset.opt] = sel.value;
    state = await post("/api/animate", q); render(); pollAnim();
  });
  $("study").oninput = () => ($("study-out").textContent = `${$("study").value} m`);
  $("study").onchange = () => run(async () => { state = await post("/api/study", { distance: Number($("study").value) }); render(); });
  $("ctx-refresh").onclick = () => run(async () => {
    state = await post("/api/context/refresh", {}); render(); pollJob();
  });
  $("d-kind").onchange = render;
  $("d-preview").onclick = () => run(async () => {
    const q = diagramQuery();
    $("d-preview").disabled = true;
    let res;
    try { res = await api("/api/diagram?" + new URLSearchParams(q)); } finally { $("d-preview").disabled = false; }
    $("preview-body").innerHTML = res.svg;
    $("preview-title").textContent = `${$("d-kind").selectedOptions[0].text} · ${$("d-frame").selectedOptions[0].text} Frame · 1:${Number(res.scale).toLocaleString("en-GB").replace(",", " ")}`;
    $("preview-notes").textContent = (res.notes || []).join(" ");
    $("preview").hidden = false;
  });
  $("preview-close").onclick = () => { $("preview").hidden = true; if (align && align.local.length < 2) align = null; };
  $("d-export").onclick = () => run(async () => {
    $("d-export").disabled = true;
    try {
      const res = await post("/api/export", diagramQuery());
      state = res.state; render();
      const names = Object.values(res.files).map((p) => p.split(/[\\/]/).pop());
      toast(`Exported ${names.map(download).join(", ")}`, false, 7000);
    } finally { $("d-export").disabled = false; }
  });
}

wire();
initMap();
run(async () => { await refresh(); if (state.job.running) pollJob(); if (state.anim.running) pollAnim(); });
