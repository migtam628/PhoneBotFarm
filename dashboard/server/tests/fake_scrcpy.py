"""Fake phone-side scrcpy v5.0.1 server for the tests and the browser check. No phones needed.

fake_adb.py calls serve() when the dashboard runs `adb shell ... app_process / com.genymobile.scrcpy.Server`.
It follows the v5.0.1 source (DesktopConnection.open in forward mode, Streamer, ControlMessageReader)
and imports nothing from the dashboard, so it is an independent check on the dashboard's own encoders.

Order on the wire (forward mode): the client connects the video socket, the server sends one dummy
byte; the client connects the control socket; the server sends the 64-byte device name on the video
socket, then the 4-byte codec id, then packets. Control messages come back on the control socket and
are appended, decoded, as JSON lines to $FAKE/scrcpy/SERIAL.control.jsonl.

Test hooks (files under $FAKE): scrcpy/SERIAL.rotate makes the phone report 256x144 instead of 144x256;
unplugged/SERIAL makes the server exit like a dead phone;
scrcpy/SERIAL.die makes it print that file's text and exit at once, like a crash at startup. FAKE_SCRCPY_FPS overrides the frame rate; FAKE_SCRCPY_START_DELAY (seconds) makes the phone slow to send its first picture, like a busy CI machine; FAKE_SCRCPY_RECORD_DELAY (seconds) makes it slow to write down each control message it received, so a test that looks at the record without waiting for it fails every time instead of now and then.
"""
from __future__ import annotations

import json
import os
import select
import socket
import struct
import sys
import threading
import time
from pathlib import Path

F = Path(os.environ["FAKE"])
VERSION = "5.0.1"
CODEC_ID = struct.pack(">I", 0x68323634)
DEVICE_NAME_LENGTH = 64
PORTRAIT, LANDSCAPE = (144, 256), (256, 144)
SESSION, CONFIG, KEY = 1 << 63, 1 << 62, 1 << 61
START_CODE = b"\x00\x00\x01"


# ---------- the clip ----------

def _nals(data: bytes) -> list[tuple[int, bytes]]:
    """Split Annex B into (nal type, bytes including its start code)."""
    starts, i = [], 0
    while (j := data.find(START_CODE, i)) >= 0:
        starts.append(j - 1 if j > 0 and data[j - 1] == 0 else j)
        i = j + 3
    out = []
    for n, s in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(data)
        chunk = data[s:end]
        out.append((chunk[chunk.index(START_CODE) + 3] & 31, chunk))
    return out


def clip() -> tuple[bytes, list[tuple[bool, bytes]]]:
    """(config packet payload, [(is_key, access unit without SPS/PPS)])."""
    units: list[list[tuple[int, bytes]]] = []
    cur: list[tuple[int, bytes]] = []
    have_slice = False
    for t, b in _nals((F / "clip.h264").read_bytes()):
        if (t in (6, 7, 8, 9) and have_slice) or (t in (1, 5) and have_slice):
            units.append(cur)
            cur, have_slice = [], False
        cur.append((t, b))
        have_slice = have_slice or t in (1, 5)
    if cur:
        units.append(cur)
    config = b"".join(b for t, b in units[0] if t in (7, 8))
    return config, [(any(t == 5 for t, _ in u), b"".join(b for t, b in u if t not in (7, 8))) for u in units]


# ---------- control messages (decoded the way ControlMessageReader.java reads them) ----------

def _read_n(sock: socket.socket, n: int) -> bytes:
    out = b""
    while len(out) < n:
        chunk = sock.recv(n - len(out))
        if not chunk:
            raise EOFError
        out += chunk
    return out


def _record(serial: str, msg: dict) -> None:
    time.sleep(float(os.environ.get("FAKE_SCRCPY_RECORD_DELAY") or 0))
    path = F / "scrcpy" / f"{serial}.control.jsonl"
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(msg, ensure_ascii=False) + "\n")


