import pytest
from fastapi.testclient import TestClient

from app import main
from tests.conftest import make_settings

PASSWORD = "correct-horse-battery"
IP = "http://192.168.1.10:8000"


def remote(ip="192.168.1.50", base=IP):
    return TestClient(main.app, base_url=base, client=(ip, 1234), follow_redirects=False)


@pytest.fixture
def network(monkeypatch):
    monkeypatch.setattr(main, "settings", make_settings(network_password=PASSWORD))


def login(c, password=PASSWORD):
    return c.post("/login", data={"password": password})


@pytest.mark.parametrize("password", ["", "short"])
def test_network_is_off_without_a_good_password(monkeypatch, password):
    s = make_settings(network_password=password)
    monkeypatch.setattr(main, "settings", s)
    assert s.bind_host == "127.0.0.1"
    assert remote(base="http://localhost:8000").get("/api/health").status_code == 403
    assert remote().get("/api/health").status_code == 400


def test_this_mac_needs_no_login(network):
    assert TestClient(main.app).get("/api/tasks").status_code == 200


def test_other_devices_must_log_in(network):
    c = remote()
    for path in ("/api/health", "/api/tasks", "/api/refs?platform=ios"):
        assert c.get(path).status_code == 401
    for path in ("/", "/docs", "/openapi.json", "/index.html"):
        r = c.get(path)
        assert r.status_code == 303 and r.headers["location"] == "/login"
    assert c.post("/api/chat", json={"question": "x"}).status_code == 401
    assert c.post("/api/chat/stream", json={"question": "x"}).status_code == 401
    assert login(c, "wrong").status_code == 401
    assert c.get("/api/tasks").status_code == 401
    r = login(c)
    assert r.status_code == 303 and "HttpOnly" in r.headers["set-cookie"] and "samesite=strict" in r.headers["set-cookie"].lower()
    assert c.get("/api/tasks").status_code == 200
    assert c.get("/api/tasks", headers={"Origin": IP}).status_code == 200
    # Another device does not share the login, and a made-up cookie does not work.
    assert remote("192.168.1.51").get("/api/tasks").status_code == 401
    assert remote().get("/api/tasks", headers={"Cookie": "agent_session=x"}).status_code == 401


def test_local_name_works_and_other_names_do_not(network):
    c = remote(base="http://fa060565.local:8000")
    login(c)
    assert c.get("/api/tasks").status_code == 200
    assert c.get("/api/tasks", headers={"Host": "evil.example"}).status_code == 400
    assert c.get("/api/tasks", headers={"Origin": "https://evil.example"}).status_code == 403


def test_forwarded_header_does_not_make_a_device_local(network):
    assert remote().get("/api/tasks", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 401


def test_repeated_wrong_passwords_lock_the_device(network):
    c = remote("192.168.1.77")
    assert [login(c, "nope").status_code for _ in range(5)] == [401] * 5
    assert login(c).status_code == 429
    assert login(remote("192.168.1.78")).status_code == 303


def test_other_devices_cannot_open_files_on_this_mac(network, monkeypatch):
    monkeypatch.setattr(main, "open_in_editor", lambda *a: pytest.fail("must not open"))
    c = remote("192.168.1.60")
    login(c)
    r = c.post("/api/open", json={"platform": "ios", "path": "Sources/Auth/LoginService.swift"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "local_only"


@pytest.mark.parametrize("host", [
    "192.168.1.10:8000/login?x=", "192.168.1.10/login#", "fa060565.local/login?", "192.168.1.10\\login", "a@192.168.1.10", "",
])
def test_crafted_host_header_does_not_bypass_login(network, host):
    r = remote().get("/api/tasks", headers={"Host": host})
    assert r.status_code == 400 and "tasks" not in r.text


def test_browser_protections_are_sent(network):
    headers = remote().get("/login").headers
    assert "default-src 'self'" in headers["content-security-policy"] and headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "same-origin"  # no-referrer breaks the login form


def test_pages_are_not_reused_after_an_update(client):
    assert client.get("/login").headers["cache-control"] == "no-store"
    from app.config import FRONTEND_DIST
    if (FRONTEND_DIST / "index.html").is_file():
        assert client.get("/").headers["cache-control"] == "no-cache"
