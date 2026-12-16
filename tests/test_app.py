"""The whole app over HTTP, with a simulated camera."""
import csv
import io
import threading

import numpy as np
from conftest import wait_for
from PIL import Image

from merlin_capture.camera import CameraManager, CvSource, SimulatedCamera

DETAILS = {"distance": "45", "unit": "cm", "location": "Blk 123 Tampines", "gps": "1.3413, 103.9638", "notes": "test"}


def set_up(r, folder):
    assert r.client.post("/api/folder", path=str(folder))[0] == 200


def test_take_review_and_delete(running, photos_dir):
    r = running()
    set_up(r, photos_dir)
    status, data = r.client.post("/api/capture", **DETAILS)
    assert status == 200, data
    name = data["photo"]["filename"]
    assert name.startswith("Blk-123-Tampines_") and name.endswith("_45cm_001.jpg")
    with Image.open(photos_dir / name) as im:
        assert im.size == (1280, 960)         # full camera size, not the live view's
    _, listing = r.client.get("/api/photos")
    assert listing["total"] == 1 and listing["photos"][0]["time_verified"] == "yes"
    status, thumb = r.client.raw("GET", f"/thumb?name={name}")
    assert status == 200 and max(Image.open(io.BytesIO(thumb)).size) == 480
    assert r.client.raw("GET", f"/photo?name={name}")[1] == (photos_dir / name).read_bytes()
    assert r.client.post("/api/delete", name=name)[0] == 200
    assert (photos_dir / "_deleted" / name).exists() and r.client.get("/api/photos")[1]["total"] == 0


def test_everything_typed_is_remembered_after_restart(running, photos_dir):
    r = running()
    set_up(r, photos_dir)
    r.client.post("/api/camera", id="simulated")
    wait_for(lambda: r.camera.status()["state"] == "live")
    assert r.client.post("/api/capture", **DETAILS)[0] == 200
    r.client.post("/api/settings", notes="typed but no photo yet")
    s = running().client.get("/api/state")[1]["settings"]
    assert {k: s[k] for k in DETAILS} == {**DETAILS, "notes": "typed but no photo yet"}
    assert s["save_folder"] == str(photos_dir) and s["camera_id"] == "simulated"
    assert s["locations"] == [{"name": "Blk 123 Tampines", "gps": "1.3413, 103.9638"}]


def test_missing_details_stop_the_photo(running, photos_dir):
    r = running()
    assert r.client.post("/api/capture", **DETAILS)[1]["code"] == "folder"
    set_up(r, photos_dir)
    for change, code in (({"distance": ""}, "distance"), ({"location": " "}, "location"), ({"gps": "here"}, "gps")):
        status, data = r.client.post("/api/capture", **{**DETAILS, **change})
        assert status == 400 and data["code"] == code
    assert not list(photos_dir.glob("*.jpg"))


