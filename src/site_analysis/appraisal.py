"""The Appraisal: the saved, reopenable record for one Site, kept in the project's folder.

    <folder>/appraisal.json           Site, Study Area, Jurisdiction, snapshot index
    <folder>/snapshots/<profile>-<date>.json   raw OpenStreetMap data, exactly as fetched
    <folder>/exports/                 exported Diagrams

Context is a dated snapshot, so a Diagram exported at Stage 1 re-exports identically at Stage 2.
Refreshing it is a deliberate act (refresh_context).
"""
import json
import re
import uuid
from datetime import date
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import box, mapping, shape

from . import context, frames, geo, heights, historic, isochrones, models3d, style, surveys, terrain, transport, wind
from .site import Site

LOCATION_FETCH_FRAME = (320, 186)  # widest Frame, so any Location Frame is covered
MOVEMENT_REACH_M = max(isochrones.BANDS) * isochrones.WALK_M_PER_MIN + 200  # the longest walk, plus air


ANNOTATION_TOOLS = {"zone": "Zone", "arrow": "Arrow", "desire": "Desire Line", "keyview": "Key View",
                    "label": "Label", "marker": "Marker"}


def heights_targets():
    from .style import THEMES
    return [k for k in THEMES if k != "site"]


class NotReady(RuntimeError):
    """A step is missing (no Site yet, or no context fetched). The message says what to do."""


class AppraisalExists(FileExistsError):
    pass


