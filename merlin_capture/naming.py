"""Filenames, and checks on what the person typed.

Filename: <location>_<YYYYMMDD>-<HHMMSS>_<distance>cm_<sequence>.jpg
The Merlin training code reads the site from everything before the first underscore,
so the location comes first and never contains one.
"""
import re
import unicodedata

from .errors import UserError

MAX_LOCATION = 40
MAX_DISTANCE_CM = 10000
PHOTO_RE = re.compile(r"^[^_]+_(\d{8}-\d{6})_[\d.]+cm_(\d{3,})\.jpg$")


def location_slug(text):
    """'Blk 123 / Tampines' -> 'Blk-123-Tampines'. Safe in filenames on every system."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "-", plain)[:MAX_LOCATION].strip("-")
    if not text.strip():
        raise UserError("Enter a location.", "location")
    if not slug:
        raise UserError("The location needs some English letters or numbers, because it goes in the filename.",
                        "location")
    return slug


def known_spelling(text, known):
    """Reuse the earlier spelling when only capitals, spaces or punctuation differ.
    Otherwise the training code would count one building as two sites."""
    text = " ".join(text.split())
    slug = location_slug(text).lower()
    for name in known:
        if location_slug(name).lower() == slug:
            return name
    return text


def distance_to_cm(value, unit):
    """Distance in cm, to the nearest millimetre."""
    try:
        number = float(str(value).strip().replace(",", "."))
    except ValueError:
        raise UserError("Enter the distance as a number, for example 45.", "distance") from None
    if unit not in ("cm", "m"):
        raise UserError("The distance unit must be cm or m.", "distance")
    cm = round(number * (100 if unit == "m" else 1), 1)
    if not 0 < cm <= MAX_DISTANCE_CM:
        raise UserError("Enter a distance greater than 0 and up to 100 m.", "distance")
    return cm


def format_cm(cm):
    return f"{cm:.1f}".removesuffix(".0")


def photo_name(slug, when, cm, sequence):
    return f"{slug}_{when:%Y%m%d-%H%M%S}_{format_cm(cm)}cm_{sequence:03d}.jpg"


def time_of_day(when):
    if 5 <= when.hour < 12:
        return "morning"
    if 12 <= when.hour < 17:
        return "afternoon"
    if 17 <= when.hour < 20:
        return "evening"
    return "night"


_DMS = re.compile(r"""(\d+(?:\.\d+)?)\s*°\s*(?:(\d+(?:\.\d+)?)\s*['′’]\s*)?(?:(\d+(?:\.\d+)?)\s*(?:"|″|”|'')\s*)?([NSEW])""",
                  re.I)


def parse_gps(text):
    """Coordinates as copied from a phone's map app -> (latitude, longitude), or None if empty.
    Accepts '1.3413, 103.9638' and 1°20'28.7"N 103°57'49.7"E."""
    text = (text or "").strip()
    if not text:
        return None
    bad = UserError("GPS should look like 1.3413, 103.9638. Copy it from your phone's map app, or leave it empty.",
                    "gps")
    dms = _DMS.findall(text)
    if dms:
        found = {}
        for deg, minutes, seconds, side in dms:
            value = float(deg) + float(minutes or 0) / 60 + float(seconds or 0) / 3600
            side = side.upper()
            found["lat" if side in "NS" else "lon"] = -value if side in "SW" else value
        if len(dms) != 2 or len(found) != 2:
            raise bad
        lat, lon = found["lat"], found["lon"]
    else:
        m = re.fullmatch(r"\(?\s*([+-]?\d+(?:\.\d+)?)\s*[,;\s]\s*([+-]?\d+(?:\.\d+)?)\s*\)?", text)
        if not m:
            raise bad
        lat, lon = float(m[1]), float(m[2])
    if abs(lat) > 90 or abs(lon) > 180:
        raise bad
    return round(lat, 6), round(lon, 6)
