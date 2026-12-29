import pytest

from producer.state import ActionError, Store


def make(tmp_path):
    return Store(tmp_path / "state.json")


def create(store, **extra):
    store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths", **extra})
    return next(reversed(store.widgets))


def test_counter_add_set_and_undo(tmp_path):
    store = make(tmp_path)
    wid = create(store)
    store.apply({"type": "counter.add", "id": wid, "delta": 1})
    store.apply({"type": "counter.add", "id": wid, "delta": 1})
    assert store.widgets[wid]["items"][0]["value"] == 2
    store.apply({"type": "counter.set", "id": wid, "value": 10})
    store.restore(store.pop_undo()["widgets"])
    assert store.widgets[wid]["items"][0]["value"] == 2
    store.apply({"type": "widget.remove", "id": wid})
    assert not store.widgets
    store.restore(store.pop_undo()["widgets"])
    assert store.widgets[wid]["items"][0]["value"] == 2


def test_multi_part_counter_and_unique_ids(tmp_path):
    store = make(tmp_path)
    first = create(store, items=["W", "L"])
    second = create(store)
    assert first != second
    store.apply({"type": "counter.add", "id": first, "item": 1, "delta": 1})
    assert [i["value"] for i in store.widgets[first]["items"]] == [0, 1]


def test_state_survives_restart(tmp_path):
    store = make(tmp_path)
    wid = create(store)
    store.apply({"type": "counter.add", "id": wid, "delta": 3})
    assert make(tmp_path).widgets[wid]["items"][0]["value"] == 3


def test_hidden_widgets_are_not_sent_to_overlay(tmp_path):
    store = make(tmp_path)
    wid = create(store)
    store.apply({"type": "widget.update", "id": wid, "visible": False})
    assert store.overlay_view()["widgets"] == []
    assert len(store.panel_view()["widgets"]) == 1


@pytest.mark.parametrize(
    "action",
    [
        {"type": "nope"},
        {"type": "undo"},
        {"type": "widget.create", "kind": "counter", "title": "  "},
        {"type": "widget.create", "kind": "counter", "title": "x", "slot": "middle"},
        {"type": "counter.add", "id": "missing"},
        "not a dict",
    ],
)
def test_bad_requests_are_refused(tmp_path, action):
    store = make(tmp_path)
    with pytest.raises(ActionError):
        store.apply(action)
    assert not store.widgets


def test_bad_counter_part_is_refused_without_change(tmp_path):
    store = make(tmp_path)
    wid = create(store)
    with pytest.raises(ActionError):
        store.apply({"type": "counter.add", "id": wid, "item": 5})
    with pytest.raises(ActionError):
        store.apply({"type": "counter.set", "id": wid, "value": "lots"})
    assert store.widgets[wid]["items"][0]["value"] == 0