class Appraisal:
    FILE = "appraisal.json"

    def __init__(self, folder, data):
        self.folder = Path(folder)
        self.data = data
        self._snapshots = {}
        self._layers = {}
        self._cache = {}  # derived results (Isochrones, parsed datasets), rebuilt on demand
        self.data.setdefault("datasets", {})
        self.data.setdefault("surveys", [])
        self.data.setdefault("annotations", [])
        self.data.setdefault("models", [])

    # ------------------------------------------------------------ lifecycle
    @classmethod
    def create(cls, folder, name):
        folder = Path(folder)
        if (folder / cls.FILE).exists():
            raise AppraisalExists(f"There is already an Appraisal in {folder}. Open it instead.")
        folder.mkdir(parents=True, exist_ok=True)
        a = cls(folder, {"name": name, "created": date.today().isoformat(), "site": None,
                         "study_distance": 500, "jurisdiction": None, "snapshots": {}})
        a.save()
        return a

    @classmethod
    def open(cls, folder):
        path = Path(folder) / cls.FILE
        if not path.exists():
            raise FileNotFoundError(f"No Appraisal in {folder}.")
        return cls(folder, json.loads(path.read_text(encoding="utf-8")))

    def save(self):
        (self.folder / self.FILE).write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    # ------------------------------------------------------------ properties
    @property
    def name(self):
        return self.data["name"]

    @property
    def site(self):
        s = self.data.get("site")
        if not s:
            return None
        return Site(boundary=shape(s["geometry"]), name=self.name, source=s["source"])

    @property
    def study_distance(self):
        return self.data["study_distance"]

    @property
    def jurisdiction(self):
        return self.data.get("jurisdiction")

    @jurisdiction.setter
    def jurisdiction(self, value):
        self.data["jurisdiction"] = value

    @property
    def study_area(self):
        return self.require_site().study_area(self.study_distance)

    @property
    def exports_dir(self):
        d = self.folder / "exports"
        d.mkdir(exist_ok=True)
        return d

    @property
    def outlines(self):
        """How buildings are outlined in every Diagram: Fine (the House Style) or Bold (as the Charleston report)."""
        return style.OUTLINES.get((self.data.get("style") or {}).get("outlines", "fine"), style.OUTLINES["fine"])

    def set_outlines(self, key):
        if key not in style.OUTLINES:
            raise ValueError(f"Unknown outline style: {key}")
        self.data.setdefault("style", {})["outlines"] = key
        self.save()

    def require_site(self):
        s = self.site
        if s is None:
            raise NotReady("Draw or import the Site first.")
        return s

    # ------------------------------------------------------------ edits
    def set_site(self, polygon, source):
        self.data["site"] = {"source": source, "crs": "EPSG:27700", "geometry": mapping(polygon)}
        self.data["snapshots"] = {}  # context belongs to the old Site
        self.data["datasets"] = {k: v for k, v in self.data.get("datasets", {}).items() if v.get("keep_on_new_site")}
        self._snapshots.clear()
        self._layers.clear()
        self._cache.clear()
        self.save()

    def set_study_distance(self, metres):
        self.data["study_distance"] = int(min(2000, max(100, metres)))
        self.save()

    def store_snapshot(self, profile, raw, endpoint, extent=None):
        """extent: the BNG box the data covers. Diagrams refuse to draw past it."""
        snap = context.Snapshot.from_overpass(raw, profile=profile, endpoint=endpoint)
        rel = f"snapshots/{profile}-{snap.retrieved}.json"
        path = self.folder / rel
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(raw, separators=(",", ":")), encoding="utf-8")
        self.data["snapshots"][profile] = {"file": rel, "retrieved": snap.retrieved, "endpoint": endpoint,
                                           "credit": snap.credit,
                                           "extent": list(extent.bounds) if extent is not None else None}
        self._snapshots[profile] = snap
        self._layers.pop(profile, None)
        self._cache.clear()
        self.save()
        return snap

    def store_dataset(self, name, filename, content, **meta):
        """A non-OpenStreetMap dataset (NaPTAN, terrain, wind...), saved in the Appraisal with its credit."""
        rel = f"snapshots/{filename}"
        path = self.folder / rel
        path.parent.mkdir(exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        self.data["datasets"][name] = {"file": rel, **meta}
        self._cache.clear()
        self.save()

    def dataset(self, name):
        return self.data["datasets"].get(name)

    def dataset_path(self, name):
        meta = self.dataset(name)
        return self.folder / meta["file"] if meta else None

    def cached(self, key, make):
        if key not in self._cache:
            self._cache[key] = make()
        return self._cache[key]

    # ------------------------------------------------------------ context
    def snapshot(self, profile):
        if profile not in self._snapshots:
            meta = self.data["snapshots"].get(profile)
            if not meta:
                raise NotReady("Fetch context for this Site first.")
            raw = json.loads((self.folder / meta["file"]).read_text(encoding="utf-8"))
            self._snapshots[profile] = context.Snapshot(profile, meta["retrieved"], meta["endpoint"], raw,
                                                        meta.get("credit", context.CREDIT))
        return self._snapshots[profile]

    def layers(self, profile):
        if profile not in self._layers:
            parse = context.parse_movement if profile == "movement" else context.parse
            L = parse(self.snapshot(profile).raw)
            if profile == "study":
                self._merge_mastermap(L)
                self._merge_models(L)
            self._layers[profile] = L
        return self._layers[profile]

    def _merge_mastermap(self, L):
        """Where OS MasterMap was imported, its buildings replace OpenStreetMap's (they're surveyed, OSM's are
        traced), keeping the OSM tags of the building each overlaps most, so known heights carry across."""
        for rec in self.surveys(kind="mastermap"):
            fc = self.survey_features(rec["id"])
            build_layers = {l for l, t in rec["mapping"].items() if t != "hide"
                            and re.search(r"build|glasshouse", l, re.I)}
            mm = [shape(f["geometry"]) for f in fc["features"]
                  if f["properties"]["layer"] in build_layers and f["geometry"]["type"] in ("Polygon", "MultiPolygon")]
            mm = [g if g.is_valid else g.buffer(0) for g in mm]
            mm = [g for g in mm if not g.is_empty and g.area > 1]
            if not mm:
                continue
            extent = box(*shapely.total_bounds(np.array(mm, dtype=object)))
            keep = [i for i, b in enumerate(L.buildings) if not extent.contains(b.representative_point())]
            tree = shapely.STRtree(np.array(L.buildings, dtype=object)) if L.buildings else None
            tags = []
            for k, g in enumerate(mm):
                best, best_a = None, 0.0
                if tree is not None:
                    for i in tree.query(g, predicate="intersects"):
                        a = g.intersection(L.buildings[i]).area
                        if a > best_a:
                            best, best_a = i, a
                t = dict(L.building_tags[best]) if best is not None and best_a > 0.3 * g.area else {"building": "yes"}
                t["_id"] = t.get("_id") or f"mm{k}"
                t["_source"] = "mastermap"
                tags.append(t)
            L.buildings = [L.buildings[i] for i in keep] + mm
            L.building_tags = [L.building_tags[i] for i in keep] + tags

    def _merge_models(self, L):
        """A Context model replaces the OpenStreetMap buildings standing where its own buildings stand."""
        cover = []
        for rec in self.models("context"):
            V, F = self._model_arrays(rec)
            if rec.get("z_mode") == "aod":
                V = V.copy()
                V[:, 2] -= V[:, 2].min()
            tall = models3d.footprint(V, F, models3d.TALL_M)
            if not tall.is_empty:
                cover.append(tall.buffer(1.0))
        if not cover or not L.buildings:
            return
        cover = shapely.union_all(cover)
        shapely.prepare(cover)
        keep = [i for i, b in enumerate(L.buildings) if not cover.contains(b.representative_point())]
        L.buildings = [L.buildings[i] for i in keep]
        L.building_tags = [L.building_tags[i] for i in keep]

    # ------------------------------------------------------------ 3D models (SketchUp, Revit)
    def models(self, role=None):
        return [m for m in self.data["models"] if role is None or m["role"] == role]

    def model(self, mid):
        for m in self.data["models"]:
            if m["id"] == mid:
                return m
        raise ValueError("That model isn't in this Appraisal.")

    def add_model(self, mesh, params, role, filename, original):
        """Place a model in BNG (params: a two-point transform, or None when the file is already placed)."""
        if role not in models3d.ROLES:
            raise ValueError(f"Unknown model role: {role}")
        stem = re.sub(r"[^A-Za-z0-9]+", "-", Path(filename).stem).strip("-").lower() or "model"
        mid = f"{stem}-{uuid.uuid4().hex[:6]}"
        V = models3d.place(mesh, params) if params is not None else mesh.V
        folder = self.folder / "models"
        folder.mkdir(exist_ok=True)
        np.savez_compressed(folder / f"{mid}.npz", V=V, F=mesh.F, part=mesh.part)
        (folder / f"{mid}{Path(filename).suffix.lower()}").write_bytes(original)
        rec = {"id": mid, "name": filename, "role": role, "aligned": params is not None, "z_mode": mesh.z_mode,
               "parts": mesh.names[:200], "triangles": int(len(mesh.F)), "imported": date.today().isoformat()}
        self.data["models"].append(rec)
        self._cache.clear()
        self._layers.pop("study", None)
        self.save()
        return rec

    def set_model_role(self, mid, role):
        if role not in models3d.ROLES:
            raise ValueError(f"Unknown model role: {role}")
        self.model(mid)["role"] = role
        self._cache.clear()
        self._layers.pop("study", None)
        self.save()

    def remove_model(self, mid):
        rec = self.model(mid)
        self.data["models"].remove(rec)
        for p in (self.folder / "models").glob(f"{mid}.*"):
            p.unlink(missing_ok=True)
        self._cache.clear()
        self._layers.pop("study", None)
        self.save()

    def _model_arrays(self, rec):
        def load():
            z = np.load(self.folder / "models" / f"{rec['id']}.npz")
            return z["V"], z["F"]
        return self.cached(("model-arrays", rec["id"]), load)

    def placed_models(self):
        """Every model in BNG, heights above the ground it stands on, with its clean faces and footprints."""
        def make():
            try:
                dem = self.terrain()
            except NotReady:
                dem = None
            out = []
            for rec in self.data["models"]:
                V, F = self._model_arrays(rec)
                V = V.copy()
                lo, hi = V[:, :2].min(axis=0), V[:, :2].max(axis=0)
                anchor = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2)
                if rec.get("z_mode") == "aod":
                    g = float(dem.sample(np.array([anchor[0]]), np.array([anchor[1]]))[0]) if dem is not None else np.nan
                    V[:, 2] -= g if np.isfinite(g) else V[:, 2].min()
                out.append(models3d.Placed(rec, V, F, models3d.footprint(V, F), anchor))
            return out
        return self.cached("models", make)

    def model_triangles(self):
        """Every model triangle (T, 3, 3) in BNG, heights above the ground: they cast shadows."""
        ms = self.placed_models()
        return np.concatenate([m.V[m.F] for m in ms]) if ms else None

    def model_footprints(self):
        return [(m.rec["role"], m.footprint) for m in self.placed_models() if not m.footprint.is_empty]

    # ------------------------------------------------------------ surveys and MasterMap
    def surveys(self, kind=None):
        return [s for s in self.data["surveys"] if kind is None or s["kind"] == kind]

    def survey(self, sid):
        for s in self.data["surveys"]:
            if s["id"] == sid:
                return s
        raise ValueError("That survey isn't in this Appraisal.")

    def add_survey(self, drawing, params, kind, consultant, filename, original):
        """Place a drawing in BNG with the given transform and keep it, with its layer mapping."""
        if kind not in surveys.KINDS:
            raise ValueError(f"Unknown survey type: {kind}")
        stem = re.sub(r"[^A-Za-z0-9]+", "-", Path(filename).stem).strip("-").lower() or "survey"
        sid = f"{stem}-{uuid.uuid4().hex[:6]}"
        fc = surveys.place(drawing, params)
        folder = self.folder / "surveys"
        folder.mkdir(exist_ok=True)
        (folder / f"{sid}.geojson").write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
        (folder / f"{sid}{Path(filename).suffix.lower()}").write_bytes(original)
        layers = drawing.layers
        rec = {"id": sid, "name": filename, "kind": kind, "consultant": consultant or "", "layers": layers,
               "mapping": surveys.mapping_for(layers, consultant, kind), "transform": params,
               "aligned": params != surveys.IDENTITY, "imported": date.today().isoformat()}
        self.data["surveys"].append(rec)
        self._cache.clear()
        self._layers.pop("study", None)
        self.save()
        return rec

    def set_survey_mapping(self, sid, mapping_):
        rec = self.survey(sid)
        allowed = set(surveys.TARGETS) | set(heights_targets())
        bad = [v for v in mapping_.values() if v not in allowed]
        if bad:
            raise ValueError(f"Unknown layer target: {bad[0]}")
        rec["mapping"].update({k: v for k, v in mapping_.items() if k in rec["layers"]})
        surveys.save_mapping(rec["consultant"], {k: v for k, v in mapping_.items() if k in rec["layers"]})
        self._cache.clear()
        self._layers.pop("study", None)
        self.save()

    def remove_survey(self, sid):
        rec = self.survey(sid)
        self.data["surveys"].remove(rec)
        for p in (self.folder / "surveys").glob(f"{sid}.*"):
            p.unlink(missing_ok=True)
        self._cache.clear()
        self._layers.pop("study", None)
        self.save()

    def survey_features(self, sid):
        return self.cached(("survey", sid), lambda: json.loads(
            (self.folder / "surveys" / f"{sid}.geojson").read_text(encoding="utf-8")))

    # ------------------------------------------------------------ historic mapping
    def import_historic(self, image, world_text, title, credit="", filename="map"):
        m = historic.from_image(image, world_text, title, credit)
        self.store_dataset("historic", f"historic-{historic.slug(m.title)}.npz", historic.to_bytes(m),
                           title=m.title, credit=m.credit, source="import", original=filename,
                           keep_on_new_site=True)
        return m

    def fetch_historic(self, series):
        bounds = self.require_site().boundary.buffer(MOVEMENT_REACH_M / 3).envelope.bounds
        m = historic.fetch_nls(series, bounds)
        self.store_dataset("historic", f"historic-{series}-{date.today().isoformat()}.npz", historic.to_bytes(m),
                           title=m.title, credit=m.credit, source="nls", series=series,
                           retrieved=date.today().isoformat())
        return m

    def historic_map(self):
        def make():
            meta = self.dataset("historic")
            if not meta:
                raise NotReady("No historic map yet. Import a georeferenced map image in the Data step, or fetch "
                               "NLS tiles once HM holds an NLS licence.")
            return historic.from_bytes(self.dataset_path("historic").read_bytes(), meta["title"], meta["credit"])
        return self.cached("historic", make)

    # ------------------------------------------------------------ annotations
    def annotations(self):
        return self.data["annotations"]

    def add_annotation(self, tool, coords_wgs84, theme=None, meaning=None, text=""):
        from shapely.geometry import LineString, Point, Polygon
        if tool not in ANNOTATION_TOOLS:
            raise ValueError(f"Unknown Annotation tool: {tool}")
        pts = [geo.to_bng(lon, lat) for lon, lat in coords_wgs84]
        need = {"zone": 3, "arrow": 2, "desire": 2, "keyview": 2, "label": 1, "marker": 1}[tool]
        if len(pts) < need:
            raise ValueError(f"A {ANNOTATION_TOOLS[tool]} needs at least {need} point{'s' if need > 1 else ''}.")
        if tool == "zone":
            g = Polygon(pts)
            g = g if g.is_valid else g.buffer(0)
            if meaning not in ("constraint", "opportunity"):
                raise ValueError("A Zone is either a Constraint or an Opportunity.")
        elif tool in ("arrow", "desire", "keyview"):
            g = LineString(pts[:2] if tool == "keyview" else pts)
        else:
            g = Point(pts[0])
        # The House Style: Key Views, Labels and Markers are architect's judgement, so Ink; the rest take a Theme
        from .style import THEMES
        if tool in ("keyview", "label", "marker"):
            theme = "ink"
        elif tool == "desire":
            theme = theme if theme in THEMES and theme != "site" else "ped"
        elif theme not in THEMES or theme == "site":
            if tool == "arrow" and theme == "ink":
                pass
            else:
                raise ValueError("Choose the Theme this belongs to. Red is kept for the Site.")
        ann = {"id": uuid.uuid4().hex[:8], "tool": tool, "theme": theme,
               "meaning": meaning if tool == "zone" else None, "text": (text or "").strip()[:80],
               "geometry": mapping(g)}
        self.data["annotations"].append(ann)
        self.save()
        return ann

    def remove_annotation(self, aid):
        before = len(self.data["annotations"])
        self.data["annotations"] = [a for a in self.data["annotations"] if a["id"] != aid]
        if len(self.data["annotations"]) == before:
            raise ValueError("That Annotation isn't in this Appraisal.")
        self.save()

    def movement(self):
        return self.layers("movement")

    def stops(self):
        """(stops, credit): NaPTAN where it was fetched, otherwise OpenStreetMap."""
        def make():
            path = self.dataset_path("naptan")
            if path and path.exists():
                meta = self.dataset("naptan")
                return (transport.parse(path.read_text(encoding="utf-8")),
                        f"{transport.CREDIT}, retrieved {_nice(meta['retrieved'])}")
            m = self.movement()
            return transport.from_osm(m.stops, m.stations), None
        return self.cached("stops", make)

    def isochrones(self):
        def make():
            water = self.layers("location").water if "location" in self.data["snapshots"] else []
            try:
                return isochrones.compute(self.require_site().boundary, self.movement(), water)
            except isochrones.NoNetwork as exc:
                raise NotReady(str(exc)) from None
        return self.cached("isochrones", make)

    # ------------------------------------------------------------ buildings and climate
    def heights(self):
        """A Height for every building in the study context, best source first (see heights.py)."""
        return self.cached("heights", lambda: heights.heights(self.layers("study"),
                                                              self.data.get("height_overrides", {})))

    def set_height(self, building_id, metres):
        """The architect's height for one building, or None to go back to the data."""
        o = self.data.setdefault("height_overrides", {})
        if metres is None:
            o.pop(building_id, None)
        else:
            metres = float(metres)
            if not 0.5 <= metres <= 400:
                raise ValueError("A building height must be between 0.5 m and 400 m.")
            o[building_id] = round(metres, 2)
        self._cache.clear()
        self.save()

    def lonlat(self):
        return geo.from_bng(*self.require_site().boundary.centroid.coords[0])

    def import_wind(self, content, filename):
        text = content.decode("utf-8-sig", errors="replace") if isinstance(content, bytes) else content
        rec = wind.parse(text, filename)  # raises WindProblem with a plain message
        self.store_dataset("wind", f"wind-{Path(filename).stem or 'data'}.csv", text, source=rec.source,
                           station=rec.station, period=rec.period, readings=int(len(rec.direction)),
                           original=filename, keep_on_new_site=True)
        return rec

    def wind(self):
        def make():
            meta = self.dataset("wind")
            if not meta:
                raise NotReady("Import wind data first (Data step): a Met Office MIDAS Open hourly file, or a CSV "
                               "with direction and speed columns.")
            return wind.parse(self.dataset_path("wind").read_text(encoding="utf-8"), meta.get("original", ""))
        return self.cached("wind", make)

    # ------------------------------------------------------------ ground levels
    def terrain(self):
        """The best ground levels held: an imported grid (LiDAR, OS Terrain 50) before the fetched tiles."""
        def make():
            for name in ("terrain-import", "terrain"):
                meta = self.dataset(name)
                path = self.dataset_path(name)
                if meta and path and path.exists():
                    return terrain.DEM.from_bytes(path.read_bytes(), meta.get("source", name), meta.get("credit", ""),
                                                  meta.get("note", ""))
            raise NotReady("No ground levels yet. Refresh context to fetch them, or import a LiDAR or OS Terrain 50 "
                           "grid (.asc) in the Data step.")

        def with_survey():
            dem = make()
            # A Topographic Survey's spot levels win inside the Site (v1 scope: Survey, then LiDAR, then OS)
            for rec in self.surveys(kind="topographic"):
                pts = surveys.levels(self.survey_features(rec["id"]))
                site = self.require_site().boundary
                if len(pts) >= 3:
                    inside = pts[shapely.contains_xy(site.buffer(20), pts[:, 0], pts[:, 1])]
                    if len(inside) >= 3:
                        dem = surveys.surveyed_dem(dem, inside, site.buffer(5))
                        dem.credit = f"{dem.credit}; levels inside the Site from {rec['name']}"
            return dem
        return self.cached("terrain", with_survey)

    def import_terrain(self, content, filename):
        text = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else content
        dem = terrain.read_asc(text, source="import", credit=f"Ground levels imported from {filename}")
        keep = self.require_site().boundary.buffer(MOVEMENT_REACH_M).envelope.bounds
        try:
            dem = dem.clip(keep)  # only what the Diagrams can use, so the Appraisal stays small
        except terrain.TerrainProblem:
            raise terrain.TerrainProblem("That grid doesn't cover the Site.") from None
        self.store_dataset("terrain-import", f"terrain-{Path(filename).stem}.npz", dem.to_bytes(),
                           source="import", credit=dem.credit, note="", original=filename,
                           cell=dem.cell, keep_on_new_site=True)
        return dem

    def refresh_terrain(self, extent):
        """Open Terrain Tiles over the extent. Not fatal: Diagrams that need levels will say so."""
        self.data["datasets"].pop("terrain", None)
        try:
            dem = terrain.fetch_tiles(extent.bounds)
        except terrain.TerrainProblem:
            return
        self.store_dataset("terrain", f"terrain-{date.today().isoformat()}.npz", dem.to_bytes(),
                           source="tiles", credit=terrain.TILES_CREDIT, note=terrain.TILES_NOTE,
                           retrieved=date.today().isoformat(), cell=dem.cell)

    def covers(self, profile, bounds):
        extent = self.data["snapshots"].get(profile, {}).get("extent")
        return profile in self.data["snapshots"] and (not extent or box(*extent).buffer(1).contains(bounds))

    def require_coverage(self, profile, bounds):
        """Refuse to draw a Frame that reaches past the fetched data, rather than show blank context."""
        extent = self.data["snapshots"].get(profile, {}).get("extent")
        if extent and not box(*extent).buffer(1).contains(bounds):
            raise NotReady("This Frame reaches beyond the context fetched for the Site. Refresh context.")

    def fetch_extents(self, location_scale=None):
        """The BNG boxes to fetch: the widest Frame at the scale each Diagram will use, plus 10% air."""
        area = self.study_area
        cx, cy = area.centroid.coords[0]
        minx, miny, maxx, maxy = area.bounds
        fw, fh = frames.FRAMES["full"]
        try:
            plan_scale = frames.fit_scale(maxx - minx, maxy - miny, (fw, fh - 8))
        except ValueError:
            plan_scale = frames.PLAN_SCALES[-1]

        def around(scale):
            hw = LOCATION_FETCH_FRAME[0] * scale / 1000 * 0.55
            hh = LOCATION_FETCH_FRAME[1] * scale / 1000 * 0.55
            return box(cx - hw, cy - hh, cx + hw, cy + hh)

        location_scale = location_scale or max(frames.LOCATION_SCALES)  # so either Location scale works
        movement = self.require_site().boundary.buffer(MOVEMENT_REACH_M).envelope
        return {"study": around(plan_scale), "location": around(location_scale), "movement": movement}

    def refresh_context(self, location_scale=None, endpoints=context.ENDPOINTS, progress=lambda msg: None):
        """Fetch fresh context from OpenStreetMap and snapshot it. Slow: tens of seconds, minutes if busy."""
        s = self.require_site()
        lon, lat = geo.from_bng(*s.boundary.centroid.coords[0])
        progress("Finding the Jurisdiction")
        self.jurisdiction = context.jurisdiction(lon, lat, endpoints)
        queries = {"study": context.study_query, "location": context.location_query,
                   "movement": context.movement_query}
        extents = self.fetch_extents(location_scale)
        for profile, extent in extents.items():
            progress(f"Fetching {profile} context")
            w, s_, e, n = geo.geom_from_bng(extent).bounds
            raw = context.fetch(queries[profile]((s_, w, n, e)), endpoints)
            self.store_snapshot(profile, raw, raw.pop("_endpoint", ""), extent=extent)
        progress("Fetching NaPTAN bus and rail stops")
        self.refresh_naptan(extents["movement"])
        progress("Fetching ground levels")
        self.refresh_terrain(extents["study"])
        self.save()

    def refresh_naptan(self, extent):
        """NaPTAN stops for the movement extent. Not fatal: Diagrams fall back to OpenStreetMap stops."""
        codes = transport.area_codes(self.movement().stops)
        self.data["datasets"].pop("naptan", None)
        if not codes:
            return
        try:
            text = transport.fetch_csv(codes)
        except transport.TransportProblem:
            return
        self.store_dataset("naptan", f"naptan-{date.today().isoformat()}.csv", transport.filtered_csv(text, extent),
                           retrieved=date.today().isoformat(), areas=codes, credit=transport.CREDIT)


def _nice(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}"
