"""Camera access: list, open at full resolution, keep reading, and recover when it goes away."""
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from .errors import UserError

log = logging.getLogger(__name__)

RETRY_S = 2.0
STUCK_S = 6.0
PREVIEW_WIDTH = 1280
# Tried from largest to smallest the first time a camera is used. The best is then remembered.
SIZES = [(8000, 6000), (4656, 3496), (4208, 3120), (4000, 3000), (3840, 2880), (3840, 2160), (3264, 2448),
         (2592, 1944), (2560, 1440), (2304, 1536), (2048, 1536), (1920, 1080), (1600, 1200), (1280, 960),
         (1280, 720), (1024, 768), (800, 600), (640, 480)]


def list_cameras():
    """[{id, name, index}]. The id stays the same when the camera is plugged in again, where possible."""
    if sys.platform == "win32":
        from cv2_enumerate_cameras import enumerate_cameras
        found = [(c.name, c.path or "", c.index) for c in enumerate_cameras(cv2.CAP_DSHOW)]
    elif sys.platform == "darwin":
        out = subprocess.run(["system_profiler", "SPCameraDataType", "-json"], capture_output=True, timeout=15).stdout
        items = json.loads(out or b"{}").get("SPCameraDataType", [])
        # OpenCV numbers Mac cameras in the order of their unique IDs.
        items.sort(key=lambda c: c.get("spcamera_unique-id", ""))
        found = [(c.get("_name", "Camera"), c.get("spcamera_unique-id", ""), i) for i, c in enumerate(items)]
    else:
        found = []
        for node in sorted(Path("/sys/class/video4linux").glob("video*"), key=lambda p: int(p.name[5:])):
            try:
                if (node / "index").read_text().strip() != "0":
                    continue    # extra information channel of the same camera, not a picture
                found.append(((node / "name").read_text().strip(), str((node / "device").resolve()),
                              int(node.name[5:])))
            except OSError:
                continue
    return [{"id": f"{name}|{path}", "name": name or "Camera", "index": index} for name, path, index in found]


class CvSource:
    """A real camera through OpenCV."""

    def __init__(self, info, remembered=None):
        self.cap = self._open(info["index"])
        if not self.cap:
            raise OSError("camera did not open")
        self.first = None
        if not (remembered and self._try(*remembered)):
            self._largest()
        if self.first is None:
            self.release()
            raise OSError("camera opened but sent no picture")

    @staticmethod
    def _open(index):
        backends = {"win32": [cv2.CAP_DSHOW, cv2.CAP_MSMF], "darwin": [cv2.CAP_AVFOUNDATION]}.get(
            sys.platform, [cv2.CAP_V4L2])
        for backend in backends:
            cap = cv2.VideoCapture(index, backend)
            if cap.isOpened():
                return cap
            cap.release()
        return None

    def _try(self, w, h):
        """Ask for a size and check the real picture, because cameras report sizes they don't deliver."""
        # MJPG is what lets USB webcams send large pictures at a usable speed.
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
        for _ in range(5):
            ok, frame = self.cap.read()
            if ok and frame is not None:
                self.first = frame
                return frame.shape[1] == w and frame.shape[0] == h
        return False

    def _largest(self):
        best = None
        for w, h in SIZES:
            if best and best[0] * best[1] >= w * h:
                break
            exact = self._try(w, h)
            if self.first is not None:
                got = (self.first.shape[1], self.first.shape[0])
                if best is None or got[0] * got[1] > best[0] * best[1]:
                    best = got
            if exact:
                break
        if best and (self.first.shape[1], self.first.shape[0]) != best:
            self._try(*best)

    def read(self):
        ok, frame = self.cap.read()
        return frame if ok and frame is not None else None

    def release(self):
        self.cap.release()


