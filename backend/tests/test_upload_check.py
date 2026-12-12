import zipfile
from pathlib import Path

import pytest

from app.products.upload_check import problem_with_disk, problem_with_upload


def _zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def _raw(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def test_plain_zip_is_accepted(tmp_path):
    assert problem_with_upload(_zip(tmp_path / "a.zip", {"src/app.py": b"x"}), "zip") is None


@pytest.mark.parametrize(
    "files, ext",
    [
        ({"AndroidManifest.xml": b"x", "classes.dex": b"x"}, "apk"),
        ({"BundleConfig.pb": b"x", "base/manifest/AndroidManifest.xml": b"x"}, "aab"),
        ({"Payload/My.app/Info.plist": b"x"}, "ipa"),
    ],
)
def test_real_packages_are_accepted(tmp_path, files, ext):
    assert problem_with_upload(_zip(tmp_path / f"a.{ext}", files), ext) is None


@pytest.mark.parametrize(
    "magic, word",
    [(b"Rar!\x1a\x07\x00", "RAR"), (b"7z\xbc\xaf\x27\x1c\x00\x04", "7-Zip"), (b"\x1f\x8b\x08\x00", "gzip")],
)
def test_other_archives_are_named(tmp_path, magic, word):
    assert word in problem_with_upload(_raw(tmp_path / "a.zip", magic + b"0" * 20), "zip")


def test_empty_damaged_and_not_an_archive(tmp_path):
    assert "empty" in problem_with_upload(_raw(tmp_path / "e.zip", b""), "zip")
    assert "damaged" in problem_with_upload(_raw(tmp_path / "d.zip", b"PK\x03\x04 cut off"), "zip")
    assert "not a .zip" in problem_with_upload(_raw(tmp_path / "t.zip", b"hello world"), "zip")


def test_renamed_packages_say_what_they_are(tmp_path):
    aab = _zip(tmp_path / "x.aab", {"BundleConfig.pb": b"x"})
    assert ".aab package" in problem_with_upload(aab, "apk")
    plain = _zip(tmp_path / "p.apk", {"readme.txt": b"x"})
    assert "plain ZIP" in problem_with_upload(plain, "apk")
    apk = _zip(tmp_path / "r.zip", {"AndroidManifest.xml": b"x", "classes.dex": b"x"})
    assert "renamed to .zip" in problem_with_upload(apk, "zip")


def test_password_protected_zip_is_refused(tmp_path):
    p = _zip(tmp_path / "s.zip", {"a.txt": b"x"})
    data = bytearray(p.read_bytes())
    data[6] |= 0x1  # the "encrypted" flag, in the local header
    central = data.rfind(b"PK\x01\x02")
    data[central + 8] |= 0x1  # and in the central directory
    p.write_bytes(bytes(data))
    assert "password-protected" in problem_with_upload(p, "zip")


def test_low_disk_is_reported(tmp_path):
    assert problem_with_disk(tmp_path, 0) is None
    assert "low on disk space" in problem_with_disk(tmp_path, 10**9)
