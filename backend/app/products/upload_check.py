"""What an uploaded file really is, checked from its contents (never its name alone).

Nothing here unpacks or runs the file: it reads the first bytes and the zip's entry list. Every
problem is returned as a plain sentence for the owner, saying what the file is and what to do.
"""

import shutil
import zipfile
from pathlib import Path

# The first bytes that identify archive types that are not a zip.
_OTHER_ARCHIVES: tuple[tuple[bytes, str], ...] = (
    (b"Rar!\x1a\x07", "a RAR archive"),
    (b"7z\xbc\xaf\x27\x1c", "a 7-Zip archive"),
    (b"\x1f\x8b", "a gzip / .tar.gz archive"),
    (b"BZh", "a bzip2 archive"),
    (b"\xfd7zXZ\x00", "an .xz archive"),
)
_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")  # a normal zip, and an empty one


def _name_of(ext: str) -> str:
    return f".{ext}"


def _detected_kind(names: list[str]) -> str:
    """What the entries of a zip say it is: apk, aab, ipa, or zip (plain source)."""
    top = {n.split("/", 1)[0] for n in names}
    if "BundleConfig.pb" in names or any(n.endswith("/manifest/AndroidManifest.xml") for n in names):
        return "aab"
    if "AndroidManifest.xml" in names and ("resources.arsc" in names or any(n.startswith("classes") and n.endswith(".dex") for n in names)):
        return "apk"
    if "Payload" in top and any(n.startswith("Payload/") and ".app/" in n for n in names):
        return "ipa"
    return "zip"


def problem_with_upload(path: Path, ext: str) -> str | None:
    """Why this file can't be accepted as `ext`, or None when it is what it claims to be."""
    label = _name_of(ext)
    with open(path, "rb") as fh:
        head = fh.read(8)
    if not head:
        return "The file is empty. Check that it finished saving, then upload it again."
    for magic, what in _OTHER_ARCHIVES:
        if head.startswith(magic):
            return f"This file is {what}, not a {label} file. Re-save it as a .zip and upload that."
    if not head.startswith(_ZIP_MAGIC):
        return f"This is not a {label} file: its contents are not a ZIP-based package. Upload the original file again."
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if any(i.flag_bits & 0x1 for i in infos):
                return "The archive is password-protected. Upload a copy without a password."
            names = [i.filename.replace("\\", "/") for i in infos]
    except zipfile.BadZipFile:
        return f"The {label} file is damaged or incomplete (the upload may have been cut off). Upload it again."
    if not names:
        return f"The {label} file has nothing inside it."
    found = _detected_kind(names)
    if found == ext:
        return None
    if ext == "zip":
        # A zip around one package is handled later by unwrapping; a bare package renamed .zip is not.
        return None if found == "zip" else f"This file is an .{found} package renamed to .zip. Upload it with its real .{found} name."
    if found == "zip":
        return f"This file is a plain ZIP of files, not a {label} package. Upload it as .zip, or upload the built {label}."
    return f"This file is an .{found} package, not a {label}. Upload it with its real .{found} name."


def problem_with_disk(directory: Path, min_free_mb: int) -> str | None:
    """A message when the upload folder's disk has less than `min_free_mb` free, else None."""
    try:
        free_mb = shutil.disk_usage(directory).free // (1024 * 1024)
    except OSError:
        return None  # can't tell: the write itself will fail loudly if the disk really is full
    if free_mb < min_free_mb:
        return f"The server is low on disk space ({free_mb} MB free, {min_free_mb} MB needed). Free some space and try again."
    return None
