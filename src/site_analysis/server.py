"""The local web app (ADR 0001): a browser interface over the engine. It answers only to this machine until an
account exists; then everyone signs in, and it can be opened to other machines (ADR 0003).

Run:  python -m site_analysis      then open http://127.0.0.1:8765
"""
import ipaddress
import json
import os
import shutil
import socket
import threading
import time
import traceback
import webbrowser
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import uuid
from urllib.parse import parse_qs, quote, unquote, urlparse

from shapely.affinity import affine_transform
from shapely.geometry import mapping, shape

import numpy as np

from . import (__version__, animate, appraisal, auth, context, export, geo, heights, historic, models3d, site, style,
               surveys, terrain, wind)
from .style import THEMES
from . import diagrams
from .diagrams import SPECS
from .frames import FRAMES, LOCATION_SCALES

UI = Path(__file__).parent / "ui"
HOST, PORT = "127.0.0.1", 8765
PROXY_HEADERS = ("X-Forwarded-For", "X-Forwarded-Host", "Forwarded", "X-Real-IP", "CF-Connecting-IP")
DOWNLOADS = {".pdf": "application/pdf", ".svg": "image/svg+xml", ".png": "image/png", ".mp4": "video/mp4"}
USER_FACING = (appraisal.NotReady, appraisal.AppraisalExists, site.ImportProblem, context.FetchProblem,
               export.ExportProblem, wind.WindProblem, terrain.TerrainProblem, animate.AnimationProblem,
               historic.HistoricProblem, auth.AccountProblem,
               FileNotFoundError, ValueError)
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


class State:
    appr = None
    job = {"running": False, "message": "", "error": None}
    anim = {"running": False, "message": "", "error": None, "file": None}
    pending = {}  # drawings waiting for two-point alignment: id -> dict
    lock = threading.Lock()


def _wgs84(geom):
    return mapping(geo.geom_from_bng(geom))


def summary():
    a = State.appr
    out = {"version": __version__, "frames": list(FRAMES), "diagrams": [s.kind for s in SPECS],
           "diagram_specs": [s.describe() for s in SPECS], "animations": animate.describe(), "anim": State.anim,
           "location_scales": list(LOCATION_SCALES), "job": State.job, "appraisal": None,
           "default_folder": str(Path.home() / "Documents" / "Site Appraisals"),
           "themes": [{"key": k, "name": t.name, "hue": t.hue} for k, t in THEMES.items() if k != "site"],
           "survey_kinds": surveys.KINDS, "annotation_tools": appraisal.ANNOTATION_TOOLS,
           "nls_licence": historic.nls_allowed(), "nls_series": {k: v[0] for k, v in historic.NLS_SERIES.items()},
           "outline_styles": {k: o.label for k, o in style.OUTLINES.items()}, "model_roles": models3d.ROLES}
    if a is None:
        return out
    s = a.site
    exports = sorted(p.name for p in a.exports_dir.glob("*") if p.suffix in (".pdf", ".svg", ".png", ".mp4"))
    out["appraisal"] = {
        "name": a.name, "folder": str(a.folder), "jurisdiction": a.jurisdiction,
        "study_distance": a.study_distance, "snapshots": a.data["snapshots"], "exports": exports,
        "site": _wgs84(s.boundary) if s else None, "site_source": s.source if s else None,
        "site_area_m2": round(s.boundary.area) if s else None,
        "study_area": _wgs84(a.study_area) if s else None,
        "datasets": a.data.get("datasets", {}),
        "surveys": [{k: r[k] for k in ("id", "name", "kind", "consultant", "aligned")} | {"layers": len(r["layers"])}
                    for r in a.surveys()],
        "annotations": _annotations_wgs84(a),
        "outlines": a.outlines.key,
        "models": [{k: r[k] for k in ("id", "name", "role", "triangles", "aligned")} for r in a.models()],
        "model_footprints": _model_footprints(a),
    }
    return out


def _model_footprints(a):
    """Imported models' footprints on the map, so a placement can be checked by eye."""
    feats = []
    if a.models():
        for m in a.placed_models():
            if not m.footprint.is_empty:
                feats.append({"type": "Feature", "geometry": _wgs84(m.footprint.simplify(0.2)),
                              "properties": {"role": m.rec["role"], "name": m.rec["name"]}})
    return {"type": "FeatureCollection", "features": feats}


