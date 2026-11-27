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

// ------------------------------------------------------------------ server calls
async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { "X-Site-Analysis": "1", ...(opts.headers || {}) } });
  const type = res.headers.get("Content-Type") || "";
  const body = type.includes("json") ? await res.json() : await res.text();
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
      paint: { "fill-color": ["match", ["get", "source"], "estimated", "#F2B01E", "set", "#1A1A1A", "#6B6B66"],
               "fill-opacity": 0.45 } });
    map.addLayer({ id: "buildings-line", type: "line", source: "buildings", layout: { visibility: "none" },
      paint: { "line-color": "#1A1A1A", "line-width": 0.6 } });
    map.on("click", "buildings-fill", (e) => { if (!drawing) editHeight(e); });
    map.on("mouseenter", "buildings-fill", () => { if (!drawing) map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "buildings-fill", () => { if (!drawing) map.getCanvas().style.cursor = ""; });
    map.addLayer({ id: "study-line", type: "line", source: "study",
      paint: { "line-color": "#6B6B66", "line-width": 1.2, "line-dasharray": [3, 2] } });
    map.addLayer({ id: "site-fill", type: "fill", source: "site", paint: { "fill-color": SITE_RED, "fill-opacity": 0.12 } });
    map.addLayer({ id: "site-line", type: "line", source: "site", paint: { "line-color": SITE_RED, "line-width": 2.5 } });
    map.addLayer({ id: "draft-line", type: "line", source: "draft",
      paint: { "line-color": SITE_RED, "line-width": 2, "line-dasharray": [2, 1] } });
    map.addLayer({ id: "draft-pts", type: "circle", source: "draft", filter: ["==", "$type", "Point"],
      paint: { "circle-radius": 4, "circle-color": "#fff", "circle-stroke-color": SITE_RED, "circle-stroke-width": 2 } });
    render();
  });
  map.on("click", (e) => {
    if (!drawing) return;
    drawing.push([e.lngLat.lng, e.lngLat.lat]);
    showDraft();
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

function startDrawing() {
  drawing = [];
  map.doubleClickZoom.disable();
  map.getCanvas().style.cursor = "crosshair";
  $("draw-hint").hidden = false;
  $("site-draw").classList.add("active");
}
function stopDrawing() {
  drawing = null;
  map.doubleClickZoom.enable();
  map.getCanvas().style.cursor = "";
  $("draw-hint").hidden = true;
  $("site-draw").classList.remove("active");
  map.getSource("draft").setData(EMPTY);
}
async function finishDrawing() {
  // a double-click also fires two clicks: drop the duplicate last vertex
  const pts = drawing.filter((c, i) => i === 0 || c[0] !== drawing[i - 1][0] || c[1] !== drawing[i - 1][1]);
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
  setOptions($("d-frame"), state.frames, (v) => v[0].toUpperCase() + v.slice(1));
  renderOptions(specs[$("d-kind").value]);
  $("d-info").innerHTML = a && a.exports.length ? `${a.exports.length} files in exports · <a href="#" id="open-exports">Open folder</a>` : "";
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
function renderOptions(spec) {
  const box = $("d-options");
  if (!spec) { box.innerHTML = ""; return; }
  if (box.dataset.kind !== spec.kind) {
    box.dataset.kind = spec.kind;
    box.innerHTML = spec.options.map((o) =>
      `<label>${o.label}<select data-opt="${o.name}">` +
      o.choices.map((c) => `<option value="${c.value}"${c.value === o.default ? " selected" : ""}>${c.label}</option>`).join("") +
      `</select></label>`).join("");
  }
}

function diagramQuery() {
  const q = { kind: $("d-kind").value, frame: $("d-frame").value };
  for (const sel of document.querySelectorAll("#d-options select")) q[sel.dataset.opt] = sel.value;
  return q;
}

// ------------------------------------------------------------------ wiring
function wire() {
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
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && drawing) stopDrawing(); });
  $("site-file").onchange = (e) => run(async () => {
    const file = e.target.files[0];
    if (!file) return;
    state = await api("/api/site/import", { method: "POST", headers: { "X-Filename": file.name, "Content-Type": "application/octet-stream" }, body: await file.arrayBuffer() });
    e.target.value = "";
    render(); toast(`Site imported from ${file.name}.`);
  });
  $("wind-file").onchange = (e) => run(async () => {
    const file = e.target.files[0];
    if (!file) return;
    state = await api("/api/wind/import", { method: "POST", headers: { "X-Filename": file.name, "Content-Type": "text/csv" }, body: await file.arrayBuffer() });
    e.target.value = "";
    render(); toast(`Wind data imported from ${file.name}.`);
  });
  $("heights-toggle").onclick = () => showHeights(!heightsShown);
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
  $("preview-close").onclick = () => ($("preview").hidden = true);
  $("d-export").onclick = () => run(async () => {
    $("d-export").disabled = true;
    try {
      const res = await post("/api/export", diagramQuery());
      state = res.state; render();
      const names = Object.values(res.files).map((p) => p.split(/[\\/]/).pop());
      toast(`Exported ${names.join(", ")}`, false, 7000);
    } finally { $("d-export").disabled = false; }
  });
}

wire();
initMap();
run(async () => { await refresh(); if (state.job.running) pollJob(); });
