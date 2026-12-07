"""Read AndroidManifest.xml as a small element tree, whether it is plain XML or compiled.

Source repositories hold a plain XML manifest. Inside an APK the manifest is compiled to
Android's binary XML ("AXML"): strings sit in a UTF-16 or UTF-8 string pool and values such as
`true` are typed integers, so a text search finds nothing. This module reads both into the
same structure. App bundles (.aab) store the manifest as protobuf, which is not read here:
`read_manifest` returns None for them and callers report the gap instead of a false pass.

Read-only, no dependencies, bounded by the file size.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024
ANDROID_NS = "http://schemas.android.com/apk/res/android"

# Chunk types (frameworks/base/libs/androidfw/include/androidfw/ResourceTypes.h).
_RES_XML = 0x0003
_STRING_POOL = 0x0001
_RESOURCE_MAP = 0x0180
_START_ELEMENT = 0x0102
_END_ELEMENT = 0x0103
_UTF8_FLAG = 0x100
_NO_INDEX = 0xFFFFFFFF

# Value types.
_TYPE_REFERENCE = 0x01
_TYPE_STRING = 0x03
_TYPE_INT_DEC = 0x10
_TYPE_INT_HEX = 0x11
_TYPE_BOOLEAN = 0x12

# Attribute resource ids, used when a (shrunk or obfuscated) APK leaves the attribute name empty.
_ATTR_BY_ID = {
    0x01010003: "name",
    0x01010006: "permission",
    0x0101000F: "debuggable",
    0x01010010: "exported",
    0x01010280: "allowBackup",
    0x010104EC: "usesCleartextTraffic",
    0x0101020C: "minSdkVersion",
    0x01010270: "targetSdkVersion",
}


@dataclass
class Element:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["Element"] = field(default_factory=list)

    def iter(self, tag: str | None = None):
        if tag is None or self.tag == tag:
            yield self
        for c in self.children:
            yield from c.iter(tag)

    def flag(self, name: str) -> bool | None:
        """An android:<name> boolean: True, False or None when not set."""
        v = self.attrs.get(name)
        if v is None:
            return None
        return v.strip().lower() in ("true", "1", "-1", "0xffffffff")


class ManifestError(ValueError):
    pass


def is_protobuf_manifest(data: bytes) -> bool:
    """App-bundle manifests (aapt2 proto format) start with a protobuf field tag, not '<' or AXML."""
    return bool(data) and data[:1] == b"\x0a" and not data.lstrip().startswith(b"<")


def read_manifest(path: Path) -> Element | None:
    """Parse a manifest file. None for an app-bundle (protobuf) manifest. Raises ManifestError if unreadable."""
    data = path.read_bytes()[:MAX_BYTES]
    return parse_manifest(data)


def parse_manifest(data: bytes) -> Element | None:
    if len(data) >= 8 and struct.unpack_from("<H", data, 0)[0] == _RES_XML:
        return _parse_axml(data)
    if data.lstrip()[:1] == b"<":
        return _parse_text(data)
    if is_protobuf_manifest(data):
        return None
    raise ManifestError("Not an Android manifest")


# ── Plain XML ────────────────────────────────────────────────────────────────
def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1].split(":")[-1]


def _parse_text(data: bytes) -> Element:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        # Hand-written manifests sometimes use android: without declaring it; read them anyway.
        if b"xmlns:android" in data or b"android:" not in data:
            raise ManifestError(f"Invalid XML: {exc}") from exc
        fixed = data.replace(b"<manifest", b'<manifest xmlns:android="' + ANDROID_NS.encode() + b'"', 1)
        try:
            root = ET.fromstring(fixed)
        except ET.ParseError as exc2:
            raise ManifestError(f"Invalid XML: {exc2}") from exc2

    def convert(node: ET.Element) -> Element:
        return Element(_local(node.tag), {_local(k): v for k, v in node.attrib.items()}, [convert(c) for c in node])

    return convert(root)


# ── Binary XML (AXML) ────────────────────────────────────────────────────────
def _string_pool(data: bytes, start: int) -> list[str]:
    _, header_size, size, count, _styles, flags, strings_start, _ = struct.unpack_from("<HHIIIIII", data, start)
    if count > 200_000 or start + size > len(data):
        raise ManifestError("Corrupt string pool")
    utf8 = bool(flags & _UTF8_FLAG)
    offsets = struct.unpack_from(f"<{count}I", data, start + header_size)
    base = start + strings_start
    out: list[str] = []
    for off in offsets:
        p = base + off
        try:
            if utf8:
                n = data[p]
                p += 2 if n & 0x80 else 1  # UTF-16 length, skipped
                n = data[p]
                if n & 0x80:
                    n = ((n & 0x7F) << 8) | data[p + 1]
                    p += 2
                else:
                    p += 1
                out.append(data[p : p + n].decode("utf-8", errors="replace"))
            else:
                n = struct.unpack_from("<H", data, p)[0]
                p += 2
                if n & 0x8000:
                    n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", data, p)[0]
                    p += 2
                out.append(data[p : p + 2 * n].decode("utf-16-le", errors="replace"))
        except (IndexError, struct.error):
            out.append("")
    return out


def _value(strings: list[str], raw: int, dtype: int, value: int) -> str:
    def s(i: int) -> str:
        return strings[i] if 0 <= i < len(strings) else ""

    if raw != _NO_INDEX:
        return s(raw)
    if dtype == _TYPE_STRING:
        return s(value)
    if dtype == _TYPE_BOOLEAN:
        return "true" if value != 0 else "false"
    if dtype == _TYPE_INT_DEC:
        return str(struct.unpack("<i", struct.pack("<I", value))[0])
    if dtype == _TYPE_INT_HEX:
        return hex(value)
    if dtype == _TYPE_REFERENCE:
        return f"@{value:08x}"
    return str(value)


def _parse_axml(data: bytes) -> Element:
    strings: list[str] = []
    res_ids: list[int] = []
    root: Element | None = None
    stack: list[Element] = []
    pos = struct.unpack_from("<H", data, 2)[0]  # first chunk after the file header
    while pos + 8 <= len(data):
        ctype, header_size, size = struct.unpack_from("<HHI", data, pos)
        if size < 8 or pos + size > len(data):
            break
        if ctype == _STRING_POOL:
            strings = _string_pool(data, pos)
        elif ctype == _RESOURCE_MAP:
            res_ids = list(struct.unpack_from(f"<{(size - header_size) // 4}I", data, pos + header_size))
        elif ctype == _START_ELEMENT:
            ext = pos + header_size
            _ns, name_i, attr_start, attr_size, attr_count = struct.unpack_from("<IIHHH", data, ext)
            tag = strings[name_i] if name_i < len(strings) else ""
            attrs: dict[str, str] = {}
            for k in range(min(attr_count, 256)):
                a = ext + attr_start + k * (attr_size or 20)
                _a_ns, a_name, a_raw, _sz, _res0, a_type, a_data = struct.unpack_from("<IIIHBBI", data, a)
                key = strings[a_name] if a_name < len(strings) else ""
                if not key and a_name < len(res_ids):
                    key = _ATTR_BY_ID.get(res_ids[a_name], "")
                if key:
                    attrs[_local(key)] = _value(strings, a_raw, a_type, a_data)
            el = Element(tag, attrs)
            if stack:
                stack[-1].children.append(el)
            elif root is None:
                root = el
            stack.append(el)
        elif ctype == _END_ELEMENT and stack:
            stack.pop()
        pos += size
    if root is None:
        raise ManifestError("No elements in binary manifest")
    return root