def _annotations_wgs84(a):
    feats = []
    for ann in a.annotations():
        g = geo.geom_from_bng(shape(ann["geometry"]))
        hue = THEMES[ann["theme"]].hue if ann["theme"] in THEMES else "#1A1A1A"
        feats.append({"type": "Feature", "geometry": mapping(g),
                      "properties": {"id": ann["id"], "tool": ann["tool"], "theme": ann["theme"], "hue": hue,
                                     "meaning": ann["meaning"] or "", "text": ann["text"],
                                     "label": appraisal.ANNOTATION_TOOLS[ann["tool"]]}})
    return {"type": "FeatureCollection", "features": feats}


def _refresh():
    def progress(msg):
        State.job["message"] = msg
    try:
        State.appr.refresh_context(progress=progress)
        State.job.update(running=False, message="Context fetched", error=None)
    except Exception as exc:  # surfaced to the user through /api/state
        State.job.update(running=False, message="", error=str(exc))


def _animate(kind, opts):
    def progress(msg):
        State.anim["message"] = msg
    try:
        path = animate.make(State.appr, kind, progress=progress, **opts)
        State.anim.update(running=False, message=f"Saved {path.name}", error=None, file=str(path))
    except Exception as exc:  # surfaced to the user through /api/state
        traceback.print_exc()
        State.anim.update(running=False, message="", error=str(exc))


def _local_hosts(port):
    return {f"127.0.0.1:{port}", f"localhost:{port}"}


