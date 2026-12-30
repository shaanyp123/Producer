import pytest

from producer.state import ActionError, Store, timer_elapsed


def test_call_option_trade_percent_dollars_and_record():
    s = Store()
    s.apply({"type": "trade.open", "ticker": "nvda", "kind": "call", "entry": 2.10, "strike": 450, "expiry": "1/17", "quantity": 1})
    t = s.find("", "trades")
    assert t["trades"][0]["label"] == "NVDA 450C 1/17" and t["trades"][0]["pct"] is None
    assert s.apply({"type": "trade.close", "ticker": "NVDA", "exit": 3.40}) == "Closed NVDA 450C 1/17 at 3.4 (+61.9%)"
    assert t["trades"][0]["pnl"] == 130.0 and (t["wins"], t["losses"]) == (1, 0)
    assert t["show_dollars"] is False  # percent only unless asked


def test_put_stock_and_short_trades():
    s = Store()
    s.apply({"type": "trade.open", "ticker": "SPY", "kind": "put", "entry": 4, "strike": 500, "exit": 3})
    s.apply({"type": "trade.open", "ticker": "TSLA", "kind": "stock", "side": "short", "entry": 200, "quantity": 10})
    s.apply({"type": "trade.close", "ticker": "TSLA", "exit": 180})
    t = s.find("", "trades")
    put, short = t["trades"]
    assert put["pct"] == -25.0 and put["pnl"] == -100.0
    assert short["label"] == "TSLA short" and short["pct"] == 10.0 and short["pnl"] == 200.0
    assert (t["wins"], t["losses"]) == (1, 1)
    s.apply({"type": "trade.remove", "ticker": "SPY"})
    assert (t["wins"], t["losses"]) == (1, 0)


def test_closing_picks_latest_open_trade_and_refuses_when_none():
    s = Store()
    s.apply({"type": "trade.open", "ticker": "AAPL", "kind": "stock", "entry": 100, "exit": 110})
    s.apply({"type": "trade.open", "ticker": "AAPL", "kind": "stock", "entry": 120})
    s.apply({"type": "trade.close", "ticker": "AAPL", "exit": 114})
    assert [t["pct"] for t in s.find("", "trades")["trades"]] == [10.0, -5.0]
    with pytest.raises(ActionError):
        s.apply({"type": "trade.close", "ticker": "AAPL", "exit": 1})
    with pytest.raises(ActionError):
        s.apply({"type": "trade.open", "ticker": "X", "kind": "stock", "entry": 0})


def test_timer_pause_resume_and_add():
    s = Store()
    s.apply({"type": "widget.create", "kind": "timer", "title": "Break", "mode": "down", "seconds": 300})
    w = s.find("break")
    assert w["running"] and timer_elapsed(w) < 1
    s.apply({"type": "timer.control", "id": "", "op": "pause"})
    assert not w["running"]
    with pytest.raises(ActionError):
        s.apply({"type": "timer.control", "id": "break", "op": "pause"})
    w = s.find("break")  # a refused action puts back an earlier copy
    s.apply({"type": "timer.control", "id": "break", "op": "add", "seconds": 60})
    assert w["duration"] == 360
    s.apply({"type": "timer.control", "id": "break", "op": "start"})
    assert w["running"]
    with pytest.raises(ActionError):
        s.apply({"type": "widget.create", "kind": "timer", "title": "Bad", "mode": "down", "seconds": 0})
    s.apply({"type": "widget.create", "kind": "timer", "title": "Live", "mode": "up"})


def test_poll_goal_note():
    s = Store()
    s.apply({"type": "widget.create", "kind": "poll", "title": "Next game?", "options": ["Dota", "Chess"]})
    s.apply({"type": "poll.vote", "id": "", "item": "dota", "votes": 2})
    s.apply({"type": "poll.vote", "id": "", "item": 1})
    assert [o["votes"] for o in s.find("", "poll")["options"]] == [2, 1]
    s.apply({"type": "poll.open", "id": "", "open": False})
    with pytest.raises(ActionError):
        s.apply({"type": "widget.create", "kind": "poll", "title": "One?", "options": ["Only"]})

    s.apply({"type": "widget.create", "kind": "goal", "title": "Subs", "target": 100, "current": 40, "unit": "subs"})
    s.apply({"type": "goal.add", "id": "subs", "delta": 5})
    assert s.find("subs")["current"] == 45
    s.apply({"type": "goal.set", "id": "subs", "target": 200})
    assert s.find("subs")["target"] == 200

    s.apply({"type": "widget.create", "kind": "note", "title": "Note", "text": "Back at 9"})
    s.apply({"type": "widget.update", "id": "note", "text": "Back at 10"})
    assert s.find("note")["text"] == "Back at 10"


def test_find_is_forgiving_about_names():
    s = Store()
    s.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
    s.apply({"type": "widget.create", "kind": "counter", "title": "Record", "items": ["W", "L"]})
    assert s.find("death")["id"] == "deaths"
    assert s.find("DEATHS")["id"] == "deaths"
    s.apply({"type": "counter.add", "id": "record", "item": "wins", "delta": 1})
    s.apply({"type": "counter.add", "id": "record", "item": "L", "delta": 2})
    assert [i["value"] for i in s.find("record")["items"]] == [1, 2]
    with pytest.raises(ActionError):
        s.find("kills")


