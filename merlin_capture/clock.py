"""Compares the laptop's clock with internet time and corrects photo times when it is wrong."""
import email.utils
import http.client
import logging
import socket
import struct
import threading
import time
from datetime import datetime, timezone

log = logging.getLogger(__name__)

NTP_SERVERS = ("time.cloudflare.com", "time.google.com", "time.windows.com", "pool.ntp.org")
# Some networks block NTP. These pages answer 204 with the time in a header. A wifi login page
# answers something else, so it is not mistaken for a real answer.
HTTP_SERVERS = (("www.gstatic.com", "/generate_204"), ("cp.cloudflare.com", "/generate_204"))
NTP_EPOCH = 2208988800
WRONG_AFTER_S = 2.0          # smaller differences are normal and are not corrected
CHECK_VALID_S = 12 * 3600    # how long one check counts after going offline
JUMP_S = 2.0


def ask_ntp(host, timeout=1.5):
    """Seconds to add to this computer's clock."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.connect((host, 123))
        t0 = time.time()
        s.send(b"\x23" + 47 * b"\0")
        data = s.recv(512)
        t3 = time.time()
    if len(data) < 48 or data[0] & 7 != 4 or not 1 <= data[1] <= 15:
        raise OSError("bad NTP answer")
    s1, f1, s2, f2 = struct.unpack("!4I", data[32:48])
    t1, t2 = s1 + f1 / 2**32 - NTP_EPOCH, s2 + f2 / 2**32 - NTP_EPOCH
    return ((t1 - t0) + (t2 - t3)) / 2


def ask_http(host, path, timeout=3):
    conn = http.client.HTTPConnection(host, timeout=timeout)
    try:
        t0 = time.time()
        conn.request("GET", path)
        r = conn.getresponse()
        t1 = time.time()
        if r.status != 204 or not r.getheader("Date"):
            raise OSError("not a time answer")
        server = email.utils.parsedate_to_datetime(r.getheader("Date")).timestamp() + 0.5
        return server - (t0 + t1) / 2
    finally:
        conn.close()


def internet_offset():
    """(offset in seconds, source name), or None when offline."""
    for host in NTP_SERVERS:
        try:
            return ask_ntp(host), host
        except OSError:
            continue
    for host, path in HTTP_SERVERS:
        try:
            return ask_http(host, path), host
        except (OSError, http.client.HTTPException, ValueError, TypeError):
            continue
    return None


class Clock:
    def __init__(self, query=internet_offset, wall=time.time, steady=time.monotonic):
        self.query, self.wall, self.steady = query, wall, steady
        self.lock = threading.Lock()
        self.offset = None
        self.source = ""
        self.online = None          # None until the first check finishes
        self.checked_wall = self.checked_steady = None
        self.stop = threading.Event()

    def check(self):
        result = self.query()
        with self.lock:
            self.online = result is not None
            if result is not None:
                self.offset, self.source = result
                self.checked_wall, self.checked_steady = self.wall(), self.steady()
        return self.status()

    def _valid(self):
        """The last check still holds: recent, and nobody has changed the clock since."""
        if self.offset is None:
            return False
        elapsed, steady = self.wall() - self.checked_wall, self.steady() - self.checked_steady
        return abs(elapsed - steady) < JUMP_S and steady < CHECK_VALID_S

    def now(self):
        """(local time with time zone, verified, seconds of correction applied)"""
        with self.lock:
            verified = self._valid()
            fix = self.offset if verified and abs(self.offset) > WRONG_AFTER_S else 0.0
            stamp = self.wall() + fix
        return datetime.fromtimestamp(stamp, timezone.utc).astimezone(), verified, round(fix, 1)

    def status(self):
        with self.lock:
            valid = self._valid()
            return {
                "checked": self.online is not None, "online": bool(self.online), "verified": valid,
                "wrong": valid and abs(self.offset) > WRONG_AFTER_S,
                "offset_s": round(self.offset, 1) if valid else None, "source": self.source,
                "checked_at": datetime.fromtimestamp(self.checked_wall).strftime("%H:%M") if valid else None,
            }

    def run(self):
        """Background loop: every 10 minutes online, every 30 seconds while offline."""
        while not self.stop.is_set():
            try:
                self.check()
            except Exception:
                log.exception("clock check failed")
            self.stop.wait(600 if self.online else 30)

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="clock").start()
