from fastapi.testclient import TestClient

from producer.server import create_app
from producer.state import Store

PORT = 4747
BASE = f"http://127.0.0.1:{PORT}"


def client(tmp_path):
    return TestClient(create_app(Store(tmp_path / "s.json"), PORT), base_url=BASE)


def test_panel_action_reaches_overlay(tmp_path):
    c = client(tmp_path)
    with c.websocket_connect("/ws/overlay", headers={"Host": f"127.0.0.1:{PORT}"}) as overlay:
        assert overlay.receive_json()["widgets"] == []
        r = c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "Deaths"})
        assert r.status_code == 200
        widgets = overlay.receive_json()["widgets"]
        assert widgets[0]["title"] == "Deaths"
        c.post("/api/action", json={"type": "counter.add", "id": widgets[0]["id"], "delta": 1})
        assert overlay.receive_json()["widgets"][0]["items"][0]["value"] == 1


def test_overlay_never_gets_the_log(tmp_path):
    c = client(tmp_path)
    c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "Deaths"})
    with c.websocket_connect("/ws/overlay", headers={"Host": f"127.0.0.1:{PORT}"}) as overlay:
        assert set(overlay.receive_json()) == {"type", "widgets"}


def test_other_websites_cannot_send_commands(tmp_path):
    c = client(tmp_path)
    action = {"type": "widget.create", "kind": "counter", "title": "Deaths"}
    assert c.post("/api/action", json=action, headers={"Origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/action", json=action, headers={"Host": "evil.example"}).status_code == 403
    assert c.post("/api/action", json=action, headers={"Origin": BASE}).status_code == 200


def test_bad_request_gets_a_plain_message(tmp_path):
    r = client(tmp_path).post("/api/action", json={"type": "undo"})
    assert r.status_code == 400 and r.json()["error"] == "Nothing to undo."


def test_other_websites_cannot_open_live_connections(tmp_path):
    import pytest
    from starlette.websockets import WebSocketDisconnect

    c = client(tmp_path)
    for headers in ({"Host": "evil.example"}, {"Host": f"127.0.0.1:{PORT}", "Origin": "https://evil.example"}):
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/panel", headers=headers) as ws:
                ws.receive_json()