def test_many_photos_at_once(running, photos_dir):
    r = running()
    set_up(r, photos_dir)
    results = []
    threads = [threading.Thread(target=lambda: results.append(r.client.post("/api/capture", **DETAILS)))
               for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert [s for s, _ in results] == [200] * 12
    assert len(list(photos_dir.glob("*.jpg"))) == 12
    with open(photos_dir / "photos.csv", encoding="utf-8-sig") as f:
        assert len(list(csv.DictReader(f))) == 12


def test_unplugged_camera_gives_a_message_and_recovers(running, photos_dir):
    r = running()
    set_up(r, photos_dir)
    r.sim.plugged = False
    assert wait_for(lambda: r.camera.status()["state"] != "live")
    status, data = r.client.post("/api/capture", **DETAILS)
    assert status == 400 and data["code"] == "camera" and not list(photos_dir.glob("*.jpg"))
    assert wait_for(lambda: "No camera found" in r.camera.status()["message"])
    r.sim.plugged = True
    assert wait_for(lambda: r.camera.status()["state"] == "live")
    assert r.client.post("/api/capture", **DETAILS)[0] == 200


def test_camera_used_by_another_program(running):
    r = running()
    r.sim.busy = True
    r.camera.choose("simulated")
    assert wait_for(lambda: "Close other programs" in r.camera.status()["message"])
    r.sim.busy = False
    assert wait_for(lambda: r.camera.status()["state"] == "live")


def test_hanging_camera_is_restarted(monkeypatch):
    monkeypatch.setattr("merlin_capture.camera.STUCK_S", 0.5)
    sim, release, opened = SimulatedCamera((320, 240), 40), threading.Event(), []

    class Hangs:
        def read(self):
            if len(opened) == 1 and sim.count > 5:
                release.wait(20)
            return sim.read()

        def release(self):
            pass

    def opener(info, remembered):
        opened.append(1)
        return Hangs()
    m = CameraManager(sim.list, opener)
    m.start()
    assert wait_for(lambda: len(opened) == 2 and m.status()["state"] == "live")
    release.set()
    m.close()


def test_photo_shows_the_moment_after_the_click(running):
    r = running()
    before = r.camera.sequence
    r.camera.capture()
    assert r.camera.sequence >= before + 2


def test_largest_real_size_is_used():
    """A camera that claims any size but really sends at most 1920x1080."""
    class Cap:
        real = {(1920, 1080), (1280, 720), (640, 480)}
        asked, now = [640, 480], (640, 480)

        def set(self, prop, value):
            if prop in (3, 4):
                self.asked[prop - 3] = int(value)
                self.now = tuple(self.asked) if tuple(self.asked) in self.real else (640, 480)

        def read(self):
            return True, np.zeros((self.now[1], self.now[0], 3), np.uint8)

        def release(self):
            pass
    original = CvSource._open
    CvSource._open = staticmethod(lambda index: Cap())
    try:
        assert CvSource({"index": 0}).read().shape == (1080, 1920, 3)
        assert CvSource({"index": 0}, (1280, 720)).read().shape == (720, 1280, 3)
        assert CvSource({"index": 0}, (4000, 3000)).read().shape == (1080, 1920, 3)   # remembered size is gone
    finally:
        CvSource._open = original


def test_live_view(running):
    r = running()
    sequence, jpeg = r.camera.wait_preview(-1)
    assert Image.open(io.BytesIO(jpeg)).size == (1280, 960)


def test_wrong_clock_is_corrected_in_the_photo(running, photos_dir):
    r = running(query=lambda: (7200.0, "test"))
    set_up(r, photos_dir)
    photo = r.client.post("/api/capture", **DETAILS)[1]["photo"]
    assert photo["clock_correction_s"] == "7200.0" and photo["time_verified"] == "yes"
    assert "off by 7200" in str(r.client.get("/api/check")[1])


def test_offline_photo_is_marked_unverified(running, photos_dir):
    r = running(query=lambda: None)
    set_up(r, photos_dir)
    assert r.client.post("/api/capture", **DETAILS)[1]["photo"]["time_verified"] == "no"


def test_folder_window(running, photos_dir):
    r = running()
    status, data = r.client.post("/api/new-folder", parent=str(photos_dir), name="Blk 5")
    assert status == 200 and (photos_dir / "Blk 5").is_dir()
    listing = r.client.get("/api/folders?path=" + str(photos_dir).replace(" ", "%20"))[1]
    assert [f["name"] for f in listing["folders"]] == ["Blk 5"] and listing["parent"] == str(photos_dir.parent)
    assert r.client.post("/api/new-folder", parent=str(photos_dir), name="../x")[0] == 400
    assert r.client.get("/api/folders")[1]["folders"]


def test_removed_save_folder_gives_a_message(running, photos_dir):
    r = running()
    set_up(r, photos_dir)
    photos_dir.rmdir()
    status, data = r.client.post("/api/capture", **DETAILS)
    assert status == 400 and "does not exist" in data["error"]


def test_other_websites_cannot_use_the_app(running):
    c = running().client
    assert c.raw("GET", "/api/state", headers={"Host": "evil.example"})[0] == 403
    assert c.raw("POST", "/api/delete", {"name": "x"}, {"Origin": "https://evil.example"})[0] == 403
    assert c.raw("POST", "/api/delete", {"name": "x"}, {"Content-Type": "text/plain"})[0] == 403
    assert c.raw("GET", "/..%2fserver.py")[0] == 404 and c.raw("GET", "/../server.py")[0] == 404
