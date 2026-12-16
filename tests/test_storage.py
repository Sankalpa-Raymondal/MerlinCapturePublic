import csv
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest
from PIL import ExifTags, Image

from merlin_capture import storage
from merlin_capture.errors import UserError
from merlin_capture.storage import COLUMNS, PhotoStore, check_folder, make_record, read_record

WHEN = datetime(2026, 12, 16, 14, 32, 5, tzinfo=timezone(timedelta(hours=8)))


def take(store, when=WHEN, location="Blk123 Tampines", cm=45.0, gps=(1.3413, 103.9638), notes="hairline, near “window”"):
    image = Image.effect_noise((320, 240), 40).convert("RGB")
    record = make_record(location, cm, when, True, 0.0, gps, "USB Cam", image.size, notes)
    return store.save(image, record, when, cm, gps)


def rows(folder):
    with open(folder / "photos.csv", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def lock_csv(monkeypatch, store):
    """Behave like Windows while Excel has photos.csv open."""
    real = os.replace

    def replace(a, b):
        if str(b) == str(store.csv):
            raise PermissionError(13, "locked")
        return real(a, b)
    monkeypatch.setattr(storage.os, "replace", replace)


def test_details_are_in_the_photo_and_in_the_csv(photos_dir):
    name = take(PhotoStore(photos_dir))
    assert name == "Blk123-Tampines_20261216-143205_45cm_001.jpg"
    (row,) = rows(photos_dir)
    assert list(row) == COLUMNS
    assert row == {
        "filename": name, "location": "Blk123 Tampines", "distance_cm": "45", "distance_source": "manual",
        "date": "2026-12-16", "time": "14:32:05", "time_zone": "UTC+08:00", "time_of_day": "afternoon",
        "time_verified": "yes", "clock_correction_s": "0.0", "gps_latitude": "1.3413", "gps_longitude": "103.9638",
        "camera": "USB Cam", "width_px": "320", "height_px": "240", "notes": "hairline, near “window”"}
    assert read_record(photos_dir / name) == {k: v for k, v in row.items() if k != "filename"}
    with Image.open(photos_dir / name) as im:
        assert im.format == "JPEG" and im.size == (320, 240)
        exif = im.getexif()
        sub, gps = exif.get_ifd(ExifTags.IFD.Exif), exif.get_ifd(ExifTags.IFD.GPSInfo)
    assert sub[ExifTags.Base.DateTimeOriginal] == "2026:12:16 14:32:05"
    assert sub[ExifTags.Base.OffsetTimeOriginal] == "+08:00"
    assert float(sub[ExifTags.Base.SubjectDistance]) == 0.45
    d, m, s = map(float, gps[ExifTags.GPS.GPSLatitude])
    assert gps[ExifTags.GPS.GPSLatitudeRef] == "N" and d + m / 60 + s / 3600 == pytest.approx(1.3413, abs=1e-5)


def test_photos_in_the_same_second_get_different_names(photos_dir):
    store = PhotoStore(photos_dir)
    names = [take(store) for _ in range(5)]
    assert len(set(names)) == 5 and len(store.names()) == 5 and len(rows(photos_dir)) == 5


def test_existing_file_is_never_overwritten(photos_dir, monkeypatch):
    store = PhotoStore(photos_dir)
    first = take(store)
    before = (photos_dir / first).read_bytes()
    monkeypatch.setattr(store, "_next_sequence", lambda: 1)     # worst case: the number is already used
    assert take(store) != first
    assert (photos_dir / first).read_bytes() == before


def test_unrelated_files_do_not_upset_numbering(photos_dir):
    Image.new("RGB", (8, 8)).save(photos_dir / "IMG_20230101.jpg")
    store = PhotoStore(photos_dir)
    assert take(store).endswith("_001.jpg")
    assert len(store.list()) == 2 and len(rows(photos_dir)) == 1


def test_delete_moves_the_photo_and_updates_the_csv(photos_dir):
    store = PhotoStore(photos_dir)
    a, b = take(store), take(store)
    content = (photos_dir / b).read_bytes()
    store.delete(b)
    assert (photos_dir / "_deleted" / b).read_bytes() == content
    assert [r["filename"] for r in rows(photos_dir)] == [a]
    assert take(store).endswith("_003.jpg")                      # the number of a deleted photo is not reused
    (photos_dir / "_deleted" / b).rename(photos_dir / b)         # putting it back restores its row
    assert b in [p["filename"] for p in store.list()] and len(rows(photos_dir)) == 3


@pytest.mark.parametrize("name", ["../secret.jpg", "/etc/passwd", "photos.csv", "", None, "_deleted", "..\\x.jpg"])
def test_only_photos_in_the_folder_can_be_opened_or_deleted(photos_dir, name):
    (photos_dir.parent / "secret.jpg").write_bytes(b"x")
    store = PhotoStore(photos_dir)
    take(store)
    with pytest.raises(UserError):
        store.delete(name)
    with pytest.raises(UserError):
        store.path_of(name)
    assert (photos_dir.parent / "secret.jpg").exists()


def test_locked_csv_still_saves_and_catches_up(photos_dir, monkeypatch):
    store = PhotoStore(photos_dir)
    a = take(store)
    with monkeypatch.context() as m:
        lock_csv(m, store)
        b, c = take(store), take(store)
        store.delete(a)
        assert store.csv_pending and len(rows(photos_dir)) == 1
        assert [p["filename"] for p in store.list()] == [c, b]
        assert store.list()[0]["distance_cm"] == "45"
    store.sync()
    assert not store.csv_pending and [r["filename"] for r in rows(photos_dir)] == [b, c]
    assert not list(photos_dir.glob(".*tmp"))


def test_locked_csv_catches_up_after_a_restart(photos_dir, monkeypatch):
    store = PhotoStore(photos_dir)
    with monkeypatch.context() as m:
        lock_csv(m, store)
        name = take(store)
    assert not store.csv.exists()
    PhotoStore(photos_dir).list()
    assert [r["filename"] for r in rows(photos_dir)] == [name]


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows file locking")
def test_csv_really_locked_by_another_program_on_windows(photos_dir):
    import ctypes
    from ctypes import wintypes
    store = PhotoStore(photos_dir)
    take(store)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                              wintypes.DWORD, wintypes.HANDLE]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    for share in (1, 0):      # 1: others may read, as with Excel. 0: others may not even read.
        handle = k.CreateFileW(str(store.csv), 0xC0000000, share, None, 3, 0, None)
        assert handle != wintypes.HANDLE(-1).value
        try:
            count = len(store.names())
            take(store)
            assert store.csv_pending and len(store.names()) == count + 1
        finally:
            k.CloseHandle(handle)
        store.sync()
        assert not store.csv_pending and len(rows(photos_dir)) == len(store.names())


