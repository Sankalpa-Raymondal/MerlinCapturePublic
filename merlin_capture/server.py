"""Local web server: serves the page and connects it to the camera, the clock and the save folder."""
import json
import logging
import os
import string
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image

from . import __version__, naming
from .errors import UserError
from .storage import PhotoStore, check_folder, make_record

log = logging.getLogger(__name__)
STATIC = Path(__file__).with_name("static")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}


def default_folder():
    pictures = Path.home() / "Pictures"
    return str((pictures if pictures.is_dir() else Path.home()) / "Merlin Photos")


class App:
    def __init__(self, settings, camera, clock):
        self.settings, self.camera, self.clock = settings, camera, clock
        self.capture_lock = threading.Lock()
        self.store_lock = threading.Lock()
        self._store = None

    def store(self):
        folder = self.settings.get("save_folder")
        if not folder:
            raise UserError("Choose a save folder.", "folder")
        with self.store_lock:
            if self._store is None or str(self._store.folder) != folder:
                self._store = PhotoStore(folder)
            return self._store

    def start(self):
        self.camera.start()
        self.clock.start()
        threading.Thread(target=self._retry_csv, daemon=True, name="csv").start()

    def _retry_csv(self):
        while True:
            time.sleep(5)
            store = self._store
            if store and store.csv_pending:
                try:
                    store.sync()
                except UserError:
                    pass

    # ---------- what the page can ask for ----------
    def state(self):
        return {"version": __version__, "settings": self.settings.snapshot(), "default_folder": default_folder(),
                "cameras": self.camera.cameras, **self.status()}

    def status(self):
        now, _, _ = self.clock.now()
        store = self._store
        return {"camera": self.camera.status(), "clock": {**self.clock.status(), "now": now.strftime("%H:%M:%S"),
                "date": now.strftime("%d %b %Y")}, "csv_pending": bool(store and store.csv_pending),
                "platform": sys.platform}

    def choose_folder(self, body):
        folder = check_folder(body.get("path", ""), bool(body.get("create")))
        self.settings.update(save_folder=str(folder))
        return {"save_folder": str(folder)}

    def choose_camera(self, body):
        cam_id = body.get("id")
        if cam_id not in [c["id"] for c in self.camera.refresh()]:
            raise UserError("That camera is no longer connected.", "camera")
        self.settings.update(camera_id=cam_id)
        self.camera.choose(cam_id)
        return {}

    def save_settings(self, body):
        self.settings.update_from_page(body)
        return {}

    def capture(self, body):
        with self.capture_lock:
            self.settings.update_from_page(body)
            s = self.settings.snapshot()
            store = self.store()
            check_folder(s["save_folder"])
            location = naming.known_spelling(s["location"], [l["name"] for l in s["locations"]])
            naming.location_slug(location)
            cm = naming.distance_to_cm(s["distance"], s["unit"])
            gps = naming.parse_gps(s["gps"])
            when, verified, correction = self.clock.now()
            frame, info = self.camera.capture()
            image = Image.fromarray(frame[:, :, ::-1].copy())
            record = make_record(location, cm, when, verified, correction, gps, info["name"], image.size, s["notes"])
            name = store.save(image, record, when, cm, gps)
            self.settings.update(location=location)
            self.settings.remember_location(location, s["gps"])
            return {"photo": {"filename": name, **record}, "csv_pending": store.csv_pending,
                    "location": location, "locations": self.settings.get("locations")}

    def photos(self, offset, limit):
        photos = self.store().list()
        return {"total": len(photos), "photos": photos[offset:offset + limit]}

    def delete(self, body):
        self.store().delete(body.get("name"))
        return {}

    def folders(self, path):
        """Subfolders, for the Browse window."""
        if not path:
            home = Path.home()
            places = [p for p in (home, home / "Desktop", home / "Documents", home / "Pictures") if p.is_dir()]
            if sys.platform == "win32":
                places += [Path(f"{d}:\\") for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
            else:
                roots = Path("/Volumes") if sys.platform == "darwin" else Path("/media") / home.name
                places += sorted(p for p in roots.iterdir() if p.is_dir()) if roots.is_dir() else []
            return {"path": "", "parent": None, "folders": [
                {"name": "Home" if p == home else (p.name or str(p)), "path": str(p)} for p in places]}
        here = Path(path)
        try:
            subs = sorted((e for e in os.scandir(here) if not e.name.startswith((".", "$", "_deleted")) and e.is_dir()),
                          key=lambda e: e.name.lower())
        except OSError:
            raise UserError("That folder cannot be opened.", "folder") from None
        return {"path": str(here), "parent": "" if here.parent == here else str(here.parent),
                "folders": [{"name": e.name, "path": e.path} for e in subs]}

    def new_folder(self, body):
        name = str(body.get("name", "")).strip()
        if not name or name in (".", "..") or any(c in name for c in '<>:"/\\|?*') or name.endswith("."):
            raise UserError("Use a simple folder name without special characters.", "folder")
        parent = Path(str(body.get("parent", "")))
        if not parent.is_absolute():
            raise UserError("Open a folder first, then create the new one inside it.", "folder")
        return {"path": str(check_folder(parent / name, create=True))}

    def check(self):
        """Setup check: each item says whether it is fine and, if not, how to fix it."""
        items = []
        cam = self.camera.status()
        if cam["state"] == "live":
            items.append(("Camera", "ok", f"{cam['active']['name']} at {cam['size'][0]} × {cam['size'][1]}."))
        else:
            items.append(("Camera", "wait" if cam["state"] == "starting" else "bad", cam["message"]))
        if cam["state"] == "live":
            items.append(("Camera access", "ok", "Allowed."))
        else:
            where = {"win32": "Settings > Privacy & security > Camera. Turn on “Camera access” and “Let desktop apps "
                              "access your camera”.",
                     "darwin": "System Settings > Privacy & Security > Camera. Turn on Terminal, then start this app "
                               "again."}.get(sys.platform, "Your user may need to be in the “video” group. See SETUP.")
            items.append(("Camera access", "wait" if cam["state"] == "starting" else "unknown",
                          f"If the camera is plugged in but not working, open {where}"))
        try:
            folder = check_folder(self.settings.get("save_folder"))
            items.append(("Save folder", "ok", f"Photos can be saved in {folder}."))
        except UserError as e:
            items.append(("Save folder", "bad", str(e)))
        c = self.clock.status()
        if not c["checked"]:
            items.append(("Clock", "wait", "Comparing with internet time…"))
        elif c["wrong"]:
            items.append(("Clock", "bad", f"The laptop's clock is off by {abs(c['offset_s']):g} seconds. Photos get "
                          "the correct time, but the clock should be fixed. Select the clock at the top for steps."))
        elif c["verified"]:
            items.append(("Clock", "ok", "The laptop's clock is correct."))
        else:
            items.append(("Clock", "unknown", "No internet, so the clock cannot be checked. You can still take photos. "
                          "Their time is marked as not verified."))
        return {"items": [dict(zip(("name", "status", "text"), i)) for i in items]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MerlinCapture"

    @property
    def app(self):
        return self.server.app

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    def _send(self, status, body, kind, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status=200):
        self._send(status, json.dumps(data).encode(), "application/json")

    def _local(self):
        """Only this app's own page may talk to the server, not other websites open in the browser."""
        port = self.server.server_address[1]
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in allowed and (not origin or urlparse(origin).netloc in allowed)

    def _run(self, work):
        try:
            if not self._local():
                return self._json({"error": "Not allowed."}, 403)
            work()
        except UserError as e:
            self._json({"error": str(e), "code": e.code}, 400)
        except (BrokenPipeError, ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            log.exception("%s %s", self.command, self.path)
            try:
                self._json({"error": "Something went wrong. If it happens again, restart the app.",
                            "code": "internal"}, 500)
            except OSError:
                self.close_connection = True

    def do_GET(self):
        self._run(self._get)

    def do_POST(self):
        self._run(self._post)

    def _get(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        app = self.app
        if url.path == "/api/ping":
            self._json({"app": "MerlinCapture", "version": __version__})
        elif url.path == "/api/state":
            self._json(app.state())
        elif url.path == "/api/status":
            self._json(app.status())
        elif url.path == "/api/cameras":
            self._json({"cameras": app.camera.refresh()})
        elif url.path == "/api/check":
            self._json(app.check())
        elif url.path == "/api/folders":
            self._json(app.folders(q.get("path", "")))
        elif url.path == "/api/photos":
            self._json(app.photos(int(q.get("offset", 0)), int(q.get("limit", 60))))
        elif url.path == "/thumb":
            self._send(200, app.store().thumbnail(q.get("name")), "image/jpeg")
        elif url.path == "/photo":
            self._send(200, app.store().path_of(q.get("name")).read_bytes(), "image/jpeg")
        elif url.path == "/stream":
            self._stream()
        else:
            name = "index.html" if url.path == "/" else url.path.lstrip("/")
            path = STATIC / name
            if "/" in name or "\\" in name or not path.is_file():
                return self._json({"error": "Not found."}, 404)
            self._send(200, path.read_bytes(), TYPES.get(path.suffix, "application/octet-stream"), "no-cache")

    def _post(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 100_000:
            self.close_connection = True
            return self._json({"error": "Too large."}, 413)
        raw = self.rfile.read(length)
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self._json({"error": "Not allowed."}, 403)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self._json({"error": "Bad request."}, 400)
        app = self.app
        routes = {"/api/capture": app.capture, "/api/settings": app.save_settings, "/api/folder": app.choose_folder,
                  "/api/new-folder": app.new_folder, "/api/camera": app.choose_camera, "/api/delete": app.delete,
                  "/api/clock": lambda _: app.clock.check()}
        if self.path not in routes:
            return self._json({"error": "Not found."}, 404)
        self._json(routes[self.path](body))

    def _stream(self):
        """Live view as a stream of JPEGs, which every browser can show in a plain <img>."""
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.connection.settimeout(10)
        after = -1
        while not self.app.camera.closed:
            preview = self.app.camera.wait_preview(after)
            if preview is None:
                continue
            after, jpeg = preview
            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpeg))
            self.wfile.write(jpeg + b"\r\n")
            time.sleep(0.05)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let two copies of the app share one port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, port, app):
        self.app = app
        super().__init__(("127.0.0.1", port), Handler)
