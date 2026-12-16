"""One save folder: photos, their details (inside each JPG and in photos.csv), and _deleted.

Every photo carries its own full details, so photos.csv can always be brought up to date from the
photos. That is what happens after Excel has kept the file locked.
"""
import csv
import io
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

from PIL import ExifTags, Image, ImageOps
from PIL.TiffImagePlugin import IFDRational

from . import __version__
from .errors import UserError, explain_os_error
from .naming import PHOTO_RE, format_cm, location_slug, photo_name, time_of_day

log = logging.getLogger(__name__)

CSV_NAME = "photos.csv"
DELETED = "_deleted"
COLUMNS = ["filename", "location", "distance_cm", "distance_source", "date", "time", "time_zone", "time_of_day",
           "time_verified", "clock_correction_s", "gps_latitude", "gps_longitude", "camera", "width_px",
           "height_px", "notes"]
APP = "MerlinCapture"


class CsvLocked(Exception):
    pass


def make_record(location, cm, when, verified, correction_s, gps, camera, size, notes, source="manual"):
    """The details of one photo, all as text, keyed like the CSV columns (without the filename)."""
    zone = when.strftime("%z")
    return {
        "location": location, "distance_cm": format_cm(cm), "distance_source": source,
        "date": when.strftime("%Y-%m-%d"), "time": when.strftime("%H:%M:%S"),
        # 'UTC+08:00', because Excel would turn a bare '+08:00' into a number.
        "time_zone": f"UTC{zone[:3]}:{zone[3:5]}", "time_of_day": time_of_day(when),
        "time_verified": "yes" if verified else "no", "clock_correction_s": str(correction_s),
        "gps_latitude": str(gps[0]) if gps else "", "gps_longitude": str(gps[1]) if gps else "",
        "camera": camera, "width_px": str(size[0]), "height_px": str(size[1]),
        "notes": " ".join(notes.split()),
    }


def _dms(value):
    value = abs(value)
    d = int(value)
    m = int((value - d) * 60)
    return float(d), float(m), round((value - d - m / 60) * 3600, 4)


def build_exif(record, when, cm, gps):
    ascii_ = lambda s: s.encode("ascii", "replace").decode()
    exif = Image.Exif()
    stamp = when.strftime("%Y:%m:%d %H:%M:%S")
    zone = record["time_zone"].removeprefix("UTC")
    exif[ExifTags.Base.ImageDescription] = ascii_(f"{record['location']}, {record['distance_cm']} cm. {record['notes']}")
    exif[ExifTags.Base.Model] = ascii_(record["camera"])
    exif[ExifTags.Base.Software] = f"{APP} {__version__}"
    exif[ExifTags.Base.DateTime] = stamp
    sub = exif.get_ifd(ExifTags.IFD.Exif)
    sub[ExifTags.Base.DateTimeOriginal] = sub[ExifTags.Base.DateTimeDigitized] = stamp
    sub[ExifTags.Base.OffsetTime] = sub[ExifTags.Base.OffsetTimeOriginal] = zone
    sub[ExifTags.Base.SubjectDistance] = IFDRational(round(cm * 10), 1000)   # metres
    sub[ExifTags.Base.UserComment] = b"ASCII\0\0\0" + json.dumps({"app": APP, "version": 1, **record}).encode("ascii")
    if gps:
        g = exif.get_ifd(ExifTags.IFD.GPSInfo)
        g[ExifTags.GPS.GPSVersionID] = b"\x02\x03\x00\x00"
        g[ExifTags.GPS.GPSLatitudeRef], g[ExifTags.GPS.GPSLatitude] = "N" if gps[0] >= 0 else "S", _dms(gps[0])
        g[ExifTags.GPS.GPSLongitudeRef], g[ExifTags.GPS.GPSLongitude] = "E" if gps[1] >= 0 else "W", _dms(gps[1])
    return exif


