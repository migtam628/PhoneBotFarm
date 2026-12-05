"""Build small APKs for the tests and the demo: a real compiled manifest, no code.

The fake adb reads fake-info.txt from them to know what got installed."""
from __future__ import annotations

import io
import struct
import zipfile

VERSION_CODE, VERSION_NAME = 0x0101021B, 0x0101021C


def _pool(strings: list[str], utf8: bool) -> bytes:
    data, offsets = b"", []
    for s in strings:
        offsets.append(len(data))
        if utf8:
            b = s.encode()
            data += bytes([len(s), len(b)]) + b + b"\0"
        else:
            data += struct.pack("<H", len(s)) + s.encode("utf-16-le") + b"\0\0"
    data += b"\0" * (-len(data) % 4)
    header = 28
    start = header + 4 * len(strings)
    body = struct.pack(f"<{len(strings)}I", *offsets) + data
    return struct.pack("<HHI5I", 0x0001, header, header + len(body), len(strings), 0,
                       0x100 if utf8 else 0, start, 0) + body


def manifest(package: str, code: int, name: str, utf8: bool = False) -> bytes:
    """A compiled AndroidManifest.xml the way aapt2 writes it (android: names via the resource map)."""
    strings = ["versionCode", "versionName", "package", "manifest", "android",
               "http://schemas.android.com/apk/res/android", name, package]
    pool = _pool(strings, utf8)
    resmap = struct.pack("<HHI2I", 0x0180, 8, 16, VERSION_CODE, VERSION_NAME)
    ns_start = struct.pack("<HHIII2I", 0x0100, 16, 24, 1, 0xFFFFFFFF, 4, 5)
    attrs = [  # ns, name, raw, size, res0, type, data
        (5, 0, 0xFFFFFFFF, 8, 0, 0x10, code),
        (5, 1, 6, 8, 0, 0x03, 6),
        (0xFFFFFFFF, 2, 7, 8, 0, 0x03, 7),
    ]
    body = struct.pack("<IIHHHHHH", 0xFFFFFFFF, 3, 20, 20, len(attrs), 0, 0, 0)
    body += b"".join(struct.pack("<IIIHBBI", *a) for a in attrs)
    el_start = struct.pack("<HHIII", 0x0102, 16, 16 + len(body), 1, 0xFFFFFFFF) + body
    el_end = struct.pack("<HHIII2I", 0x0103, 16, 24, 1, 0xFFFFFFFF, 0xFFFFFFFF, 3)
    ns_end = struct.pack("<HHIII2I", 0x0101, 16, 24, 1, 0xFFFFFFFF, 4, 5)
    chunks = pool + resmap + ns_start + el_start + el_end + ns_end
    return struct.pack("<HHI", 0x0003, 8, 8 + len(chunks)) + chunks


def make_apk(package: str = "com.mttech.tech", code: int = 1, name: str = "1.0.0", extra: bytes = b"") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("AndroidManifest.xml", manifest(package, code, name))
        z.writestr("fake-info.txt", f"{package} {code} {name}")  # read by the fake adb
        z.writestr("classes.dex", b"dex\n035\0" + extra)
    return buf.getvalue()
