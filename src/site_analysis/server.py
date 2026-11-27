"""The local web app (ADR 0001): a browser interface over the engine, served on this machine only.

Run:  python -m site_analysis      then open http://127.0.0.1:8765
"""
import json
import os
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from shapely.geometry import mapping

from . import __version__, appraisal, context, export, geo, site
from .diagrams import BUILDERS
from .frames import FRAMES, LOCATION_SCALES

UI = Path(__file__).parent / "ui"
HOST, PORT = "127.0.0.1", 8765
ALLOWED_ORIGINS = {f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"}
USER_FACING = (appraisal.NotReady, appraisal.AppraisalExists, site.ImportProblem, context.FetchProblem,
               export.ExportProblem, FileNotFoundError, ValueError)
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


class State:
    appr = None
    job = {"running": False, "message": "", "error": None}
    lock = threading.Lock()


def _wgs84(geom):
    return mapping(geo.geom_from_bng(geom))


def summary():
    a = State.appr
    out = {"version": __version__, "frames": list(FRAMES), "diagrams": list(BUILDERS),
           "location_scales": list(LOCATION_SCALES), "job": State.job, "appraisal": None,
           "default_folder": str(Path.home() / "Documents" / "Site Appraisals")}
    if a is None:
        return out
    s = a.site
    exports = sorted(p.name for p in a.exports_dir.glob("*") if p.suffix in (".pdf", ".svg", ".png"))
    out["appraisal"] = {
        "name": a.name, "folder": str(a.folder), "jurisdiction": a.jurisdiction,
        "study_distance": a.study_distance, "snapshots": a.data["snapshots"], "exports": exports,
        "site": _wgs84(s.boundary) if s else None, "site_source": s.source if s else None,
        "site_area_m2": round(s.boundary.area) if s else None,
        "study_area": _wgs84(a.study_area) if s else None,
    }
    return out


def _refresh(location_scale):
    def progress(msg):
        State.job["message"] = msg
    try:
        State.appr.refresh_context(location_scale=location_scale, progress=progress)
        State.job.update(running=False, message="Context fetched", error=None)
    except Exception as exc:  # surfaced to the user through /api/state
        State.job.update(running=False, message="", error=str(exc))


class Handler(BaseHTTPRequestHandler):
    server_version = f"SiteAnalysis/{__version__}"

    def log_message(self, fmt, *args):
        pass

    # ---------------------------------------------------------------- plumbing
    def _send(self, status, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _json(self):
        return json.loads(self._body() or b"{}")

    def _guard(self):
        """Only this app's own page may change things: blocks other websites posting to localhost."""
        origin = self.headers.get("Origin")
        return self.headers.get("X-Site-Analysis") == "1" and (origin is None or origin in ALLOWED_ORIGINS)

    def _run(self, fn):
        try:
            fn()
        except USER_FACING as exc:
            self._send(400, {"error": str(exc)})
        except Exception as exc:
            traceback.print_exc()
            self._send(500, {"error": f"Something went wrong: {exc}"})

    # ---------------------------------------------------------------- routes
    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            return self._static("index.html")
        if url.path.startswith("/ui/"):
            return self._static(url.path[4:])
        if url.path == "/api/state":
            return self._send(200, summary())
        if url.path == "/api/diagram":
            return self._run(lambda: self._diagram(parse_qs(url.query)))
        self._send(404, {"error": "Not found"})

    def do_POST(self):
        if not self._guard():
            return self._send(403, {"error": "Forbidden"})
        routes = {"/api/appraisal": self._appraisal, "/api/site/draw": self._draw, "/api/site/import": self._import,
                  "/api/study": self._study, "/api/context/refresh": self._context, "/api/export": self._export,
                  "/api/open-exports": self._open_exports}
        fn = routes.get(urlparse(self.path).path)
        if fn is None:
            return self._send(404, {"error": "Not found"})
        self._run(fn)

    def _static(self, name):
        path = (UI / name).resolve()
        if UI.resolve() not in path.parents or not path.is_file():
            return self._send(404, {"error": "Not found"})
        self._send(200, path.read_bytes(), CONTENT_TYPES.get(path.suffix, "application/octet-stream"))

    def _need(self):
        if State.appr is None:
            raise appraisal.NotReady("Create or open an Appraisal first.")
        return State.appr

    def _appraisal(self):
        req = self._json()
        raw_folder = (req.get("folder") or "").strip()
        if not raw_folder:
            raise ValueError("Choose a folder for the Appraisal.")
        folder = Path(raw_folder).expanduser()
        if req.get("action") == "new":
            name = (req.get("name") or "").strip() or folder.name
            State.appr = appraisal.Appraisal.create(folder, name)
        else:
            State.appr = appraisal.Appraisal.open(folder)
        self._send(200, summary())

    def _draw(self):
        coords = self._json().get("coordinates") or []
        self._need().set_site(site.from_wgs84(coords), source="drawn")
        self._send(200, summary())

    def _import(self):
        name = os.path.basename(self.headers.get("X-Filename", "boundary"))
        poly = site.load_boundary(self._body(), name)
        self._need().set_site(poly, source=name)
        self._send(200, summary())

    def _study(self):
        self._need().set_study_distance(float(self._json().get("distance", 500)))
        self._send(200, summary())

    def _context(self):
        a = self._need()
        a.require_site()
        scale = int(self._json().get("location_scale", 25000))
        with State.lock:
            if State.job["running"]:
                raise appraisal.NotReady("Context is already being fetched.")
            State.job.update(running=True, message="Starting", error=None)
        threading.Thread(target=_refresh, args=(scale,), daemon=True).start()
        self._send(202, summary())

    def _build(self, kind, frame, scale=None):
        if kind not in BUILDERS:
            raise ValueError(f"Unknown Diagram: {kind}")
        if frame not in FRAMES:
            raise ValueError(f"Unknown Frame: {frame}")
        kwargs = {"scale": scale} if kind == "location" and scale else {}
        return BUILDERS[kind](self._need(), frame=frame, **kwargs)

    def _diagram(self, q):
        scale = int(q["scale"][0]) if q.get("scale") else None
        d = self._build(q.get("kind", ["location"])[0], q.get("frame", ["full"])[0], scale)
        self._send(200, d.svg, "image/svg+xml")

    def _export(self):
        req = self._json()
        d = self._build(req.get("kind"), req.get("frame", "full"), req.get("scale"))
        frame = d.frame.replace(":", "x")  # "16:9" is not a valid Windows filename
        paths = export.export(d, self._need().exports_dir, f"{d.kind}-{frame}-1to{d.scale}")
        self._send(200, {"files": {k: str(v) for k, v in paths.items()}, "state": summary()})

    def _open_exports(self):
        os.startfile(self._need().exports_dir)  # Windows: opens the folder in Explorer
        self._send(200, {"ok": True})


def main(open_browser=True):
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}/"
    print(f"Site Analysis Tool {__version__} running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
