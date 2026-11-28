"""3D models from SketchUp and Revit: reading, clean faces, placing, shadows, Context replacement, and the outline
style (Fine or Bold) that every Diagram follows."""
import io
import json
import math
import re
import struct
import threading
import urllib.request
import zipfile

import numpy as np
import pytest
import shapely

from site_analysis import diagrams, geo, models3d, shadows, solar, surveys

BOX_F = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
         (3, 0, 4), (3, 4, 7)]


def box(x0, y0, w, d, h):
    V = [(x0, y0, 0), (x0 + w, y0, 0), (x0 + w, y0 + d, 0), (x0, y0 + d, 0),
         (x0, y0, h), (x0 + w, y0, h), (x0 + w, y0 + d, h), (x0, y0 + d, h)]
    return np.array(V, dtype=float), np.array(BOX_F)


def obj_text(*boxes):
    out, n = [], 0
    for k, (V, F) in enumerate(boxes):
        out.append(f"o Block{k}")
        out += [f"v {x} {y} {z}" for x, y, z in V]
        out += ["f " + " ".join(str(i + 1 + n) for i in f) for f in F]
        n += len(V)
    return "\n".join(out).encode()


def dae(V, F, meter=1.0, matrix="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"):
    pos = " ".join(f"{v:g}" for v in np.asarray(V).ravel())
    p = " ".join(str(i) for i in np.asarray(F).ravel())
    return f"""<?xml version="1.0"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
 <asset><unit meter="{meter}" name="unit"/><up_axis>Z_UP</up_axis></asset>
 <library_geometries><geometry id="g1"><mesh>
  <source id="g1-pos"><float_array id="g1-arr" count="{len(V) * 3}">{pos}</float_array>
   <technique_common><accessor source="#g1-arr" count="{len(V)}" stride="3"/></technique_common></source>
  <vertices id="g1-vtx"><input semantic="POSITION" source="#g1-pos"/></vertices>
  <triangles count="{len(F)}"><input semantic="VERTEX" source="#g1-vtx" offset="0"/><p>{p}</p></triangles>
 </mesh></geometry></library_geometries>
 <library_nodes><node id="comp"><instance_geometry url="#g1"/></node></library_nodes>
 <library_visual_scenes><visual_scene id="s"><node name="School"><matrix>{matrix}</matrix>
  <instance_node url="#comp"/></node></visual_scene></library_visual_scenes>
 <scene><instance_visual_scene url="#s"/></scene>
</COLLADA>""".encode()


def three_ds(V, F):
    def chunk(cid, body):
        return struct.pack("<HI", cid, 6 + len(body)) + body
    verts = chunk(0x4110, struct.pack("<H", len(V)) + np.asarray(V, "<f4").tobytes())
    faces = chunk(0x4120, struct.pack("<H", len(F)) + np.c_[F, np.zeros(len(F))].astype("<u2").tobytes())
    obj = chunk(0x4000, b"Block\0" + chunk(0x4100, verts + faces))
    return chunk(0x4D4D, chunk(0x3D3D, obj))


def test_coplanar_triangles_merge_into_clean_faces():
    V, F = box(0, 0, 10, 20, 6)
    faces = models3d.merge_faces(V, F, models3d.components(V, F))
    assert len(faces) == 6 and all(len(r[0]) == 4 for r, _, _ in faces)
    # a two-sided face (front and back triangles) is drawn once
    two = models3d.merge_faces(V, np.vstack([F, F[:, ::-1]]), models3d.components(V, np.vstack([F, F[:, ::-1]])))
    assert len(two) == 6


def test_separate_blocks_are_separate_pieces_for_their_outlines():
    a, fa = box(0, 0, 10, 10, 5)
    b, fb = box(40, 0, 10, 10, 8)
    V, F = np.vstack([a, b]), np.vstack([fa, fb + 8])
    assert len(np.unique(models3d.components(V, F))) == 2


def test_obj_3ds_and_stl_read_alike_and_guess_millimetres():
    V, F = box(0, 0, 30000, 20000, 9000)  # millimetres, as SketchUp exports with mm units
    for name, data in [("m.obj", obj_text((V, F))), ("m.3ds", three_ds(V, F))]:
        m = models3d.read(data, name)
        assert m.units == "mm" and not m.georef and len(m.F) == 12
    tri = V[F].astype("<f4")
    rec = b"".join(struct.pack("<3f", 0, 0, 0) + t.tobytes() + b"\0\0" for t in tri)
    stl = b"\0" * 80 + struct.pack("<I", len(tri)) + rec
    assert len(models3d.read(stl, "m.stl").F) == 12


