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

from . import context, frames, geo
from .site import Site

LOCATION_FETCH_FRAME = (320, 186)  # widest Frame, so any Location Frame is covered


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
        self._snapshots.clear()
        self._layers.clear()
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
        self.save()
        return snap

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
            self._layers[profile] = context.parse(self.snapshot(profile).raw)
        return self._layers[profile]

    def require_coverage(self, profile, bounds):
        """Refuse to draw a Frame that reaches past the fetched data, rather than show blank context."""
        extent = self.data["snapshots"].get(profile, {}).get("extent")
        if extent and not box(*extent).buffer(1).contains(bounds):
            raise NotReady("This Frame reaches beyond the context fetched for the Site. Refresh context.")

    def fetch_extents(self, location_scale=25000):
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

        return {"study": around(plan_scale), "location": around(location_scale)}

    def refresh_context(self, location_scale=25000, endpoints=context.ENDPOINTS, progress=lambda msg: None):
        """Fetch fresh context from OpenStreetMap and snapshot it. Slow: tens of seconds, minutes if busy."""
        s = self.require_site()
        lon, lat = geo.from_bng(*s.boundary.centroid.coords[0])
        progress("Finding the Jurisdiction")
        self.jurisdiction = context.jurisdiction(lon, lat, endpoints)
        queries = {"study": context.study_query, "location": context.location_query}
        for profile, extent in self.fetch_extents(location_scale).items():
            progress(f"Fetching {profile} context")
            w, s_, e, n = geo.geom_from_bng(extent).bounds
            raw = context.fetch(queries[profile]((s_, w, n, e)), endpoints)
            self.store_snapshot(profile, raw, raw.pop("_endpoint", ""), extent=extent)
        self.save()