def read_record(path):
    """Details stored inside a photo, or None if this app did not take it."""
    try:
        with Image.open(path) as im:
            raw = im.getexif().get_ifd(ExifTags.IFD.Exif).get(ExifTags.Base.UserComment, b"")
        if isinstance(raw, str):
            raw = raw.encode("latin-1", "ignore")
        data = json.loads(raw.removeprefix(b"ASCII\0\0\0").rstrip(b"\0 "))
        if data.get("app") != APP:
            return None
        return {c: str(data.get(c, "")) for c in COLUMNS if c != "filename"}
    except (OSError, ValueError, AttributeError, SyntaxError):
        return None


def check_folder(path, create=False):
    """Checked save folder as a Path. Raises UserError in plain language."""
    text = str(path).strip().strip('"')
    if not text:
        raise UserError("Choose a save folder.", "folder")
    folder = Path(text).expanduser()
    if not folder.is_absolute():
        raise UserError("Enter the full path of the save folder, or use Browse.", "folder")
    if folder.name == DELETED:
        raise UserError("That folder is for deleted photos. Choose the folder above it.", "folder")
    try:
        if folder.exists() and not folder.is_dir():
            raise UserError("That is a file, not a folder.", "folder")
        if not folder.exists():
            if not create:
                raise UserError(f"The folder {folder} does not exist. If it is on a USB drive, check that the "
                                "drive is plugged in.", "folder-missing")
            folder.mkdir(parents=True)
        probe = folder / f".write-test-{uuid.uuid4().hex}.tmp"
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError as e:
        raise UserError(explain_os_error(e, "Photos cannot be saved in that folder."), "folder") from e
    return folder