def test_collada_follows_its_nodes_and_units():
    V, F = box(0, 0, 100, 200, 120)  # inches
    m = models3d.read(dae(V, F, meter=0.0254, matrix="1 0 0 10 0 1 0 20 0 0 1 0 0 0 0 1"), "school.dae")
    assert m.names == ["School"] and m.units == "m"
    assert np.allclose(m.V.min(axis=0), [10 * 0.0254, 20 * 0.0254, 0]) and math.isclose(m.V[:, 2].max(), 120 * 0.0254)


def test_kmz_places_itself_from_its_location(appr):
    c = appr.site.boundary.centroid
    lon, lat = geo.from_bng(c.x, c.y)
    V, F = box(0, 0, 20, 10, 6)
    kml = f"""<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><Model><altitudeMode>relativeToGround</altitudeMode>
      <Location><longitude>{lon}</longitude><latitude>{lat}</latitude><altitude>0</altitude></Location>
      <Orientation><heading>90</heading></Orientation><Link><href>models/school.dae</href></Link></Model></Placemark></kml>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("doc.kml", kml)
        z.writestr("models/school.dae", dae(V, F))
    m = models3d.read(buf.getvalue(), "school.kmz")
    assert m.georef and m.z_mode == "relative"
    lo, hi = m.V.min(axis=0), m.V.max(axis=0)
    assert abs(lo[0] - c.x) < 1 and abs(hi[1] - c.y) < 1          # turned 90° clockwise: x east became south
    rect = shapely.MultiPoint(m.V[:, :2]).minimum_rotated_rectangle
    sides = sorted(np.hypot(*np.diff(np.asarray(rect.exterior.coords)[:3], axis=0).T))
    assert np.allclose(sides, [10, 20], atol=0.02)
    # the long side runs along true north's south, which on the grid is turned by the convergence (~1.9° here)
    edges = np.diff(np.asarray(rect.exterior.coords), axis=0)
    dx, dy = edges[np.argmax(np.hypot(edges[:, 0], edges[:, 1]))]
    bearing = math.degrees(math.atan2(dx, dy)) % 180
    assert min(abs(bearing - 1.9), abs(bearing - 178.1)) < 0.3


def test_ifc_from_revit_is_read_with_its_map_conversion():
    ifcopenshell = pytest.importorskip("ifcopenshell")
    import ifcopenshell.api
    f = ifcopenshell.file(schema="IFC4")
    project = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject", name="Test")
    ifcopenshell.api.run("unit.assign_unit", f)
    ctx = ifcopenshell.api.run("context.add_context", f, context_type="Model")
    body = ifcopenshell.api.run("context.add_context", f, context_type="Model", context_identifier="Body",
                                target_view="MODEL_VIEW", parent=ctx)
    site_ = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    ifcopenshell.api.run("aggregate.assign_object", f, relating_object=project, products=[site_])
    wall = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name="Wall")
    ifcopenshell.api.run("spatial.assign_container", f, relating_structure=site_, products=[wall])
    ifcopenshell.api.run("geometry.edit_object_placement", f, product=wall)
    rep = ifcopenshell.api.run("geometry.add_wall_representation", f, context=body, length=10, height=3,
                               thickness=0.3)
    ifcopenshell.api.run("geometry.assign_representation", f, product=wall, representation=rep)
    crs = f.create_entity("IfcProjectedCRS", Name="EPSG:27700")
    f.create_entity("IfcMapConversion", SourceCRS=ctx, TargetCRS=crs, Eastings=264700.0, Northings=844500.0,
                    OrthogonalHeight=20.0, XAxisAbscissa=1.0, XAxisOrdinate=0.0, Scale=1.0)
    m = models3d.read(f.to_string().encode(), "school.ifc")
    assert m.georef and m.z_mode == "aod" and m.names == ["Wall"]
    assert np.allclose(m.V.min(axis=0), [264700, 844500, 20], atol=0.01)
    assert math.isclose(m.V[:, 0].max() - m.V[:, 0].min(), 10, abs_tol=0.01)


def test_sketchup_and_revit_files_say_how_to_export():
    with pytest.raises(models3d.ModelProblem, match="COLLADA"):
        models3d.read(b"\xff\xfe", "site.skp")
    with pytest.raises(models3d.ModelProblem, match="IFC"):
        models3d.read(b"x", "model.rvt")


def placed_proposal(appr, role="proposal", h=12.0):
    c = appr.site.boundary.centroid
    V, F = box(0, 0, 30000, 20000, h * 1000)  # millimetres, placed with two points
    mesh = models3d.read(obj_text((V, F)), "proposal.obj")
    params = surveys.two_point([(0, 0), (30000, 0)], [(c.x - 15, c.y - 10), (c.x + 15, c.y - 10)])
    return appr.add_model(mesh, params, role, "proposal.obj", b"")


def test_a_proposal_stands_on_the_site_and_casts_shadows(appr):
    rec = placed_proposal(appr)
    (m,) = appr.placed_models()
    assert m.rec["id"] == rec["id"] and math.isclose(m.V[:, 2].max(), 12.0, abs_tol=1e-6)
    assert abs(m.footprint.area - 600) < 2 and appr.site.boundary.contains(m.footprint.centroid)
    lon, lat = appr.lonlat()
    sun = solar.position(solar.uk_clock_to_utc(solar.study_date("0321"), 12), lat, lon)
    shade = shadows.cast([], [], sun, lon, lat, extra=appr.model_triangles())
    # a 12 m block at noon on the equinox throws a shadow about 12 / tan(elevation) long, to the north
    k = 1 / math.tan(math.radians(sun.elevation))
    assert shade.area > 600 + 30 * 12 * k * 0.9 and shade.centroid.y > m.footprint.centroid.y


def test_a_proposal_shows_in_3d_views_plans_and_the_source_line(appr):
    placed_proposal(appr)
    d = diagrams.build(appr, "massing", "full")
    assert "Proposal (imported model)" in d.svg and "proposal.obj" in d.svg and 'id="Buildings"' in d.svg
    s = diagrams.build(appr, "shadow", "full")
    assert 'id="Proposal"' in s.svg


def test_a_context_model_replaces_the_buildings_it_covers(appr):
    before = len(appr.layers("study").buildings)
    c = appr.site.boundary.centroid
    covered = [b for b in appr.layers("study").buildings
               if abs(b.representative_point().x - c.x) < 14 and abs(b.representative_point().y - c.y) < 9]
    placed_proposal(appr, role="context")
    assert len(appr.layers("study").buildings) == before - len(covered)
    assert len(appr.heights()) == len(appr.layers("study").buildings)


def test_bold_outlines_hold_every_building_and_fine_is_the_default(appr):
    assert appr.outlines.key == "fine"
    fine = diagrams.build(appr, "massing", "full").svg
    appr.set_outlines("bold")
    bold = diagrams.build(appr, "massing", "full").svg
    assert 'stroke-width="0.5"' in bold and 'stroke-width="0.5"' not in fine  # the Site's buildings, outlined
    plan = diagrams.build(appr, "shadow", "full").svg
    assert 'stroke-width="0.45"' in plan
    with pytest.raises(ValueError):
        appr.set_outlines("thick")


def test_server_places_a_local_model_with_two_points(appr):
    from http.server import ThreadingHTTPServer
    from site_analysis import server
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    server.State.appr = appr
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    c = appr.site.boundary.centroid
    try:
        V, F = box(0, 0, 30000, 20000, 9000)
        req = urllib.request.Request(base + "/api/model/import", data=three_ds(V, F),
                                     headers={"X-Site-Analysis": "1", "X-Filename": "site.3ds", "X-Role": "proposal"})
        res = json.loads(urllib.request.urlopen(req, timeout=20).read())
        assert res["needs_alignment"] and res["units"] == "mm" and "<svg" in res["svg"]
        world = [geo.from_bng(c.x, c.y), geo.from_bng(c.x + 30, c.y)]
        body = json.dumps({"pending": res["pending"], "local": [[10, -5], [29990, 3]],
                           "world": [list(w) for w in world]}).encode()
        req = urllib.request.Request(base + "/api/align", data=body,
                                     headers={"X-Site-Analysis": "1", "Content-Type": "application/json"})
        out = json.loads(urllib.request.urlopen(req, timeout=20).read())
        assert out["aligned"]["scale"] == 0.001 and abs(out["aligned"]["turn"]) < 0.01   # snapped to the corners
        assert [m["role"] for m in out["appraisal"]["models"]] == ["proposal"]
        (m,) = appr.placed_models()
        assert math.isclose(m.V[:, 2].max(), 9.0, abs_tol=1e-6)
        req = urllib.request.Request(base + "/api/style", data=json.dumps({"outlines": "bold"}).encode(),
                                     headers={"X-Site-Analysis": "1", "Content-Type": "application/json"})
        assert json.loads(urllib.request.urlopen(req, timeout=20).read())["appraisal"]["outlines"] == "bold"
    finally:
        httpd.shutdown()
        server.State.appr = None
