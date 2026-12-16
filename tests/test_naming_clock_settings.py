import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from merlin_capture import naming
from merlin_capture.clock import Clock
from merlin_capture.errors import UserError
from merlin_capture.settings import Settings

SGT = timezone(timedelta(hours=8))
WHEN = datetime(2026, 12, 16, 14, 32, 5, tzinfo=SGT)


# The same rules as the Merlin training code.
def site_of(stem):
    return stem.split("_", 1)[0]


def photo_of(stem):
    return stem.rsplit("_", 1)[0]


def test_name_matches_the_agreed_format():
    slug = naming.location_slug("Blk123 Tampines")
    assert naming.photo_name(slug, WHEN, 150.0, 1) == "Blk123-Tampines_20261216-143205_150cm_001.jpg"
    assert naming.photo_name(slug, WHEN, 12.5, 1234) == "Blk123-Tampines_20261216-143205_12.5cm_1234.jpg"


def test_name_works_with_the_training_code():
    stem = naming.photo_name(naming.location_slug("Blk_123 / Tampines_St"), WHEN, 45, 7).removesuffix(".jpg")
    assert site_of(stem) == "Blk-123-Tampines-St"
    assert photo_of(stem + "_11") == stem      # a 640 px tile leads back to its photo


@pytest.mark.parametrize("text", ['a/b\\c:d*e?f"g<h>i|j', "  ..Blk 5..  ", "Café Ñ 12", "x" * 300, "CON"])
def test_location_is_safe_on_every_system(text):
    assert re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9-]{0,38}[A-Za-z0-9])?", naming.location_slug(text))


@pytest.mark.parametrize("text", ["", "   ", "___", "大牌"])
def test_location_without_usable_letters_is_refused(text):
    with pytest.raises(UserError):
        naming.location_slug(text)


def test_one_building_keeps_one_spelling():
    assert naming.known_spelling("blk 123  tampines", ["Blk 123 Tampines"]) == "Blk 123 Tampines"
    assert naming.known_spelling("Blk 124 Tampines", ["Blk 123 Tampines"]) == "Blk 124 Tampines"


def test_distance():
    assert naming.distance_to_cm("45", "cm") == 45
    assert naming.distance_to_cm(" 1,5 ", "m") == 150
    assert naming.distance_to_cm("12.34", "cm") == 12.3
    for bad in ("", "abc", "0", "-5", "nan", "inf", "99999999", "0.01"):
        with pytest.raises(UserError):
            naming.distance_to_cm(bad, "cm")


def test_gps():
    assert naming.parse_gps("") is None
    assert naming.parse_gps("1.3413, 103.9638") == (1.3413, 103.9638)
    assert naming.parse_gps("(-33.5 151.2)") == (-33.5, 151.2)
    assert naming.parse_gps("""1°20'28.7"N 103°57'49.7"E""") == pytest.approx((1.341306, 103.963806), abs=1e-6)
    assert naming.parse_gps("""33°30'0"S 70°0'0"W""") == (-33.5, -70)
    for bad in ("Tampines", "1.3", "91, 10", "10, 181", "1,2,3"):
        with pytest.raises(UserError):
            naming.parse_gps(bad)


@pytest.mark.parametrize("hour,word", [(0, "night"), (5, "morning"), (11, "morning"), (12, "afternoon"),
                                       (17, "evening"), (19, "evening"), (20, "night")])
def test_time_of_day(hour, word):
    assert naming.time_of_day(WHEN.replace(hour=hour)) == word


class FakeTime:
    def __init__(self):
        self.wall, self.steady = 1_800_000_000.0, 50.0

    def clock(self, query):
        return Clock(query, lambda: self.wall, lambda: self.steady)

    def pass_(self, s):
        self.wall += s
        self.steady += s


def test_correct_clock_is_verified_and_untouched():
    t = FakeTime()
    c = t.clock(lambda: (0.4, "test"))
    c.check()
    when, verified, fix = c.now()
    assert verified and fix == 0 and when.timestamp() == t.wall and when.utcoffset() is not None


def test_wrong_clock_is_reported_and_corrected():
    t = FakeTime()
    c = t.clock(lambda: (-3600.0, "test"))
    assert c.check()["wrong"]
    when, verified, fix = c.now()
    assert verified and fix == -3600 and when.timestamp() == t.wall - 3600


def test_offline_keeps_working_unverified():
    t = FakeTime()
    c = t.clock(lambda: None)
    s = c.check()
    when, verified, fix = c.now()
    assert s["checked"] and not s["online"] and not verified and fix == 0 and when.timestamp() == t.wall


def test_check_counts_after_going_offline_until_it_is_old_or_the_clock_changes():
    t, answers = FakeTime(), [(5.0, "test"), None, (5.0, "test")]
    c = t.clock(lambda: answers.pop(0))
    c.check()
    c.check()
    t.pass_(3600)
    assert c.now()[1:] == (True, 5.0)
    t.pass_(12 * 3600)
    assert c.now()[1:] == (False, 0)
    c.check()
    t.wall += 300            # someone changed the laptop's clock
    assert c.now()[1:] == (False, 0)


def test_settings_survive_restart(tmp_path):
    s = Settings(tmp_path)
    s.update(save_folder="/x", location="Blk 1", distance="45", notes="wet wall")
    s.remember_location("Blk 1", "1.3, 103.9")
    s.remember_location("Blk 2", "")
    s.remember_location("Blk 1", "1.4, 103.9")
    again = Settings(tmp_path)
    assert again.get("notes") == "wet wall" and again.get("distance") == "45"
    assert again.get("locations") == [{"name": "Blk 1", "gps": "1.4, 103.9"}, {"name": "Blk 2", "gps": ""}]


def test_damaged_settings_do_not_stop_the_app(tmp_path):
    (tmp_path / "settings.json").write_text("{broken")
    assert Settings(tmp_path).get("unit") == "cm"
    assert list(tmp_path.glob("settings-damaged-*.json"))
    (tmp_path / "settings.json").write_text(json.dumps({"unit": 5, "notes": "kept"}))
    s = Settings(tmp_path)
    assert s.get("unit") == "cm" and s.get("notes") == "kept"