def _is_loopback(host):
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = f"SiteAnalysis/{__version__}"
    user = None

    def log_message(self, fmt, *args):
        pass

    # ---------------------------------------------------------------- plumbing
    def _send(self, status, body, ctype="application/json", headers=None):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _json(self):
        return json.loads(self._body() or b"{}")

    def _guard(self):
        """Only this app's own page may change things: blocks other websites posting to it."""
        if self.headers.get("X-Site-Analysis") != "1":
            return False
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        netloc = urlparse(origin).netloc.lower()
        if not auth.enabled():
            return netloc in _local_hosts(self.server.server_address[1])
        return netloc in {(self.headers.get(h) or "").lower() for h in ("Host", "X-Forwarded-Host")} - {""}

    def _from_this_pc(self):
        """Without accounts the tool answers only to this PC's own addresses, and not through a proxy or tunnel.
        This also stops another website reaching it by pointing its own name at 127.0.0.1."""
        host = (self.headers.get("Host") or "").lower()
        return host in _local_hosts(self.server.server_address[1]) and \
            not any(self.headers.get(h) for h in PROXY_HEADERS)

    def _session(self):
        try:
            morsel = SimpleCookie(self.headers.get("Cookie") or "").get(auth.COOKIE)
        except CookieError:
            return None
        return morsel.value if morsel else None

    def _gate(self, path):
        """Whether the request may go on. If not, it is answered here: with the sign-in page, or refused."""
        self.user = None
        if not auth.enabled():
            if self._from_this_pc():
                return True
            self._body()
            self._send(403, {"error": "This tool answers only to the PC it runs on until an account is added "
                                      "(python -m site_analysis add-user NAME)."})
            return False
        self.user = auth.who(self._session())
        if self.user or path == "/api/login" or path.startswith("/ui/"):
            return True
        self._body()
        if path in ("/", "/index.html"):
            self._static("login.html")
        else:
            self._send(401, {"error": "Sign in first.", "signin": True})
        return False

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
        if not self._gate(url.path):
            return
        if url.path in ("/", "/index.html"):
            return self._static("index.html")
        if url.path.startswith("/ui/"):
            return self._static(url.path[4:])
        if url.path == "/api/state":
            return self._send(200, summary() | {"user": self.user, "accounts": auth.enabled()})
        if url.path == "/api/diagram":
            return self._run(lambda: self._diagram(parse_qs(url.query)))
        if url.path == "/api/buildings":
            return self._run(self._buildings)
        if url.path == "/api/survey":
            return self._run(lambda: self._survey_get(parse_qs(url.query).get("id", [""])[0]))
        if url.path == "/api/download":
            return self._run(lambda: self._download(parse_qs(url.query).get("name", [""])[0]))
        self._send(404, {"error": "Not found"})

    def do_POST(self):
        if not self._guard():
            self._body()  # read what was sent first, or Windows may reset the connection before the 403 arrives
            return self._send(403, {"error": "Forbidden"})
        if not self._gate(urlparse(self.path).path):
            return
        routes = {"/api/login": self._login, "/api/logout": self._logout,"/api/appraisal": self._appraisal, "/api/site/draw": self._draw, "/api/site/import": self._import,
                  "/api/study": self._study, "/api/context/refresh": self._context, "/api/export": self._export,
                  "/api/open-exports": self._open_exports, "/api/wind/import": self._wind,
                  "/api/buildings/height": self._height, "/api/terrain/import": self._terrain,
                  "/api/animate": self._animation, "/api/survey/import": self._survey_import,
                  "/api/align": self._align, "/api/survey/mapping": self._survey_mapping,
                  "/api/survey/remove": self._survey_remove, "/api/annotation/add": self._annotation_add,
                  "/api/annotation/remove": self._annotation_remove, "/api/historic/import": self._historic_import,
                  "/api/historic/fetch": self._historic_fetch, "/api/settings": self._settings,
                  "/api/style": self._style, "/api/model/import": self._model_import,
                  "/api/model/role": self._model_role, "/api/model/remove": self._model_remove}
        fn = routes.get(urlparse(self.path).path)
        if fn is None:
            return self._send(404, {"error": "Not found"})
        self._run(fn)

    def _static(self, name):
        path = (UI / name).resolve()
        if UI.resolve() not in path.parents or not path.is_file():
            return self._send(404, {"error": "Not found"})
        self._send(200, path.read_bytes(), CONTENT_TYPES.get(path.suffix, "application/octet-stream"))

    # -------------------------------------------------------- signing in
    def _login(self):
        req = self._json()
        try:
            token = auth.sign_in(req.get("name", ""), req.get("password", ""))
        except auth.SignInRefused as exc:
            time.sleep(1)  # slows down guessing
            return self._send(401, {"error": str(exc)})
        https = (self.headers.get("X-Forwarded-Proto") or "").lower() == "https" or \
            (self.headers.get("Origin") or "").startswith("https://")
        cookie = f"{auth.COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={auth.SESSION_SECONDS}"
        self._send(200, {"ok": True}, headers={"Set-Cookie": cookie + ("; Secure" if https else "")})

    def _logout(self):
        auth.sign_out(self._session())
        self._send(200, {"ok": True},
                   headers={"Set-Cookie": f"{auth.COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"})

    def _download(self, name):
        """An exported file, for someone using the tool from another machine."""
        folder = self._need().exports_dir.resolve()
        path = (folder / os.path.basename(name)).resolve()
        if path.parent != folder or path.suffix.lower() not in DOWNLOADS or not path.is_file():
            return self._send(404, {"error": "Not found"})
        self.send_response(200)
        self.send_header("Content-Type", DOWNLOADS[path.suffix.lower()])
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(path.name))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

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
        name = os.path.basename(unquote(self.headers.get("X-Filename", "boundary")))
        a = self._need()
        try:
            poly = site.load_boundary(self._body(), name)
        except site.NeedsAlignment as exc:  # a red line on a local grid: place it with two points
            drawing = surveys.Drawing(name, [surveys.Item("Red line", exc.polygon, "area")])
            return self._send(200, self._pend(drawing, purpose="site", filename=name))
        a.set_site(poly, source=name)
        self._send(200, summary())

    # -------------------------------------------------------- surveys and alignment
    def _pend(self, drawing, purpose, filename, kind="", consultant="", original=b"", **extra):
        pid = uuid.uuid4().hex[:10]
        State.pending[pid] = {"drawing": drawing, "purpose": purpose, "filename": filename, "kind": kind,
                              "consultant": consultant, "original": original, **extra}
        return {"needs_alignment": True, "pending": pid, "name": filename, "units": drawing.units,
                "svg": surveys.preview_svg(drawing)}

    def _survey_import(self):
        a = self._need()
        a.require_site()
        name = os.path.basename(unquote(self.headers.get("X-Filename", "survey.dxf")))
        kind = self.headers.get("X-Kind", "topographic")
        consultant = unquote(self.headers.get("X-Consultant", "")).strip()
        body = self._body()
        drawing = surveys.read(body, name)
        if drawing.in_bng():
            a.add_survey(drawing, surveys.IDENTITY, kind, consultant, name, body)
            return self._send(200, summary())
        self._send(200, self._pend(drawing, "survey", name, kind, consultant, body))

    def _align(self):
        a = self._need()
        req = self._json()
        p = State.pending.get(req.get("pending", ""))
        if p is None:
            raise ValueError("That drawing is no longer waiting to be aligned. Import it again.")
        local, world = req.get("local") or [], req.get("world") or []
        if len(local) != 2 or len(world) != 2:
            raise ValueError("Pick two points on the drawing and the same two points on the map.")
        d = p["drawing"]
        minx, miny, maxx, maxy = d.bounds()
        tol = max(maxx - minx, maxy - miny) * 0.01
        local = [surveys.snap_to_vertex(d, float(x), float(y), tol) for x, y in local]
        world = [geo.to_bng(float(lon), float(lat)) for lon, lat in world]
        params = surveys.two_point(local, world)
        if p["purpose"] == "site":
            poly = site._validated(affine_transform(d.items[0].geom, params))
            a.set_site(poly, source=f"{p['filename']} (aligned with two points)")
        elif p["purpose"] == "model":
            a.add_model(p["mesh"], params, p["role"], p["filename"], p["original"])
        else:
            a.add_survey(d, params, p["kind"], p["consultant"], p["filename"], p["original"])
        State.pending.pop(req["pending"], None)
        import math
        out = summary()
        out["aligned"] = {"scale": round(math.hypot(params[0], params[2]), 6),
                          "turn": round(math.degrees(math.atan2(params[2], params[0])), 2)}
        self._send(200, out)

    # -------------------------------------------------------- 3D models and building outlines
    def _model_import(self):
        a = self._need()
        a.require_site()
        name = os.path.basename(unquote(self.headers.get("X-Filename", "model.dae")))
        role = self.headers.get("X-Role", "proposal")
        if role not in models3d.ROLES:
            raise ValueError(f"Unknown model role: {role}")
        body = self._body()
        mesh = models3d.read(body, name)
        if mesh.georef:
            a.add_model(mesh, None, role, name, body)
            return self._send(200, summary())
        self._send(200, self._pend(models3d.plan_drawing(mesh, name), "model", name, original=body, mesh=mesh,
                                   role=role))

    def _model_role(self):
        req = self._json()
        self._need().set_model_role(req.get("id", ""), req.get("role", ""))
        self._send(200, summary())

    def _model_remove(self):
        self._need().remove_model(self._json().get("id", ""))
        self._send(200, summary())

    def _style(self):
        self._need().set_outlines(self._json().get("outlines", ""))
        self._send(200, summary())

    def _survey_get(self, sid):
        rec = self._need().survey(sid)
        targets = [["base", "Base drawing (grey)"], ["hide", "Hide"]] + \
                  [[k, t.name] for k, t in THEMES.items() if k != "site"]
        self._send(200, {"id": rec["id"], "name": rec["name"], "consultant": rec["consultant"],
                         "layers": rec["layers"], "mapping": rec["mapping"], "targets": targets})

    def _survey_mapping(self):
        req = self._json()
        self._need().set_survey_mapping(req.get("id", ""), req.get("mapping") or {})
        self._send(200, summary())

    def _survey_remove(self):
        self._need().remove_survey(self._json().get("id", ""))
        self._send(200, summary())

    def _historic_import(self):
        name = os.path.basename(unquote(self.headers.get("X-Filename", "map")))
        world = unquote(self.headers.get("X-World", ""))
        title = unquote(self.headers.get("X-Title", "")).strip() or os.path.splitext(name)[0]
        credit = unquote(self.headers.get("X-Credit", "")).strip()
        self._need().import_historic(self._body(), world, title, credit, name)
        self._send(200, summary())

    def _historic_fetch(self):
        self._need().fetch_historic(self._json().get("series", ""))
        self._send(200, summary())

    def _settings(self):
        req = self._json()
        allowed = {k: v for k, v in req.items() if k in ("nls_licence", "maptiler_key")}
        historic.save_settings(allowed)
        self._send(200, summary())

    def _annotation_add(self):
        req = self._json()
        self._need().add_annotation(req.get("tool", ""), req.get("coordinates") or [], req.get("theme"),
                                    req.get("meaning"), req.get("text", ""))
        self._send(200, summary())

    def _annotation_remove(self):
        self._need().remove_annotation(self._json().get("id", ""))
        self._send(200, summary())

    def _study(self):
        self._need().set_study_distance(float(self._json().get("distance", 500)))
        self._send(200, summary())

    def _context(self):
        a = self._need()
        a.require_site()
        with State.lock:
            if State.job["running"]:
                raise appraisal.NotReady("Context is already being fetched.")
            State.job.update(running=True, message="Starting", error=None)
        threading.Thread(target=_refresh, daemon=True).start()
        self._send(202, summary())

    def _build(self, req):
        kind, frame = req.get("kind", "location"), req.get("frame", "full")
        if frame not in FRAMES:
            raise ValueError(f"Unknown Frame: {frame}")
        opts = {k: v for k, v in req.items() if k not in ("kind", "frame")}
        return diagrams.build(self._need(), kind, frame, **opts), opts

    def _diagram(self, q):
        d, _ = self._build({k: v[0] for k, v in q.items()})
        self._send(200, {"svg": d.svg, "notes": d.notes, "scale": d.scale, "kind": d.kind})

    def _export(self):
        d, opts = self._build(self._json())
        stem = diagrams.stem(d.kind, d.frame, d.scale, opts)  # "16:9" becomes "16x9": valid on Windows
        paths = export.export(d, self._need().exports_dir, stem)
        self._send(200, {"files": {k: str(v) for k, v in paths.items()}, "notes": d.notes, "state": summary()})

    def _wind(self):
        name = os.path.basename(self.headers.get("X-Filename", "wind.csv"))
        self._need().import_wind(self._body(), name)
        self._send(200, summary())

    def _terrain(self):
        name = os.path.basename(self.headers.get("X-Filename", "levels.asc"))
        self._need().import_terrain(self._body(), name)
        self._send(200, summary())

    def _animation(self):
        a = self._need()
        a.require_site()
        req = self._json()
        kind = req.pop("kind", "")
        if kind not in animate.KINDS:
            raise ValueError(f"Unknown Animation: {kind}")
        with State.lock:
            if State.anim["running"]:
                raise appraisal.NotReady("A video is already being made.")
            State.anim.update(running=True, message="Starting", error=None, file=None)
        threading.Thread(target=_animate, args=(kind, req), daemon=True).start()
        self._send(202, summary())

    def _buildings(self):
        """Study Area buildings as WGS84 GeoJSON with their heights, for checking and overriding on the map."""
        a = self._need()
        a.require_site()
        layers = a.layers("study")
        area = a.study_area
        picked = [(b, t, h) for b, t, h in zip(layers.buildings, layers.building_tags, a.heights())
                  if b.intersects(area)]
        geoms = geo.geom_from_bng(np.array([b for b, _, _ in picked], dtype=object)) if picked else []
        feats = [{"type": "Feature", "geometry": mapping(g),
                  "properties": {"id": t.get("_id", ""), "height": round(h.metres, 1), "source": h.source,
                                 "source_label": heights.SOURCES[h.source], "kind": t.get("building", "yes")}}
                 for g, (_, t, h) in zip(geoms, picked)]
        n_est = sum(1 for _, _, h in picked if h.estimated)
        self._send(200, {"type": "FeatureCollection", "features": feats, "estimated": n_est})

    def _height(self):
        req = self._json()
        h = req.get("height")
        self._need().set_height(str(req.get("id", "")), None if h in (None, "") else float(h))
        self._send(200, {"ok": True})

    def _open_exports(self):
        os.startfile(self._need().exports_dir)  # Windows: opens the folder in Explorer
        self._send(200, {"ok": True})


def main(open_browser=True, host=HOST, port=PORT):
    if not _is_loopback(host) and not auth.enabled():
        raise SystemExit("Add an account before opening the tool to other machines:\n"
                         "  python -m site_analysis add-user <name>")
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Site Analysis Tool {__version__} running at {url}  (Ctrl+C to stop)")
    try:
        if auth.enabled():
            print(f"Sign-in is on: {len(auth.users())} accounts.")
    except auth.AccountProblem as exc:
        print(exc)
    if not _is_loopback(host):
        print(f"Other machines on the network: http://{socket.gethostname()}:{port}/")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
