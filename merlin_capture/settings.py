"""Remembers what was typed last. Kept outside the app folder, so updating the app keeps it."""
import json
import os
import sys
import threading
import time
from pathlib import Path

DEFAULTS = {
    "save_folder": "", "location": "", "gps": "", "distance": "", "unit": "cm", "notes": "",
    "camera_id": "", "locations": [], "resolutions": {}, "setup_done": False,
}
# What the page may change directly.
EDITABLE = {"location": str, "gps": str, "distance": str, "unit": str, "notes": str, "setup_done": bool}


def app_home():
    if os.environ.get("MERLIN_CAPTURE_HOME"):
        return Path(os.environ["MERLIN_CAPTURE_HOME"])
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "MerlinCapture"


class Settings:
    def __init__(self, home):
        self.path = Path(home) / "settings.json"
        self.lock = threading.RLock()
        self.data = json.loads(json.dumps(DEFAULTS))
        self._load()

    def _load(self):
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("not an object")
        except FileNotFoundError:
            return
        except (ValueError, OSError):
            # Damaged file: keep a copy and start fresh, rather than refuse to open.
            try:
                self.path.replace(self.path.with_name(f"settings-damaged-{int(time.time())}.json"))
            except OSError:
                pass
            return
        for key, default in DEFAULTS.items():
            if isinstance(loaded.get(key), type(default)):
                self.data[key] = loaded[key]
        self.data["locations"] = [l for l in self.data["locations"]
                                  if isinstance(l, dict) and isinstance(l.get("name"), str)]

    def get(self, key):
        with self.lock:
            return self.data[key]

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.data))

    def update(self, **changes):
        with self.lock:
            self.data.update(changes)
            self._save()

    def update_from_page(self, changes):
        self.update(**{k: v for k, v in changes.items() if k in EDITABLE and isinstance(v, EDITABLE[k])})

    def remember_location(self, name, gps):
        """Most recent first. GPS belongs to the location, so it is kept with it."""
        with self.lock:
            others = [l for l in self.data["locations"] if l["name"] != name]
            self.data["locations"] = [{"name": name, "gps": gps}, *others][:200]
            self._save()

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
