"""Build dist/MerlinCaptureV<major version>.zip. Works on any system; needs internet.

    pip install -r requirements-dev.txt
    python packaging/build.py

Windows gets its own copy of Python and every library inside the zip, so nothing is installed there.
"""
import hashlib
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
BUILD, DIST = ROOT / "build", ROOT / "dist"
PYTHON = "3.13.13"
PYTHON_SHA256 = "8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55"
VERSION = re.search(r'__version__ = "(.+?)"', (ROOT / "merlin_capture/__init__.py").read_text())[1]
PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><style>
body{{font:17px/1.55 system-ui,"Segoe UI",sans-serif;color:#14181d;max-width:46em;margin:32px auto;padding:0 20px}}
li{{margin:8px 0}}code{{background:#eceff1;padding:1px 5px;border-radius:4px;overflow-wrap:anywhere}}
h2{{margin-top:2em;border-bottom:2px solid #aeb6bf}}table{{border-collapse:collapse}}
td,th{{border:1px solid #aeb6bf;padding:6px 10px;text-align:left;vertical-align:top}}</style></head><body>{body}</body></html>"""


def windows_python(target):
    cached = BUILD / f"python-{PYTHON}-embed-amd64.zip"
    if not cached.exists():
        urllib.request.urlretrieve(f"https://www.python.org/ftp/python/{PYTHON}/{cached.name}", cached)
    if hashlib.sha256(cached.read_bytes()).hexdigest() != PYTHON_SHA256:
        cached.unlink()
        sys.exit("The Python download does not match its expected checksum.")
    with zipfile.ZipFile(cached) as z:
        z.extractall(target)
    # Tells this Python where its libraries and the app are, relative to itself.
    tag = "".join(PYTHON.split(".")[:2])
    (target / f"python{tag}._pth").write_text(f"python{tag}.zip\n.\nlib\n..\\app\n")
    wheels = BUILD / "wheels"
    shutil.rmtree(wheels, ignore_errors=True)
    # pip would judge "sys_platform" by the computer building the zip, so that condition is removed.
    needed = [l.split(";")[0].strip() for l in (ROOT / "requirements.txt").read_text().splitlines()
              if l.strip() and not l.startswith("#")]
    subprocess.run([sys.executable, "-m", "pip", "download", "--quiet", "--no-deps", "--only-binary=:all:",
                    "--platform", "win_amd64", "--python-version", PYTHON.rsplit(".", 1)[0], "-d", wheels, *needed],
                   check=True)
    for wheel in wheels.glob("*.whl"):
        with zipfile.ZipFile(wheel) as z:
            z.extractall(target / "lib")


def main():
    BUILD.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    top = BUILD / "MerlinCapture"
    shutil.rmtree(top, ignore_errors=True)
    shutil.copytree(ROOT / "merlin_capture", top / "app/merlin_capture",
                    ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    shutil.copy(ROOT / "requirements.txt", top / "app")
    windows_python(top / "windows")
    bat = (ROOT / "packaging/Start on Windows.bat").read_text()
    (top / "Start on Windows.bat").write_bytes(bat.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii"))
    unix = (ROOT / "packaging/Start on Mac.command").read_text().replace("\r\n", "\n").encode()
    (top / "Start on Mac.command").write_bytes(unix)
    (top / "Start on Linux.sh").write_bytes(unix)
    for name, title in (("SETUP", "Set up Merlin Capture"), ("README", "Using Merlin Capture")):
        text = (ROOT / f"{name}.md").read_text(encoding="utf-8")
        (top / f"{name}.md").write_text(text, encoding="utf-8")
        body = markdown.markdown(text, extensions=["tables", "sane_lists", "toc"])
        body = body.replace('href="SETUP.md', 'href="SETUP.html').replace('href="README.md', 'href="README.html')
        (top / f"{name}.html").write_text(PAGE.format(title=title, body=body), encoding="utf-8")

    out = DIST / f"MerlinCaptureV{VERSION.split('.')[0]}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(p for p in top.rglob("*") if p.is_file()):
            info = zipfile.ZipInfo.from_file(path, path.relative_to(BUILD).as_posix())
            info.compress_type = zipfile.ZIP_DEFLATED
            # Macs and Linux need the start files marked as runnable.
            mode = 0o755 if path.suffix in (".command", ".sh") else 0o644
            info.create_system, info.external_attr = 3, (0o100000 | mode) << 16
            z.writestr(info, path.read_bytes())
    print(f"{out}  {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