class SimulatedCamera:
    """Stands in for hardware in tests and demos. `plugged` and `busy` imitate real problems."""

    def __init__(self, size=(1920, 1080), fps=15):
        self.size, self.fps = size, fps
        self.plugged, self.busy = True, False
        w, h = size
        rng = np.random.default_rng(7)
        wall = cv2.resize(rng.normal(168, 16, (h // 6, w // 6)).astype(np.float32), size, interpolation=cv2.INTER_CUBIC)
        wall = np.clip(wall + rng.normal(0, 6, (h, w)), 0, 255).astype(np.uint8)
        self.wall = cv2.merge([wall, wall, np.clip(wall.astype(int) + 6, 0, 255).astype(np.uint8)])
        xs = np.linspace(w * 0.15, w * 0.8, 60)
        ys = h * 0.3 + np.cumsum(rng.normal(h * 0.006, h * 0.012, 60))
        cv2.polylines(self.wall, [np.stack([xs, ys], 1).astype(np.int32)], False, (60, 62, 66), max(2, w // 600))
        self.count = 0

    def list(self):
        return [{"id": "simulated", "name": "Simulated camera", "index": 0}] if self.plugged else []

    def open(self, info, remembered=None):
        if not self.plugged or self.busy:
            raise OSError("simulated camera not available")
        return self

    def read(self):
        time.sleep(1 / self.fps)
        if not self.plugged:
            return None
        self.count += 1
        frame = self.wall.copy()
        cv2.putText(frame, f"SIMULATED {self.count}", (30, 70), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (20, 20, 20), 4)
        return frame

    def release(self):
        pass


class CameraManager:
    """Reads the chosen camera in the background. States: none, starting, live, lost."""

    def __init__(self, lister=list_cameras, opener=CvSource, chosen="", resolutions=None, on_resolution=None):
        self.lister, self.opener = lister, opener
        self.chosen = chosen
        self.resolutions = dict(resolutions or {})
        self.on_resolution = on_resolution or (lambda cam_id, size: None)
        self.cond = threading.Condition()
        self.generation = 0
        self.state, self.message = "starting", "Looking for the camera…"
        self.frame, self.sequence, self.last_frame_at = None, 0, 0.0
        self.active = None
        self.cameras = []
        self._preview = (-1, b"")
        self._preview_lock = threading.Lock()
        self.closed = False

    # ---------- control ----------
    def start(self):
        self._new_worker()
        threading.Thread(target=self._watch, daemon=True, name="camera-watch").start()

    def choose(self, cam_id):
        with self.cond:
            self.chosen = cam_id
        self._new_worker()

    def close(self):
        with self.cond:
            self.closed = True
            self.generation += 1
            self.cond.notify_all()

    def refresh(self):
        try:
            self.cameras = self.lister()
        except Exception:
            log.exception("could not list cameras")
            self.cameras = []
        return self.cameras

    def _new_worker(self):
        with self.cond:
            self.generation += 1
            generation = self.generation
            self.state, self.message, self.frame, self.active = "starting", "Starting the camera…", None, None
            self.last_frame_at = time.monotonic()
            self.cond.notify_all()
        threading.Thread(target=self._work, args=(generation,), daemon=True, name=f"camera-{generation}").start()

    def _set(self, generation, state, message, active=None):
        with self.cond:
            if generation != self.generation:
                return False
            self.state, self.message, self.active = state, message, active
            if state != "live":
                self.frame = None
            self.cond.notify_all()
            return True

    def _pick(self, cameras):
        """The chosen camera. Before anything is chosen: the last in the list, which on a laptop is
        usually the USB camera rather than the built-in one."""
        if self.chosen:
            exact = [c for c in cameras if c["id"] == self.chosen]
            # In another USB port the id can change, but the name does not.
            same_name = [c for c in cameras if c["name"] == self.chosen.split("|")[0]]
            return (exact or same_name or [None])[0]
        return cameras[-1] if cameras else None

    # ---------- background ----------
    def _work(self, generation):
        while generation == self.generation:
            info = self._pick(self.refresh())
            if info is None:
                if self.chosen and self.cameras:
                    message = (f"“{self.chosen.split('|')[0]}” is not connected. Plug it in, or choose another "
                               "camera from the list.")
                else:
                    message = "No camera found. Plug the camera into a USB port."
                if not self._set(generation, "none", message):
                    return
                self._pause(generation)
                continue
            remembered = self.resolutions.get(info["id"])
            if not remembered:
                self._set(generation, "starting", "Starting the camera. The first time takes a little longer.")
            source = None
            try:
                source = self.opener(info, remembered)
                self._read_until_lost(generation, source, info)
            except Exception as e:
                log.warning("camera %s: %r", info["name"], e)
                self._set(generation, "lost", f"“{info['name']}” does not respond. Close other programs that may be "
                          "using it (Camera, Zoom, Teams), and check that camera access is allowed. Trying again…")
            finally:
                if source is not None:
                    try:
                        source.release()
                    except Exception:
                        log.exception("camera release failed")
            self._pause(generation)

    def _pause(self, generation):
        with self.cond:
            self.cond.wait_for(lambda: generation != self.generation, RETRY_S)

    def _read_until_lost(self, generation, source, info):
        misses = 0
        while generation == self.generation:
            frame = source.read()
            if frame is None:
                misses += 1
                if misses >= 10:
                    self._set(generation, "lost", "The camera stopped sending pictures. Check the USB cable. "
                              "It continues by itself once the camera is back.")
                    return
                time.sleep(0.05)
                continue
            misses = 0
            size = (frame.shape[1], frame.shape[0])
            with self.cond:
                if generation != self.generation:
                    return
                self.frame, self.active = frame, info
                self.sequence += 1
                self.last_frame_at = time.monotonic()
                self.state, self.message = "live", ""
                self.cond.notify_all()
            if tuple(self.resolutions.get(info["id"], ())) != size:
                self.resolutions[info["id"]] = size
                self.on_resolution(info["id"], size)

    def _watch(self):
        """Notices a camera that hangs, or that was unplugged while the driver repeats old pictures."""
        missing = 0
        while not self.closed:
            time.sleep(1.5)
            with self.cond:
                live, active, age = self.state == "live", self.active, time.monotonic() - self.last_frame_at
            if not live:
                missing = 0
                continue
            # On a Mac, listing is slow and unplugging is already noticed while reading.
            if sys.platform != "darwin" or self.lister is not list_cameras:
                ids = [c["id"] for c in self.refresh()]
                missing = missing + 1 if active["id"] not in ids else 0
            if age > STUCK_S or missing >= 2:
                log.warning("camera restarted: last picture %.1f s ago, missing=%d", age, missing)
                missing = 0
                self._new_worker()

    # ---------- use ----------
    def status(self):
        with self.cond:
            size = None if self.frame is None else [self.frame.shape[1], self.frame.shape[0]]
            return {"state": self.state, "message": self.message, "size": size,
                    "active": self.active, "chosen": self.chosen}

    def capture(self, timeout=6.0):
        """A picture taken after this call. The first new one may have started before the click, so
        the second is used."""
        with self.cond:
            if self.state != "live":
                raise UserError(self.message or "The camera is not ready.", "camera")
            generation, target = self.generation, self.sequence + 2
            self.cond.wait_for(lambda: self.sequence >= target or self.state != "live"
                               or generation != self.generation, timeout)
            if self.state != "live" or generation != self.generation or self.sequence < target:
                raise UserError("The photo was NOT taken, because the camera stopped responding. "
                                "Check the USB cable.", "camera")
            return self.frame, self.active

    def wait_preview(self, after, timeout=2.0):
        """(sequence, small JPEG) of a picture newer than `after`, or None if there is none yet."""
        with self.cond:
            if not self.cond.wait_for(lambda: self.frame is not None and self.sequence > after, timeout):
                return None
            frame, sequence = self.frame, self.sequence
        with self._preview_lock:
            if self._preview[0] != sequence:
                h, w = frame.shape[:2]
                if w > PREVIEW_WIDTH:
                    frame = cv2.resize(frame, (PREVIEW_WIDTH, round(h * PREVIEW_WIDTH / w)),
                                       interpolation=cv2.INTER_AREA)
                self._preview = (sequence, cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 78])[1].tobytes())
            return self._preview


def ask_mac_permission():
    """macOS only shows its camera question when asked from the main thread, so ask once at start."""
    if sys.platform != "darwin":
        return
    cap = cv2.VideoCapture(0, cv2.CAP_AVFOUNDATION)
    cap.release()
    os.environ["OPENCV_AVFOUNDATION_SKIP_AUTH"] = "1"
