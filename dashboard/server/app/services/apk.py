"""Read an APK's package name and version from its compiled AndroidManifest.xml.

Android stores the manifest in a binary XML format inside the APK (a zip). This reads
just enough of it to find the <manifest> element's package, versionCode and
versionName, so the dashboard needs no Android build tools.
"""
from __future__ import annotations

import struct
import zipfile
from pathlib import Path

XML, STRING_POOL, RESOURCE_MAP, START_ELEMENT = 0x0003, 0x0001, 0x0180, 0x0102
UTF8_FLAG = 0x100
VERSION_CODE, VERSION_NAME = 0x0101021B, 0x0101021C  # android:versionCode / android:versionName
TYPE_STRING, TYPE_INT_DEC, TYPE_INT_HEX = 0x03, 0x10, 0x11
NO_STRING = 0xFFFFFFFF


class ApkError(ValueError):
    pass


def read_manifest(path: str | Path) -> dict:
    """Return {"package", "version_code", "version_name"} for the APK at path."""
    try:
        with zipfile.ZipFile(path) as z:
            data = z.read("AndroidManifest.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as e:
        raise ApkError("That file isn't an Android app: there's no AndroidManifest.xml inside.") from e
    return parse_manifest(data)


def parse_manifest(data: bytes) -> dict:
    try:
        info = _parse(data)
    except (struct.error, IndexError, ValueError) as e:
        raise ApkError(f"Couldn't read the app's manifest ({e}).") from e
    if not info.get("package"):
        raise ApkError("The app's manifest has no package name.")
    return info


def _parse(data: bytes) -> dict:
    kind, header, total = struct.unpack_from("<HHI", data, 0)
    if kind != XML:
        raise ValueError("not a binary XML file")
    strings: list[str] = []
    res_ids: list[int] = []
    off, end = header, min(total, len(data))
    while off + 8 <= end:
        kind, header, size = struct.unpack_from("<HHI", data, off)
        if size < 8:
            raise ValueError("bad chunk size")
        if kind == STRING_POOL:
            strings = _string_pool(data, off, header)
        elif kind == RESOURCE_MAP:
            res_ids = list(struct.unpack_from(f"<{(size - header) // 4}I", data, off + header))
        elif kind == START_ELEMENT:
            ext = off + header
            _ns, name, attr_start, attr_size, attr_count = struct.unpack_from("<IIHHH", data, ext)
            if strings[name] == "manifest":
                return _manifest(data, ext + attr_start, attr_size, attr_count, strings, res_ids)
        off += size
    raise ValueError("no <manifest> element")


def _string_pool(data: bytes, off: int, header: int) -> list[str]:
    count, _styles, flags, start, _ = struct.unpack_from("<5I", data, off + 8)
    offsets = struct.unpack_from(f"<{count}I", data, off + header)
    base = off + start
    out = []
    for o in offsets:
        p = base + o
        if flags & UTF8_FLAG:
            _, p = _len8(data, p)  # length in UTF-16 units, not needed
            n, p = _len8(data, p)
            out.append(data[p:p + n].decode("utf-8", "replace"))
        else:
            n = struct.unpack_from("<H", data, p)[0]
            p += 2
            if n & 0x8000:
                n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", data, p)[0]
                p += 2
            out.append(data[p:p + 2 * n].decode("utf-16-le", "replace"))
    return out


def _len8(data: bytes, p: int) -> tuple[int, int]:
    n = data[p]
    if n & 0x80:
        return ((n & 0x7F) << 8) | data[p + 1], p + 2
    return n, p + 1


def _manifest(data, at, stride, count, strings, res_ids) -> dict:
    info: dict = {"package": None, "version_code": None, "version_name": None}
    for i in range(count):
        _ns, name, raw, _size, _res0, dtype, value = struct.unpack_from("<IIIHBBI", data, at + i * stride)
        # Compiled manifests often blank the android: attribute names and identify them
        # through the resource map instead.
        key = res_ids[name] if name < len(res_ids) and res_ids[name] in (VERSION_CODE, VERSION_NAME) else strings[name]
        if dtype == TYPE_STRING:
            val: str | int | None = strings[value]
        elif dtype in (TYPE_INT_DEC, TYPE_INT_HEX):
            val = value
        elif raw != NO_STRING:
            val = strings[raw]
        else:
            val = None  # a reference to a resource; not worth resolving
        if key == "package":
            info["package"] = val if isinstance(val, str) else None
        elif key in (VERSION_CODE, "versionCode"):
            try:
                info["version_code"] = int(val) if val is not None else None
            except ValueError:
                pass
        elif key in (VERSION_NAME, "versionName"):
            info["version_name"] = str(val) if val is not None else None
    return info


def describe(info: dict) -> str:
    """'1.2.3 (45)' style label for a version."""
    name, code = info.get("version_name"), info.get("version_code")
    if name and code is not None:
        return f"{name} ({code})"
    return name or (f"build {code}" if code is not None else "unknown version")
