"""Start the app:  python -m merlin_capture"""
import argparse
import json
import logging
import logging.handlers
import sys
import urllib.request
import webbrowser

from . import __version__
from .settings import Settings, app_home

PORTS = range(8765, 8775)


def already_running(port):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/ping", timeout=1) as r:
            return json.load(r).get("app") == "MerlinCapture"
    except (OSError, ValueError, AttributeError):
        return False


def main():
    p = argparse.ArgumentParser(prog="merlin_capture")
    p.add_argument("--port", type=int, help="use this port instead of the first free one from 8765")
    p.add_argument("--no-browser", action="store_true", help="do not open the browser")
    p.add_argument("--simulated-camera", action="store_true", help="try the app without a camera")
    args = p.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    home = app_home()
    home.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=[
        logging.handlers.RotatingFileHandler(home / "log.txt", maxBytes=1_000_000, backupCount=2, encoding="utf-8")])

    ports = [args.port] if args.port else PORTS
    for port in ports:
        if already_running(port):
            print("Merlin Capture is already open. Showing it in your browser.")
            if not args.no_browser:
                webbrowser.open(f"http://127.0.0.1:{port}/")
            return 0

    # Loaded late: these are slow to load, and not needed when the app is already open.
    from .camera import CameraManager, SimulatedCamera, ask_mac_permission
    from .clock import Clock
    from .server import App, Server

    settings = Settings(home)
    if args.simulated_camera:
        sim = SimulatedCamera()
        camera = CameraManager(sim.list, sim.open)
    else:
        ask_mac_permission()

        def keep_resolution(cam_id, size):
            settings.update(resolutions={**settings.get("resolutions"), cam_id: list(size)})
        camera = CameraManager(chosen=settings.get("camera_id"), resolutions=settings.get("resolutions"),
                               on_resolution=keep_resolution)
    app = App(settings, camera, Clock())
    for port in ports:
        try:
            server = Server(port, app)
            break
        except OSError:
            continue
    else:
        print("Merlin Capture could not start, because its network ports are in use. Restart the laptop and try again.")
        return 1
    app.start()
    url = f"http://127.0.0.1:{port}/"
    logging.info("version %s started on %s", __version__, url)
    print(f"\n  Merlin Capture {__version__} is running.\n\n  If your browser did not open, go to  {url}\n\n"
          "  Keep this window open while you take photos. Close it to stop the app.\n", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        camera.close()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
