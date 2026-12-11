"""scrcpy v5.0.1 wire format. Expected bytes are built by hand from the layouts in the v5.0.1 source
(ControlMessageReader.java, Streamer.java), never by calling the encoders under test."""
import struct

import pytest

from app.services import scrcpy_proto as proto


def be(value: int, size: int, signed: bool = False) -> bytes:
    return value.to_bytes(size, "big", signed=signed)


# ---------- constants ----------

def test_pinned_constants():
    assert proto.VERSION == "5.0.1"
    assert proto.CODEC_H264 == 0x68323634
    assert proto.JAR_SHA256 == "764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536"


# ---------- control messages ----------

def test_touch_layout():
    b = proto.touch(0, 3, 540, 1200, 1080, 2400, 1.0)
    assert len(b) == 32 and b[0] == 2 and b[1] == 0
    assert b[2:10] == be(3, 8) and b[10:14] == be(540, 4)
    assert b[14:18] == be(1200, 4) and b[18:20] == be(1080, 2) and b[20:22] == be(2400, 2)
    assert b[22:24] == b"\xff\xff"                       # pressure 1.0
    assert b[24:28] == be(0, 4) and b[28:32] == be(0, 4)  # action button, buttons


def test_touch_up_pressure_zero():
    assert proto.touch(1, 0, 1, 1, 10, 10, 0.0)[22:24] == b"\0\0"


def test_touch_pressure_clamped():
    assert proto.touch(2, 0, 1, 1, 10, 10, 7.0)[22:24] == b"\xff\xff"
    assert proto.touch(2, 0, 1, 1, 10, 10, -1.0)[22:24] == b"\0\0"


def test_touch_buttons_stored():
    assert proto.touch(0, 0, 1, 1, 10, 10, 1.0, buttons=1)[28:32] == be(1, 4)


def test_scroll_layout():
    b = proto.scroll(540, 1200, 1080, 2400, 0.0, 1.0)
    assert len(b) == 21 and b[0] == 3
    assert b[1:5] == be(540, 4) and b[5:9] == be(1200, 4)
    assert b[9:11] == be(1080, 2) and b[11:13] == be(2400, 2)
    assert b[13:15] == be(0, 2, signed=True)             # horizontal
    assert b[15:17] == be(2048, 2, signed=True)          # vertical 1.0 -> 1/16 of full scale
    assert b[17:21] == be(0, 4)


def test_scroll_range_and_clamp():
    def v(dy: float) -> int:
        return int.from_bytes(proto.scroll(0, 0, 10, 10, 0.0, dy)[15:17], "big", signed=True)

    assert v(-16.0) == -32768
    assert v(16.0) == 32767            # +16 would be 32768, one past i16
    assert v(20.0) == 32767            # clamped
    assert v(-99.0) == -32768
    assert v(-1.0) == -2048


def test_keycode_layout():
    assert proto.keycode(0, 4) == bytes([0, 0]) + be(4, 4) + be(0, 4) + be(0, 4)
    assert proto.keycode(1, 66, repeat=2, meta=1) == bytes([0, 1]) + be(66, 4) + be(2, 4) + be(1, 4)
    assert len(proto.keycode(0, 4)) == 14


def test_text_layout_and_limit():
    assert proto.text("abc") == b"\x01" + be(3, 4) + b"abc"
    assert proto.text("é") == b"\x01" + be(2, 4) + "é".encode()   # length is bytes, not characters
    assert len(proto.text("a" * 300)) == 305
    with pytest.raises(ValueError):
        proto.text("a" * 301)


def test_set_clipboard_layout():
    b = proto.set_clipboard(7, "ñandú", True)
    data = "ñandú".encode()
    assert b == b"\x09" + be(7, 8) + b"\x01" + be(len(data), 4) + data
    assert proto.set_clipboard(0, "x", False)[9] == 0


def test_back_or_screen_on_and_reset_video():
    assert proto.back_or_screen_on(0) == b"\x04\x00"
    assert proto.back_or_screen_on(1) == b"\x04\x01"
    assert proto.reset_video() == b"\x11"


# ---------- video packets ----------

SESSION = 1 << 63
CONFIG = 1 << 62
KEY = 1 << 61


def session_packet(w: int, h: int, flags: int = 0) -> bytes:
    return be(0x80000000 | flags, 4) + be(w, 4) + be(h, 4)


def media_packet(flags: int, pts: int, payload: bytes) -> bytes:
    return be(flags | pts, 8) + be(len(payload), 4) + payload


STREAM = (
    session_packet(1080, 2400)
    + media_packet(CONFIG, 0, b"\x00\x00\x00\x01SPSPPS")
    + media_packet(KEY, 1000, b"\x00\x00\x00\x01IDR")
    + media_packet(0, 2000, b"\x00\x00\x00\x01P")
)


def test_parser_session_config_key_delta():
    got = proto.PacketParser().feed(STREAM)
    assert [p.kind for p in got] == ["session", "config", "key", "delta"]
    assert (got[0].width, got[0].height) == (1080, 2400)
    assert got[1].data == b"\x00\x00\x00\x01SPSPPS"
    assert (got[2].pts_us, got[2].data) == (1000, b"\x00\x00\x00\x01IDR")
    assert (got[3].pts_us, got[3].data) == (2000, b"\x00\x00\x00\x01P")


def test_parser_split_reads():
    parser, got = proto.PacketParser(), []
    for i in range(len(STREAM)):
        got += parser.feed(STREAM[i:i + 1])
    assert got == proto.PacketParser().feed(STREAM)
    assert len(got) == 4


def test_parser_holds_partial_packet():
    parser = proto.PacketParser()
    assert parser.feed(STREAM[:5]) == []
    assert parser.feed(STREAM[5:]) != []


def test_parser_session_with_client_resized_flag():
    got = proto.PacketParser().feed(session_packet(720, 1600, flags=1))
    assert [(p.kind, p.width, p.height) for p in got] == [("session", 720, 1600)]


def test_parser_pts_is_low_61_bits():
    big = (1 << 61) - 1
    got = proto.PacketParser().feed(media_packet(KEY, big, b"k") + media_packet(CONFIG | KEY, 5, b"c"))
    assert got[0].kind == "key" and got[0].pts_us == big       # flags never leak into pts_us
    assert got[1].kind == "config" and got[1].pts_us == 5       # config wins if both bits are set


def test_parser_empty_feed():
    assert proto.PacketParser().feed(b"") == []


def test_header_size_is_twelve_bytes():
    # the layout every packet shares: u64 ptsAndFlags, u32 size
    assert struct.calcsize(">QI") == 12