def test_nonsense_values_are_refused():
    s = Store()
    for action in (
        {"type": "trade.open", "ticker": "A", "kind": "stock", "entry": "lots"},
        {"type": "trade.open", "ticker": "A", "kind": "future", "entry": 1},
        {"type": "widget.create", "kind": "goal", "title": "G", "target": float("nan")},
        {"type": "widget.create", "kind": "trades", "title": "T"},
        {"type": "widget.create", "kind": "note", "title": "N", "text": ""},
        {"type": "counter.add", "id": ["x"]},
    ):
        with pytest.raises(ActionError):
            s.apply(action)
    assert not s.widgets


def test_editing_widgets_by_hand():
    s = Store()
    s.apply({"type": "widget.create", "kind": "counter", "title": "Record", "items": ["W", "L"]})
    s.apply({"type": "widget.edit", "id": "record", "title": "Tonight", "items": [{"label": "Wins", "value": 4}, {"label": "Losses", "value": 2}, {"label": "Draws", "value": "1"}]})
    w = s.find("tonight")
    assert [(i["label"], i["value"]) for i in w["items"]] == [("Wins", 4), ("Losses", 2), ("Draws", 1)]
    s.apply({"type": "widget.create", "kind": "poll", "title": "Next?", "options": ["Dota", "Chess"]})
    s.apply({"type": "widget.edit", "id": "next", "options": [{"label": "Dota 2", "votes": 7}, {"label": "Chess", "votes": 3}]})
    assert s.find("next")["options"][0] == {"label": "Dota 2", "votes": 7}
    with pytest.raises(ActionError):
        s.apply({"type": "widget.edit", "id": "next", "options": [{"label": "Only", "votes": 1}]})
    s.apply({"type": "widget.create", "kind": "goal", "title": "Subs", "target": 100})
    s.apply({"type": "widget.edit", "id": "subs", "current": 64, "target": 150, "unit": "subs"})
    assert (s.find("subs")["current"], s.find("subs")["target"]) == (64, 150)
    s.apply({"type": "widget.create", "kind": "timer", "title": "Break", "mode": "down", "seconds": 300})
    s.apply({"type": "widget.edit", "id": "break", "seconds": 600})
    assert s.find("break")["duration"] == 600
    s.apply({"type": "trade.open", "ticker": "NVDA", "kind": "call", "entry": 2.10, "exit": 3.40})
    t = s.find("", "trades")
    s.apply({"type": "trade.edit", "trade": t["trades"][0]["id"], "entry": 2.00, "exit": None, "quantity": 3})
    assert t["trades"][0]["pct"] is None and t["trades"][0]["quantity"] == 3 and t["wins"] == 0
    s.apply({"type": "trade.edit", "trade": t["trades"][0]["id"], "exit": 3})
    assert t["trades"][0]["pct"] == 50.0 and t["trades"][0]["pnl"] == 300.0


def test_exact_placement_uses_the_overlays_measurements():
    import json
    s = Store()
    s.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
    with pytest.raises(ActionError):
        s.apply({"type": "widget.update", "id": "deaths", "place_left": 0})          # not measured yet
    for junk in ("nope", '{"type":"rects","rects":{"deaths":["a",1,2,3]}}', '{"type":"rects","rects":{"ghost":[1,2,3,4]}}',
                 '{"type":"widget.remove","id":"deaths"}', '{"type":"rects","rects":{"deaths":[1,2,3,99999]}}'):
        s.measure(junk)
    assert s.find("deaths") and s.on_screen("deaths") is None                        # a page can only report numbers
    s.measure(json.dumps({"type": "rects", "rects": {"deaths": [32, 126, 240, 110]}}))
    assert s.on_screen("deaths") == {"left": 32, "top": 126, "width": 240, "height": 110}
    did = s.apply({"type": "widget.update", "id": "deaths", "place_left": 0, "place_top": 0})
    w = s.find("deaths")
    assert (w["dx"], w["dy"]) == (-32, -126) and "0 from the left, 0 from the top" in did
    s.apply({"type": "widget.update", "id": "deaths", "place_left": 1920 - 240})       # flush right, straight after
    assert w["dx"] == 1680 - 32 and s.on_screen("deaths")["left"] == 1680 and w["placed_at"] > 0


def test_resizing_and_same_spot():
    import json
    s = Store()
    s.apply({"type": "widget.create", "kind": "counter", "title": "Deaths", "slot": "bottom-left"})
    s.measure(json.dumps({"type": "rects", "rects": {"deaths": [32, 900, 200, 100]}}))
    # "make it as wide as my face cam (400) and put it on top of it", in one go
    s.apply({"type": "widget.update", "id": "deaths", "set_width": 400, "place_left": 0, "place_top": 780})
    w = s.find("deaths")
    assert w["scale"] == 2.0 and s.on_screen("deaths") == {"left": 0, "top": 780, "width": 400, "height": 200}
    s.measure(json.dumps({"type": "rects", "rects": {"deaths": [0, 780, 400, 200]}}))
    s.apply({"type": "widget.update", "id": "deaths", "size_percent": 100})
    assert w["scale"] == 1.0 and s.on_screen("deaths")["width"] == 200
    with pytest.raises(ActionError, match="already in the bottom left"):
        s.apply({"type": "widget.update", "id": "deaths", "slot": "bottom-left"})
    w = s.find("deaths")
    assert s.on_screen("deaths")                                   # still measured, so it can be placed exactly next
    s.apply({"type": "widget.update", "id": "deaths", "size_percent": 99999})
    assert w["scale"] == 5.0
