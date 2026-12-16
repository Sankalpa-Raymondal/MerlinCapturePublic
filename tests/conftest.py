import http.client
import json
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

from merlin_capture.camera import CameraManager, SimulatedCamera
from merlin_capture.clock import Clock
from merlin_capture.server import App, Server
from merlin_capture.settings import Settings


def wait_for(condition, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


class Client:
    def __init__(self, port):
        self.port = port

    def raw(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        data = None if body is None else json.dumps(body)
        c.request(method, path, data, {"Content-Type": "application/json", **(headers or {})})
        r = c.getresponse()
        out = r.status, r.read()
        c.close()
        return out

    def get(self, path):
        status, data = self.raw("GET", path)
        return status, json.loads(data)

    def post(self, url, /, **body):
        status, data = self.raw("POST", url, body)
        return status, json.loads(data)


class Running:
    """The whole app with a simulated camera and a clock that is 0.1 s off."""

    def __init__(self, home, query=lambda: (0.1, "test")):
        self.sim = SimulatedCamera(size=(1280, 960), fps=40)
        self.settings = Settings(home)
        self.camera = CameraManager(self.sim.list, self.sim.open, chosen=self.settings.get("camera_id"))
        self.clock = Clock(query)
        self.app = App(self.settings, self.camera, self.clock)
        self.server = Server(0, self.app)
        self.clock.check()
        self.camera.start()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.client = Client(self.server.server_address[1])
        assert wait_for(lambda: self.camera.status()["state"] == "live")

    def stop(self):
        self.camera.close()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def running(tmp_path):
    made = []

    def make(**kw):
        r = Running(tmp_path / "home", **kw)
        made.append(r)
        return r
    yield make
    for r in made:
        r.stop()


@pytest.fixture
def photos_dir(tmp_path):
    d = tmp_path / "My photos"
    d.mkdir()
    return d
