"""Takes one photo through a running app (started with --simulated-camera) and checks the result.

    python packaging/smoke_test.py [port]
"""
import json
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

base = f"http://127.0.0.1:{sys.argv[1] if len(sys.argv) > 1 else 8765}"


def call(path, body=None):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(),
                               {"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=15) as f:
        return json.load(f)


for _ in range(120):
    try:
        if call("/api/status")["camera"]["state"] == "live":
            break
    except OSError:
        pass
    time.sleep(1)
else:
    sys.exit("The app did not start.")
folder = Path(tempfile.mkdtemp(prefix="merlin test "))
call("/api/folder", {"path": str(folder)})
name = call("/api/capture", {"distance": "45", "unit": "cm", "location": "Smoke Test", "gps": "", "notes": ""})["photo"]["filename"]
assert (folder / name).stat().st_size > 50_000 and name in (folder / "photos.csv").read_text(encoding="utf-8-sig")
assert b"Take photo" in urllib.request.urlopen(base + "/", timeout=15).read()
print("OK", name, call("/api/state")["clock"])
