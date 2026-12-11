"""The fake phone-side scrcpy server must speak v5.0.1 the way the real one does, because every
stream test leans on it. Its control-message reader is written from ControlMessageReader.java and
shares no code with app.services.scrcpy_proto, so these tests also cross-check the encoders."""
import os
import socket
import subprocess
import sys
import time

import pytest

from app.services import scrcpy_proto as proto

JAR = "/data/local/tmp/scrcpy-server-5.0.1.jar"


def adb_cmd(serial: str, *args: str) -> list[str]:
    return [sys.executable, os.environ["ADB"], "-s", serial, *args]


def start_fake(serial: str, version: str = "5.0.1", control: bool = True):
    """Do what the dashboard will: forward a port, then run the server through adb shell."""
    port = int(subprocess.run(adb_cmd(serial, "forward", "tcp:0", "localabstract:scrcpy_00000001"),
                              capture_output=True, text=True, check=True).stdout)
    proc = subprocess.Popen(
        adb_cmd(serial, "shell", f"CLASSPATH={JAR}", "app_process", "/", "com.genymobile.scrcpy.Server", version,
                "scid=00000001", "tunnel_forward=true", "audio=false", f"control={'true' if control else 'false'}",
                "max_fps=30"),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return port, proc


def connect(port: int, wait: float = 10.0) -> socket.socket:
    end = time.time() + wait
    while True:
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=5)
            s.settimeout(10)
            return s
        except OSError:
            if time.time() > end:
                raise
            time.sleep(0.05)


def read_n(s: socket.socket, n: int) -> bytes:
    out = b""
    while len(out) < n:
        chunk = s.recv(n - len(out))
        assert chunk, "socket closed early"
        out += chunk
    return out


def read_packets(s: socket.socket, parser: proto.PacketParser, count: int) -> list[proto.Packet]:
    got: list[proto.Packet] = []
    while len(got) < count:
        got += parser.feed(s.recv(65536))
    return got


def wait_for(fn, wait: float = 5.0):
    end = time.time() + wait
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return fn()


def stop(proc: subprocess.Popen, *socks: socket.socket) -> None:
    for s in socks:
        s.close()
    proc.terminate()
    proc.wait(10)
    for f in (proc.stdout, proc.stderr):
        f.close()


@pytest.fixture(autouse=True)
def fast_clip(monkeypatch):
    monkeypatch.setenv("FAKE_SCRCPY_FPS", "300")


def test_fake_streams_clip_and_records_touch(lab, stream_lab, scrcpy):
    p1 = stream_lab[0]
    port, proc = start_fake(p1)
    video = control = None
    try:
        video = connect(port)
        assert read_n(video, 1) == b"\0"                       # dummy byte, right after the first accept
        control = connect(port)
        assert read_n(video, 64).rstrip(b"\0") == f"fake-{p1}".encode()
        assert int.from_bytes(read_n(video, 4), "big") == proto.CODEC_H264

        packets = read_packets(video, proto.PacketParser(), 36)
        assert [p.kind for p in packets[:3]] == ["session", "config", "key"]
        assert (packets[0].width, packets[0].height) == (144, 256)
        frames = [p for p in packets if p.kind in ("key", "delta")]
        assert [i for i, p in enumerate(frames) if p.kind == "key"][:3] == [0, 10, 20]
        assert all(p.data.startswith(b"\x00\x00\x00\x01") or p.data.startswith(b"\x00\x00\x01")
                   for p in packets[1:])
        assert packets[1].data.count(b"\x00\x00\x01") == 2     # config = SPS + PPS

        control.sendall(proto.touch(0, 3, 72, 128, 144, 256, 1.0))
        want = {"type": "touch", "action": 0, "pointer": 3, "x": 72, "y": 128, "w": 144, "h": 256,
                "pressure": 65535, "buttons": 0}
        assert wait_for(lambda: scrcpy.control(p1))
        assert scrcpy.control(p1)[-1] == want
    finally:
        stop(proc, *(s for s in (video, control) if s))