def test_changes_made_in_excel_are_kept(photos_dir):
    store = PhotoStore(photos_dir)
    name = take(store)
    r = rows(photos_dir)[0]
    r.update(notes="checked by hand", reviewer="Ali")
    with open(store.csv, "w", newline="", encoding="cp1252") as f:
        w = csv.DictWriter(f, list(r), delimiter=";")
        w.writeheader()
        w.writerow(r)
    take(store)
    by_name = {x["filename"]: x for x in rows(photos_dir)}
    assert by_name[name]["notes"] == "checked by hand" and by_name[name]["reviewer"] == "Ali" and len(by_name) == 2


def test_unreadable_csv_is_kept_aside_and_rebuilt(photos_dir):
    store = PhotoStore(photos_dir)
    take(store)
    store.csv.write_text("something else entirely")
    take(store)
    assert len(rows(photos_dir)) == 2 and len(list(photos_dir.glob("photos-unreadable-*.csv"))) == 1


def test_full_disk_gives_a_clear_message_and_leaves_nothing_behind(photos_dir, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(storage.os, "fsync", full)
    with pytest.raises(UserError, match="NOT saved.*disk is full"):
        take(PhotoStore(photos_dir))
    assert os.listdir(photos_dir) == []


def test_folder_checks(tmp_path):
    with pytest.raises(UserError):
        check_folder("")
    with pytest.raises(UserError):
        check_folder("just a name")
    with pytest.raises(UserError) as e:
        check_folder(tmp_path / "new one")
    assert e.value.code == "folder-missing" and not (tmp_path / "new one").exists()
    assert check_folder(f'"{tmp_path / "new one"}"', create=True).is_dir()
    (tmp_path / "file").write_text("x")
    with pytest.raises(UserError):
        check_folder(tmp_path / "file")


def test_damaged_photo_does_not_break_the_list(photos_dir):
    store = PhotoStore(photos_dir)
    take(store)
    (photos_dir / "broken.jpg").write_bytes(b"not a photo")
    assert len(store.list()) == 2
    with pytest.raises(UserError):
        store.thumbnail("broken.jpg")
