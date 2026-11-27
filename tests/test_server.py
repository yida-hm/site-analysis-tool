"""The local web app: only its own page may change things, and user mistakes come back as plain messages."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from site_analysis import server


@pytest.fixture
def base_url():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    server.State.appr = None
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def call(url, data=None, headers=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


OK = {"X-Site-Analysis": "1"}


def test_state_is_readable(base_url):
    status, body = call(base_url + "/api/state")
    assert status == 200 and body["appraisal"] is None and "full" in body["frames"]


def test_posts_without_the_app_header_are_refused(base_url, tmp_path):
    status, _ = call(base_url + "/api/appraisal", {"action": "new", "folder": str(tmp_path / "x")})
    assert status == 403
    assert not (tmp_path / "x").exists()


def test_posts_from_another_website_are_refused(base_url, tmp_path):
    status, _ = call(base_url + "/api/appraisal", {"action": "new", "folder": str(tmp_path / "x")},
                     {**OK, "Origin": "https://example.com"})
    assert status == 403


def test_create_then_mistakes_read_as_plain_messages(base_url, tmp_path):
    status, body = call(base_url + "/api/appraisal", {"action": "new", "name": "Test", "folder": str(tmp_path / "A")}, OK)
    assert status == 200 and body["appraisal"]["name"] == "Test"
    status, body = call(base_url + "/api/context/refresh", {}, OK)
    assert status == 400 and "Draw or import the Site first" in body["error"]
    status, body = call(base_url + "/api/appraisal", {"action": "new", "folder": "  "}, OK)
    assert status == 400 and "Choose a folder" in body["error"]


def test_static_files_cannot_escape_the_ui_folder(base_url):
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(base_url + "/ui/../server.py", timeout=10)
    assert exc.value.code == 404