def test_fake_decodes_every_control_message(lab, stream_lab, scrcpy):
    p1 = stream_lab[0]
    port, proc = start_fake(p1)
    video = control = None
    try:
        video = connect(port)
        control = connect(port)
        read_n(video, 1 + 64 + 4)
        blob = (proto.keycode(0, 4) + proto.text("é") + proto.scroll(10, 20, 144, 256, 0.0, -1.0)
                + proto.set_clipboard(5, "ñandú", True) + proto.back_or_screen_on(0) + proto.reset_video()
                + proto.touch(1, 0, 1, 2, 144, 256, 0.0, buttons=1))
        for i in range(0, len(blob), 7):                       # in odd-sized pieces: framing must not matter
            control.sendall(blob[i:i + 7])
            time.sleep(0.002)
        got = wait_for(lambda: len(scrcpy.control(p1)) >= 7 and scrcpy.control(p1))
        assert got == [
            {"type": "key", "action": 0, "code": 4, "repeat": 0, "meta": 0},
            {"type": "text", "text": "é"},
            {"type": "scroll", "x": 10, "y": 20, "w": 144, "h": 256, "h_raw": 0, "v_raw": -2048, "buttons": 0},
            {"type": "clipboard", "seq": 5, "paste": True, "text": "ñandú"},
            {"type": "back_or_screen_on", "action": 0},
            {"type": "reset_video"},
            {"type": "touch", "action": 1, "pointer": 0, "x": 1, "y": 2, "w": 144, "h": 256,
             "pressure": 0, "buttons": 1},
        ]
    finally:
        stop(proc, *(s for s in (video, control) if s))


def test_fake_rejects_wrong_version(lab, stream_lab):
    _, proc = start_fake(stream_lab[0], version="5.0.0")
    out, err = proc.communicate(timeout=10)
    assert proc.returncode == 1
    text = (out + err).decode()
    assert "5.0.1" in text and "5.0.0" in text and "does not match" in text


def test_fake_rotate_sends_a_new_session_packet(lab, stream_lab, scrcpy):
    p1 = stream_lab[0]
    port, proc = start_fake(p1)
    video = control = None
    try:
        video = connect(port)
        control = connect(port)
        read_n(video, 1 + 64 + 4)
        parser = proto.PacketParser()
        read_packets(video, parser, 3)
        scrcpy.rotate(p1)
        sessions = []
        while not any((p.width, p.height) == (256, 144) for p in sessions):
            sessions += [p for p in read_packets(video, parser, 1) if p.kind == "session"]
        scrcpy.unrotate(p1)
        sessions = []
        while not any((p.width, p.height) == (144, 256) for p in sessions):
            sessions += [p for p in read_packets(video, parser, 1) if p.kind == "session"]
    finally:
        stop(proc, *(s for s in (video, control) if s))


def test_fake_exits_when_unplugged(lab, stream_lab, scrcpy):
    p1 = stream_lab[0]
    port, proc = start_fake(p1)
    video = control = None
    try:
        video = connect(port)
        control = connect(port)
        read_n(video, 1 + 64 + 4)
        (lab["fake"] / "unplugged" / p1).touch()
        assert wait_for(lambda: proc.poll() is not None, 10) is True
        assert proc.returncode != 0
    finally:
        stop(proc, *(s for s in (video, control) if s))


def test_fake_exits_when_the_client_disconnects(lab, stream_lab):
    port, proc = start_fake(stream_lab[0])
    video = connect(port)
    control = connect(port)
    read_n(video, 1 + 64 + 4)
    video.close()
    control.close()
    assert wait_for(lambda: proc.poll() is not None, 10) is True
    stop(proc)


def test_fake_push_sha256_and_forward_remove(lab, stream_lab):
    p1 = stream_lab[0]
    sha = subprocess.run(adb_cmd(p1, "shell", "sha256sum", JAR), capture_output=True, text=True)
    assert sha.returncode != 0 and "No such file" in sha.stdout + sha.stderr
    subprocess.run(adb_cmd(p1, "push", "/tmp/anything.jar", JAR), capture_output=True, check=True)
    sha = subprocess.run(adb_cmd(p1, "shell", "sha256sum", JAR), capture_output=True, text=True, check=True)
    assert sha.stdout.split()[0] == proto.JAR_SHA256 and sha.stdout.split()[1] == JAR
    port = subprocess.run(adb_cmd(p1, "forward", "tcp:0", "localabstract:scrcpy_00000001"),
                          capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(adb_cmd(p1, "forward", "--remove", f"tcp:{port}"), capture_output=True, check=True)
    log = (lab["fake"] / "log").read_text()
    assert f"{p1} push /tmp/anything.jar {JAR}" in log
    assert f"{p1} forward --remove tcp:{port}" in log
