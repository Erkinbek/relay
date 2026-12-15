import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

from split_test import report  # noqa: E402


def test_pass_when_both_complete():
    r = report(3, {1, 2, 3}, {1, 2, 3}, {1, 2, 3})
    assert r["verdict"] == "pass" and r["bot_replies_seen"] == 3


def test_poller_loss_means_stealing():
    r = report(4, {1, 3}, {1, 2, 3, 4}, set())
    assert r["verdict"] == "steals_updates" and r["polled_missing"] == [2, 4]


def test_hub_gap_is_incomplete():
    r = report(2, {1, 2}, {1}, set())
    assert r["verdict"] == "hub_incomplete" and r["hub_in_missing"] == [2]


def test_no_data_is_not_pass():
    assert report(0, set(), set(), set())["verdict"] == "no_data"


def test_poller_survives_failed_reply():
    import threading
    import urllib.error

    from split_test import poll

    stop = threading.Event()
    polled = set()
    calls = {"getUpdates": 0}

    def fake_api(token, method, **params):
        if method == "deleteWebhook":
            raise OSError("network blip")
        if method == "sendMessage":
            raise urllib.error.URLError("429 too many requests")
        calls["getUpdates"] += 1
        if calls["getUpdates"] == 1:
            return {"result": [
                {"update_id": 1, "message": {"text": "1", "chat": {"id": 9}}},
                {"update_id": 2, "message": {"text": "2", "chat": {"id": 9}}},
            ]}
        stop.set()
        return {"result": []}

    poll("t", polled, stop, api=fake_api)
    assert polled == {1, 2}