class PhotoStore:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.csv = self.folder / CSV_NAME
        self.deleted = self.folder / DELETED
        self.lock = threading.RLock()
        self.csv_pending = False
        self._last_rows, self._last_columns = {}, list(COLUMNS)
        self._foreign = {}     # photos from elsewhere: name -> mtime, so they are not re-read every time
        self._thumbs = {}

    # ---------- photos ----------
    def names(self):
        try:
            return [e.name for e in os.scandir(self.folder)
                    if e.name.lower().endswith((".jpg", ".jpeg")) and not e.name.startswith(".") and e.is_file()]
        except OSError as e:
            raise UserError(explain_os_error(e, "The save folder cannot be opened."), "folder-missing") from e

    def path_of(self, name):
        """Path of a photo in this folder. Refuses anything that is not simply a photo's name."""
        if not isinstance(name, str) or name not in self.names():
            raise UserError("That photo is no longer in the folder.", "photo-missing")
        return self.folder / name

    def _next_sequence(self):
        """One higher than any number used here, deleted photos included, so numbers never repeat."""
        names = self.names()
        if self.deleted.is_dir():
            names += os.listdir(self.deleted)
        return max((int(m[2]) for m in map(PHOTO_RE.match, names) if m), default=0) + 1

    def save(self, image, record, when, cm, gps):
        """Write one photo (a PIL image) with its details. Returns its filename."""
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=95, subsampling=0, exif=build_exif(record, when, cm, gps))
        slug = location_slug(record["location"])
        with self.lock:
            tmp = self.folder / f".saving-{uuid.uuid4().hex}.tmp"
            try:
                with open(tmp, "wb") as f:
                    f.write(buf.getbuffer())
                    f.flush()
                    os.fsync(f.fileno())
                sequence = self._next_sequence()
                while (final := self.folder / photo_name(slug, when, cm, sequence)).exists():
                    sequence += 1
                os.rename(tmp, final)
            except OSError as e:
                raise UserError(explain_os_error(e, "The photo was NOT saved."), "save") from e
            finally:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            self.sync()
            return final.name

    def delete(self, name):
        """Move to _deleted, never erase."""
        with self.lock:
            source = self.path_of(name)
            try:
                self.deleted.mkdir(exist_ok=True)
                target, n = self.deleted / name, 2
                while target.exists():
                    target = self.deleted / f"{source.stem} ({n}){source.suffix}"
                    n += 1
                os.rename(source, target)
            except OSError as e:
                raise UserError(explain_os_error(e, "The photo could not be deleted."), "delete") from e
            self._thumbs.pop(name, None)
            self.sync()

    def thumbnail(self, name, size=480):
        path = self.path_of(name)
        key = path.stat().st_mtime_ns
        cached = self._thumbs.get(name)
        if cached and cached[0] == key:
            return cached[1]
        try:
            with Image.open(path) as im:
                im.draft("RGB", (size, size))
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((size, size))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=80)
        except (OSError, SyntaxError) as e:
            raise UserError("This photo cannot be read.", "photo-damaged") from e
        while len(self._thumbs) >= 400:
            self._thumbs.pop(next(iter(self._thumbs)), None)
        self._thumbs[name] = (key, buf.getvalue())
        return buf.getvalue()

    def list(self):
        """Photos with details, newest first."""
        with self.lock:
            rows = self.sync()
            names = self.names()

        def key(name):
            m = PHOTO_RE.match(name)
            if m:
                return m[1], int(m[2])
            try:
                return time.strftime("%Y%m%d-%H%M%S", time.localtime((self.folder / name).stat().st_mtime)), 0
            except OSError:
                return "", 0
        return [{**{c: "" for c in COLUMNS}, **rows.get(n, {}), "filename": n}
                for n in sorted(names, key=key, reverse=True)]

    # ---------- photos.csv ----------
    def _read_csv(self):
        """(rows by filename, columns). Keeps columns and edits people made in Excel."""
        try:
            raw = self.csv.read_bytes()
        except FileNotFoundError:
            return {}, list(COLUMNS)
        except PermissionError:
            raise CsvLocked from None
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")    # how Excel saves plain CSV
        first = text.split("\n", 1)[0]
        delimiter = ";" if first.count(";") > first.count(",") else ","
        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
        columns = [c for c in (reader.fieldnames or []) if c]
        if "filename" not in columns:
            if text.strip():
                backup = self.folder / f"photos-unreadable-{time.strftime('%Y%m%d-%H%M%S')}.csv"
                try:
                    os.replace(self.csv, backup)
                except PermissionError:
                    raise CsvLocked from None
                log.warning("photos.csv had no filename column; kept as %s", backup.name)
            return {}, list(COLUMNS)
        rows = {r["filename"]: {c: r.get(c) or "" for c in columns} for r in reader if r.get("filename")}
        return rows, columns + [c for c in COLUMNS if c not in columns]

    def _write_csv(self, rows, columns):
        tmp = self.folder / f".photos-{uuid.uuid4().hex}.tmp"
        try:
            with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, columns, restval="")
                writer.writeheader()
                writer.writerows(rows.values())
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.csv)
        except PermissionError:
            raise CsvLocked from None
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def sync(self):
        """Bring photos.csv in step with the photos. Never fails because of the CSV: if it is locked,
        csv_pending stays set and the next sync does the work."""
        with self.lock:
            try:
                rows, columns = self._read_csv()
                locked = False
            except (CsvLocked, OSError):
                rows, columns, locked = dict(self._last_rows), self._last_columns, True
            present = set(self.names())
            changed = False
            for name in sorted(present - rows.keys()):
                path = self.folder / name
                try:
                    mtime = path.stat().st_mtime_ns
                except OSError:
                    continue
                if self._foreign.get(name) == mtime:
                    continue
                record = read_record(path)
                if record is None:
                    self._foreign[name] = mtime
                    continue
                rows[name] = {"filename": name, **record}
                changed = True
            for name in [n for n in rows if n not in present and (self.deleted / n).exists()]:
                del rows[name]
                changed = True
            if changed and not locked:
                try:
                    self._write_csv(rows, columns)
                except (CsvLocked, OSError) as e:
                    log.warning("photos.csv not updated yet: %r", e)
                    locked = True
            self.csv_pending = locked and (changed or self.csv_pending)
            self._last_rows, self._last_columns = rows, columns
            return rows
