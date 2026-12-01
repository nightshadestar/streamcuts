"""Regression test for channel handoff and durable VOD deduplication."""
import time

from fastapi.testclient import TestClient

from sharkyclips import channels
from sharkyclips.web import stream


def eventually(check):
    for _ in range(100):
        if value := check():
            return value
        time.sleep(0.05)
    raise AssertionError("Channel poll or queue did not finish")


def test_channel_vod_is_queued_once_after_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_HOME", str(tmp_path))
    monkeypatch.setattr(stream, "ROOT", tmp_path)
    monkeypatch.setattr(channels, "disk_ok", lambda *_: (True, 1, 0))

    started = time.time() + 1
    old = {"vod_id": "101", "state": "ready", "started_at": started - 3600, "title": "Старый эфир",
           "url": "https://www.twitch.tv/videos/101", "duration": 600}
    new = {"vod_id": "102", "state": "ready", "started_at": started, "title": "Новый эфир",
           "url": "https://www.twitch.tv/videos/102", "duration": 600}

    class Twitch:
        vods = [old]

        def lookup(self, handle):
            return {"handle": handle, "name": handle, "url": f"https://www.twitch.tv/{handle}"}

        def listing(self, _channel):
            return {"vods": list(self.vods), "live": False, "full": False}

    twitch = Twitch()
    monkeypatch.setitem(channels.SOURCES, "twitch", twitch)
    processed = []

    def process(params, _folder, _job_id, _stage):
        processed.append(params["vod"])
        return {"title": params["title"]}

    monkeypatch.setattr(stream, "process", process)
    route = "/api/stream"
    with TestClient(stream.app, base_url="http://localhost") as client:
        template = {"background": str(tmp_path), "top": 54, "caption_y": 62, "style": "karaoke"}
        assert client.put(route + "/template", json=template).status_code == 200
        added = client.post(route + "/channels", json={"source": "example", "platform": "twitch"})
        assert added.status_code == 200, added.text
        check = route + "/channels/" + added.json()["id"] + "/check"
        eventually(lambda: channels.load()["vods"].get("twitch:101", {}).get("status") == "baseline")
        assert not processed

        twitch.vods.append(new)
        assert client.post(check).status_code == 200
        eventually(lambda: channels.load()["vods"].get("twitch:102", {}).get("status") == "done")
        assert processed == ["twitch:102"]
        assert client.post(check).status_code == 200
        eventually(lambda: client.get(route).json()["channels"][0]["next_check"] > time.time())

    with TestClient(stream.app, base_url="http://localhost") as client:
        state = client.get(route).json()
        assert {k: state["template"][k] for k in template} == template
        assert len(state["jobs"]) == 1
        assert client.post(check).status_code == 200
        eventually(lambda: client.get(route).json()["channels"][0]["next_check"] > time.time())
        duplicate = client.post(route + "/jobs", json={"kind": "url", "source": new["url"] + "?t=1m"})
        assert duplicate.json()["id"] == state["jobs"][0]["id"]
        assert processed == ["twitch:102"]
