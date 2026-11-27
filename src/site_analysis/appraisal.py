"""The Appraisal: the saved, reopenable record for one Site, kept in the project's folder.

    <folder>/appraisal.json           Site, Study Area, Jurisdiction, snapshot index
    <folder>/snapshots/<profile>-<date>.json   raw OpenStreetMap data, exactly as fetched
    <folder>/exports/                 exported Diagrams

Context is a dated snapshot, so a Diagram exported at Stage 1 re-exports identically at Stage 2.
Refreshing it is a deliberate act (refresh_context).
"""
import json
from datetime import date
from pathlib import Path

from shapely.geometry import box, mapping, shape

from . import context, frames, geo, heights, isochrones, transport, wind
from .site import Site

LOCATION_FETCH_FRAME = (320, 186)  # widest Frame, so any Location Frame is covered
MOVEMENT_REACH_M = max(isochrones.BANDS) * isochrones.WALK_M_PER_MIN + 200  # the longest walk, plus air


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
            self._layers[profile] = parse(self.snapshot(profile).raw)
        return self._layers[profile]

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
