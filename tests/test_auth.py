"""Sign-in (ADR 0003): without accounts the tool answers only to this PC; with one, nothing is reachable until
someone signs in."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from site_analysis import appraisal, auth, cli, server

PASSWORD = "correct horse battery"


@pytest.fixture
def base_url():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    server.State.appr = None
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    server.State.appr = None


def call(url, data=None, headers=None, method=None):
    """Returns (status, headers, body); the body as JSON when it is JSON."""
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            status, hdrs, raw = r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        status, hdrs, raw = e.code, e.headers, e.read()
    body = json.loads(raw) if "json" in (hdrs.get("Content-Type") or "") else raw
    return status, hdrs, body


APP = {"X-Site-Analysis": "1"}


def sign_in(base_url, name="anna", password=PASSWORD):
    status, hdrs, body = call(base_url + "/api/login", {"name": name, "password": password}, APP)
    assert status == 200, body
    cookie = hdrs["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Secure" not in cookie  # plain http here
    return {"Cookie": cookie.split(";")[0]}


def test_passwords_are_kept_only_as_hashes():
    assert auth.add_user("Anna", PASSWORD) is True
    stored = auth.USERS_FILE.read_text(encoding="utf-8")
    assert PASSWORD not in stored and "scrypt$" in stored
    assert auth.users() == ["anna"]  # names are not case-sensitive
    assert auth.check_password(PASSWORD, json.loads(stored)["users"]["anna"]["hash"])
    assert not auth.check_password("wrong password", json.loads(stored)["users"]["anna"]["hash"])
    assert auth.add_user("ANNA", PASSWORD + "!") is False  # a new password for the same account
    with pytest.raises(auth.AccountProblem, match="at least 10"):
        auth.add_user("ben", "short")
    with pytest.raises(auth.AccountProblem, match="letters, digits"):
        auth.add_user("ben smith", PASSWORD)


def test_without_accounts_it_answers_only_to_this_pc(base_url):
    assert not auth.enabled()
    status, _, body = call(base_url + "/api/state")
    assert status == 200 and body["user"] is None and body["accounts"] is False
    port = base_url.rsplit(":", 1)[1]
    status, _, _ = call(base_url + "/api/state", headers={"Host": f"evil.example:{port}"})  # DNS rebinding
    assert status == 403
    status, _, _ = call(base_url + "/api/state", headers={"X-Forwarded-For": "203.0.113.9"})  # through a tunnel
    assert status == 403


def test_with_an_account_nothing_is_reachable_until_signed_in(base_url, tmp_path):
    auth.add_user("anna", PASSWORD)
    status, hdrs, page = call(base_url + "/")
    assert status == 200 and b"Sign in" in page and b'id="panel"' not in page
    status, _, body = call(base_url + "/api/state")
    assert status == 401 and body["signin"] is True
    status, _, _ = call(base_url + "/api/appraisal", {"action": "new", "folder": str(tmp_path / "x")}, APP)
    assert status == 401 and not (tmp_path / "x").exists()
    status, _, _ = call(base_url + "/ui/style.css")
    assert status == 200  # the page's own styles load on the sign-in page

    status, _, body = call(base_url + "/api/login", {"name": "anna", "password": "not the password"}, APP)
    assert status == 401 and "don't match" in body["error"]

    me = sign_in(base_url, "Anna")
    status, _, body = call(base_url + "/api/state", headers=me)
    assert status == 200 and body["user"] == "anna" and body["accounts"] is True
    status, _, page = call(base_url + "/", headers=me)
    assert b'id="panel"' in page
    status, _, body = call(base_url + "/api/appraisal", {"action": "new", "name": "T", "folder": str(tmp_path / "A")},
                           {**APP, **me})
    assert status == 200 and body["appraisal"]["name"] == "T"

    status, hdrs, _ = call(base_url + "/api/logout", {}, {**APP, **me})
    assert status == 200 and "Max-Age=0" in hdrs["Set-Cookie"]
    status, _, _ = call(base_url + "/api/state", headers=me)
    assert status == 401


def test_with_an_account_it_can_be_reached_by_name_and_only_its_own_page_may_post(base_url):
    auth.add_user("anna", PASSWORD)
    me = sign_in(base_url)
    host = {"Host": "hm-pc123:8765"}
    status, _, body = call(base_url + "/api/state", headers={**me, **host})
    assert status == 200 and body["user"] == "anna"
    status, _, _ = call(base_url + "/api/study", {"distance": 300}, {**APP, **me, **host, "Origin": "http://evil.example"})
    assert status == 403
    status, _, body = call(base_url + "/api/study", {"distance": 300}, {**APP, **me, **host, "Origin": "http://hm-pc123:8765"})
    assert status == 400 and "Appraisal" in body["error"]  # let through: refused only because none is open


def test_too_many_wrong_passwords_lock_the_name_for_a_while():
    auth.add_user("anna", PASSWORD)
    for i in range(auth.MAX_FAILURES):
        with pytest.raises(auth.SignInRefused, match="don't match"):
            auth.sign_in("anna", f"wrong {i}", now=1000 + i)
    with pytest.raises(auth.SignInRefused, match="Too many"):
        auth.sign_in("anna", PASSWORD, now=1010)
    assert auth.who(auth.sign_in("anna", PASSWORD, now=1000 + auth.LOCK_SECONDS + 10),
                    now=1000 + auth.LOCK_SECONDS + 11) == "anna"


def test_sessions_end_when_they_expire_or_the_account_changes():
    auth.add_user("anna", PASSWORD)
    t = auth.sign_in("anna", PASSWORD, now=0)
    assert auth.who(t, now=10) == "anna"
    assert auth.who(t, now=auth.SESSION_SECONDS + 1) is None
    t = auth.sign_in("anna", PASSWORD)
    auth.add_user("anna", PASSWORD + " new")  # a new password signs that person out everywhere
    assert auth.who(t) is None
    t = auth.sign_in("anna", PASSWORD + " new")
    auth.add_user("ben", PASSWORD)
    auth.remove_user("anna")
    assert auth.who(t) is None and auth.users() == ["ben"]


def test_a_damaged_accounts_file_keeps_sign_in_on():
    auth.add_user("anna", PASSWORD)
    t = auth.sign_in("anna", PASSWORD)
    auth.USERS_FILE.write_text("{not json", encoding="utf-8")
    assert auth.enabled() and auth.who(t) is None
    with pytest.raises(auth.AccountProblem, match="can't be read"):
        auth.sign_in("anna", PASSWORD)


def test_exported_files_can_be_downloaded_but_nothing_else(base_url, tmp_path):
    a = appraisal.Appraisal.create(tmp_path / "A", "A")
    (a.exports_dir / "location_full.pdf").write_bytes(b"%PDF-1.7 test")
    server.State.appr = a
    status, hdrs, body = call(base_url + "/api/download?name=location_full.pdf")
    assert status == 200 and body == b"%PDF-1.7 test" and "attachment" in hdrs["Content-Disposition"]
    for name in ("..%2Fappraisal.json", "appraisal.json", "missing.pdf", "..%5C..%5Cappraisal.json"):
        status, _, _ = call(base_url + f"/api/download?name={name}")
        assert status == 404, name


def test_the_tool_wont_open_to_other_machines_without_an_account():
    with pytest.raises(SystemExit, match="add-user"):
        server.main(open_browser=False, host="0.0.0.0", port=0)


def test_accounts_are_managed_from_the_command_line(monkeypatch, capsys):
    assert cli.main(["users"]) == 0 and "No accounts" in capsys.readouterr().out
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": PASSWORD)
    assert cli.main(["add-user", "Anna"]) == 0
    out = capsys.readouterr().out
    assert "Added anna" in out and "Sign-in is now on" in out
    assert cli.main(["users"]) == 0 and capsys.readouterr().out.strip() == "anna"
    answers = iter([PASSWORD, "something else"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    assert cli.main(["add-user", "ben"]) == 1 and "don't match" in capsys.readouterr().err
    assert cli.main(["remove-user", "anna"]) == 0 and "answers only to this PC" in capsys.readouterr().out
    assert cli.main(["remove-user", "anna"]) == 1
