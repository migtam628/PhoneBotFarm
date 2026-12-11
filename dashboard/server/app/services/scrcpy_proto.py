"""scrcpy v5.0.1 wire format: video packets in, control messages out. Pure bytes, no I/O.

scrcpy's protocol is internal and changes between versions, so everything here follows the
v5.0.1 source (server/.../control/ControlMessageReader.java and device/Streamer.java) and the
version and jar hash are pinned. All integers are big-endian.
"""
from __future__ import annotations

import struct
from typing import NamedTuple

VERSION = "5.0.1"
JAR_SHA256 = "764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536"
CODEC_H264 = 0x68323634          # "h264", the 4 bytes the server sends once, after the device name

# Flag bits in the first u64 of every video packet header
FLAG_SESSION = 1 << 63
FLAG_CONFIG = 1 << 62
FLAG_KEY = 1 << 61
PTS_MASK = (1 << 61) - 1
HEADER = 12                       # u64 ptsAndFlags + u32 size (a session packet is u32 flags, u32 w, u32 h)

# Control message types
TYPE_KEYCODE = 0
TYPE_TEXT = 1
TYPE_TOUCH = 2
TYPE_SCROLL = 3
TYPE_BACK_OR_SCREEN_ON = 4
TYPE_SET_CLIPBOARD = 9
TYPE_RESET_VIDEO = 17

TEXT_MAX = 300                    # INJECT_TEXT_MAX_LENGTH in the server


# ---------- video packets ----------

class Packet(NamedTuple):
    kind: str                     # "session" | "config" | "key" | "delta"
    pts_us: int
    data: bytes
    width: int = 0
    height: int = 0


class PacketParser:
    """Turns the bytes after the codec id into packets. Feed it whatever the socket returned."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> list[Packet]:
        self._buf += chunk
        out: list[Packet] = []
        while len(self._buf) >= HEADER:
            head = struct.unpack_from(">QI", self._buf)
            if head[0] & FLAG_SESSION:
                _, width, height = struct.unpack_from(">III", self._buf)
                del self._buf[:HEADER]
                out.append(Packet("session", 0, b"", width, height))
                continue
            size = head[1]
            if len(self._buf) < HEADER + size:
                break
            data = bytes(self._buf[HEADER:HEADER + size])
            del self._buf[:HEADER + size]
            flags = head[0]
            kind = "config" if flags & FLAG_CONFIG else "key" if flags & FLAG_KEY else "delta"
            out.append(Packet(kind, flags & PTS_MASK, data))
        return out


# ---------- control messages ----------

def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _position(x: int, y: int, w: int, h: int) -> bytes:
    return struct.pack(">iiHH", x, y, w, h)


def touch(action: int, pointer_id: int, x: int, y: int, w: int, h: int,
          pressure: float, buttons: int = 0) -> bytes:
    """Action 0 down, 1 up, 2 move. Pressure 0..1 is a u16 fixed point where 0xffff means 1.0."""
    p = 0xFFFF if pressure >= 1 else int(_clamp(pressure, 0.0, 1.0) * 0x10000)
    return struct.pack(">BBq", TYPE_TOUCH, action, pointer_id) + _position(x, y, w, h) \
        + struct.pack(">Hii", p, 0, buttons)


def scroll(x: int, y: int, w: int, h: int, dx: float, dy: float, buttons: int = 0) -> bytes:
    """dx and dy are in [-16, 16]; the wire value is i16 fixed point with 16 as full scale."""
    def fixed(v: float) -> int:
        return int(_clamp(round(v / 16 * 32768), -32768, 32767))
    return struct.pack(">B", TYPE_SCROLL) + _position(x, y, w, h) + struct.pack(">hhi", fixed(dx), fixed(dy), buttons)


def keycode(action: int, code: int, repeat: int = 0, meta: int = 0) -> bytes:
    return struct.pack(">BBiii", TYPE_KEYCODE, action, code, repeat, meta)


def text(s: str) -> bytes:
    data = s.encode()
    if len(data) > TEXT_MAX:
        raise ValueError(f"text is {len(data)} bytes; scrcpy injects at most {TEXT_MAX} at once")
    return struct.pack(">BI", TYPE_TEXT, len(data)) + data


def set_clipboard(seq: int, s: str, paste: bool) -> bytes:
    data = s.encode()
    return struct.pack(">BqBI", TYPE_SET_CLIPBOARD, seq, 1 if paste else 0, len(data)) + data


def back_or_screen_on(action: int) -> bytes:
    return struct.pack(">BB", TYPE_BACK_OR_SCREEN_ON, action)


def reset_video() -> bytes:
    return bytes([TYPE_RESET_VIDEO])
