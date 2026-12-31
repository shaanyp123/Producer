import logging
import socket

from producer import diagnostics, logs


def test_secrets_and_your_user_name_never_reach_the_log(tmp_path, monkeypatch):
    key = "sk-ant-api03-" + "Z" * 40
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    monkeypatch.setenv("OBS_WEBSOCKET_PASSWORD", "hunter2-password")
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "abc123")           # too short to be a real one: left alone, not a false alarm
    monkeypatch.setenv("PRODUCER_PORT", "4747-not-secret")
    # Something shaped like a Discord bot token, put together here so no token-shaped text sits in this file.
    made_up_token = ".".join(("MTIz" + "NDU2" * 5, "GaBcDe", "abcdefghijklmnopqrstuvwxyz012"))
    text = logs.scrub(
        f"key={key} pass=hunter2-password port=4747-not-secret other sk-ant-xyz987654321 "
        f"token {made_up_token} "
        r"file C:\Users\Shaan\Producer\data\x.json Authorization: Bearer abc.def"
    )
    assert key not in text and "hunter2" not in text and "sk-ant-xyz" not in text and "NDU2NDU2" not in text
    assert "Shaan" not in text and r"C:\Users\you\Producer" in text and "Bearer abc" not in text
    assert "4747-not-secret" in text                              # ordinary settings are kept

    path = logs.start(tmp_path / "logs")
    try:
        logging.getLogger("producer.test").warning("opening with %s", key)
        try:
            raise RuntimeError(f"bad password hunter2-password")
        except RuntimeError:
            logging.getLogger("producer.test").warning("it failed", exc_info=True)
        for handler in logging.getLogger().handlers:
            handler.flush()
        written = path.read_text(encoding="utf-8")
        assert "opening with [ANTHROPIC_API_KEY hidden]" in written and "RuntimeError" in written
        assert key not in written and "hunter2" not in written
        assert logs.tail(path)[-1].startswith("RuntimeError") and logs.tail(None) == []
    finally:
        for handler in [h for h in logging.getLogger().handlers if getattr(h, "baseFilename", "").startswith(str(tmp_path))]:
            logging.getLogger().removeHandler(handler)
            handler.close()


def test_a_second_copy_notices_the_first():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert logs.already_running(port)
    assert not logs.already_running(port)


def test_the_report_holds_what_helps_and_nothing_private(tmp_path, monkeypatch):
    from test_server import client
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-" + "Q" * 40)
    c = client(tmp_path)
    c.post("/api/option", json={"name": "notes", "value": "My friend Dave lives at 12 Private Road"})
    c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "Deaths"})
    text = c.post("/api/diagnostics", json={}).json()["text"]
    assert "PRODUCER DIAGNOSTICS" in text and "python:" in text and "Added counter “Deaths”" in text
    assert "by_kind: {'counter': 1}" in text and "connected: False" in text
    assert "Private Road" not in text and "QQQQ" not in text       # your notes and your key are not in it
    people = {"people": [{"id": "1", "name": "Dave", "discord_name": "davey123"}], "bots": ["Soundboard"], "on": True}
    report = diagnostics.report({"discord": people, "log": []}, ["2026-12-31 WARNING a line"])
    assert "people_in_call: 1" in report and "Dave" not in report and "davey123" not in report and "a line" in report