def _control_loop(sock: socket.socket, serial: str) -> None:
    try:
        while True:
            t = _read_n(sock, 1)[0]
            if t == 0:
                action, code, repeat, meta = struct.unpack(">Biii", _read_n(sock, 13))
                msg = {"type": "key", "action": action, "code": code, "repeat": repeat, "meta": meta}
            elif t == 1:
                (n,) = struct.unpack(">I", _read_n(sock, 4))
                msg = {"type": "text", "text": _read_n(sock, n).decode()}
            elif t == 2:
                action, pointer, x, y, w, h, pressure, _button, buttons = struct.unpack(">BqiiHHHii", _read_n(sock, 31))
                msg = {"type": "touch", "action": action, "pointer": pointer, "x": x, "y": y, "w": w, "h": h,
                       "pressure": pressure, "buttons": buttons}
            elif t == 3:
                x, y, w, h, hs, vs, buttons = struct.unpack(">iiHHhhi", _read_n(sock, 20))
                msg = {"type": "scroll", "x": x, "y": y, "w": w, "h": h, "h_raw": hs, "v_raw": vs, "buttons": buttons}
            elif t == 4:
                msg = {"type": "back_or_screen_on", "action": _read_n(sock, 1)[0]}
            elif t == 8:
                msg = {"type": "get_clipboard", "copy_key": _read_n(sock, 1)[0]}
            elif t == 9:
                seq, paste, n = struct.unpack(">qBI", _read_n(sock, 13))
                msg = {"type": "clipboard", "seq": seq, "paste": bool(paste), "text": _read_n(sock, n).decode()}
            elif t == 10:
                msg = {"type": "display_power", "on": bool(_read_n(sock, 1)[0])}
            elif t == 17:
                msg = {"type": "reset_video"}
            elif t in (5, 6, 7, 11, 15, 19, 20):
                msg = {"type": "empty", "id": t}
            else:
                return                                    # unknown type: the real reader stops too
            _record(serial, msg)
    except (EOFError, OSError):
        pass


# ---------- the server ----------

def _accept(srv: socket.socket, serial: str, wait: float = 60.0) -> socket.socket | None:
    end = time.time() + wait
    while time.time() < end:
        if (F / "unplugged" / serial).exists():
            return None
        try:
            conn, _ = srv.accept()
            conn.settimeout(None)
            return conn
        except socket.timeout:
            pass
    return None


def serve(serial: str, version: str, options: dict[str, str]) -> int:
    if version != VERSION:
        sys.stderr.write(f"The server version ({VERSION}) does not match the client ({version})\n")
        sys.stderr.flush()
        return 1
    die = F / "scrcpy" / f"{serial}.die"
    if die.is_file():       # a crash at startup: the shell prints "Aborted" when the process gets SIGABRT
        says = die.read_text().strip()
        sys.stdout.write(says + "\n")
        sys.stdout.flush()
        return 134 if says == "Aborted" else 1
    try:
        port = int((F / "scrcpy" / f"{serial}.port").read_text())
    except (OSError, ValueError):
        sys.stderr.write("fake scrcpy: no adb forward was made for this phone\n")
        return 1
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", port))
    srv.listen(4)
    srv.settimeout(0.2)
    video = control = None
    try:
        video = _accept(srv, serial)
        if video is None:
            return 1
        if options.get("send_dummy_byte", "true") != "false":
            video.sendall(b"\0")
        if options.get("control", "true") != "false":
            control = _accept(srv, serial)
            if control is None:
                return 1
            threading.Thread(target=_control_loop, args=(control, serial), daemon=True).start()
        srv.close()
        video.sendall(f"fake-{serial}".encode().ljust(DEVICE_NAME_LENGTH, b"\0"))
        video.sendall(CODEC_ID)
        return _stream(video, serial, options)
    except (BrokenPipeError, ConnectionError, OSError):
        return 0
    finally:
        for s in (video, control, srv):
            if s:
                try:
                    s.close()
                except OSError:
                    pass


def _stream(video: socket.socket, serial: str, options: dict[str, str]) -> int:
    config, units = clip()
    interval = 1 / float(os.environ.get("FAKE_SCRCPY_FPS") or options.get("max_fps") or 30)
    size, i = PORTRAIT, 0

    def session() -> bytes:
        return struct.pack(">III", 0x80000000, *size)

    def packet(flags: int, pts: int, payload: bytes) -> bytes:
        return struct.pack(">QI", flags | pts, len(payload)) + payload

    time.sleep(float(os.environ.get("FAKE_SCRCPY_START_DELAY") or 0))
    video.sendall(session() + packet(CONFIG, 0, config))
    while True:
        if (F / "unplugged" / serial).exists():
            return 1
        want = LANDSCAPE if (F / "scrcpy" / f"{serial}.rotate").exists() else PORTRAIT
        if want != size:                       # like the real encoder after a rotation: new session, config, key
            size, i = want, 0
            video.sendall(session() + packet(CONFIG, 0, config))
        if select.select([video], [], [], 0)[0] and not video.recv(4096):
            return 0                           # the dashboard closed the video socket
        is_key, payload = units[i % len(units)]
        video.sendall(packet(KEY if is_key else 0, (i * 1_000_000) // 30, payload))
        i += 1
        time.sleep(interval)
