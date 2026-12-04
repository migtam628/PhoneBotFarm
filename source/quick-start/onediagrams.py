from pathlib import Path
HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent / "docs"
import sys
sys.path.insert(0, str(HERE.parent / "setup-guide"))
from diagrams import (svg, text, box, line, phone, NAVY, SLATE, MUTED, BLUE, BLUE_L, RED, RED_L,
                      AMBER, AMBER_L, GREEN, GREEN_L, PURPLE, PURPLE_L, GRAY_L, WHITE)


def rect(x, y, w, h, fill, stroke=None, rx=6, sw=1.5, dash=None):
    s = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"{s}{d}/>'


def hero():
    b = []
    # legend, top left
    for i, (lab, col, dash) in enumerate([("AC power", RED, None), ("12 V DC", AMBER, None),
                                          ("USB", BLUE, None), ("Wi-Fi", PURPLE, "5,4")]):
        lx, ly = 8 + (i // 2) * 86, 14 + (i % 2) * 17
        b.append(line([(lx, ly), (lx + 22, ly)], col, 3 if not dash else 2.5, dash))
        b.append(text(lx + 28, ly + 3.5, lab, 10, SLATE, anchor="start"))
    b.append(box(8, 84, 56, 32, "Wall", tsize=11, fill="#f1f5f9", stroke=MUTED))
    b.append(box(80, 60, 96, 80, "UPS", "APC 600 VA", fill=RED_L, stroke=RED, tsize=12, ssize=10, sub2="battery outlets"))
    b.append(box(206, 8, 132, 44, "Host PC · pf-host", "Ubuntu · adb · scrcpy", fill=BLUE_L, stroke=BLUE, tsize=11.5, ssize=10))
    b.append(box(206, 78, 78, 44, "Smart plug", "remote off/on", fill=GREEN_L, stroke=GREEN, tsize=11, ssize=9.5))
    b.append(box(296, 78, 70, 44, "Hub PSU", "12 V · 10 A", fill=AMBER_L, stroke=AMBER, tsize=11, ssize=9.5))
    b.append(box(206, 132, 160, 34, "Router + Wi-Fi AP", "SSID PF-LAB · VLAN 60", tsize=10.5, ssize=9.5))
    b.append(box(402, 8, 80, 118, "USB hub", "10 ports", fill=BLUE_L, stroke=BLUE, tsize=12, ssize=10, sub2="port N → PF-N"))
    # rack and phones
    b.append(rect(514, 6, 200, 124, "#f8fafc", "#cbd5e1", rx=8))
    b.append(text(614, 22, "Phone rack · PF-01 … PF-10", 10.5, NAVY, weight=600))
    for r in range(2):
        for c in range(5):
            n = r * 5 + c + 1
            b.append(phone(530 + c * 36, 32 + r * 48, 26, 42, f"{n:02d}", 9))
    # wires
    b.append(line([(64, 100), (80, 100)], RED, 3))
    b.append(line([(176, 86), (191, 86), (191, 30), (206, 30)], RED, 3))
    b.append(line([(176, 100), (206, 100)], RED, 3))
    b.append(line([(176, 114), (191, 114), (191, 149), (206, 149)], RED, 3))
    b.append(line([(284, 100), (296, 100)], RED, 3))
    b.append(line([(366, 100), (402, 100)], AMBER, 3))
    b.append(text(384, 93, "12 V", 9.5, AMBER, weight=700))
    b.append(line([(338, 30), (402, 30)], BLUE, 3.5))
    b.append(text(370, 23, "USB 3", 9.5, BLUE, weight=700))
    b.append(line([(482, 52), (514, 52)], BLUE, 3))
    b.append(line([(482, 100), (514, 100)], BLUE, 3))
    b.append(line([(366, 149), (614, 149), (614, 136)], PURPLE, 2.5, "5,4"))
    b.append(text(540, 163, "Wi-Fi for internet only; control runs over USB", 9.5, PURPLE, weight=600))
    return svg(720, 168, "".join(b))


def labels():
    b = []
    # phone back with sticker
    b.append(rect(2, 4, 30, 54, NAVY, rx=6))
    b.append(rect(6, 8, 9, 15, "#1e3a5f", rx=3))
    b.append('<circle cx="10.5" cy="12.5" r="2.2" fill="#64748b"/><circle cx="10.5" cy="19" r="2.2" fill="#64748b"/>')
    b.append(rect(16, 8, 15, 9, "#fde68a", rx=1.5))
    b.append(text(23.5, 14.8, "01", 6.5, NAVY, weight=700))
    # cable with flags at both ends
    b.append(line([(46, 34), (110, 34)], SLATE, 2.5))
    b.append(rect(41, 30.5, 7, 7, SLATE, rx=1))
    b.append(rect(108, 30.5, 7, 7, SLATE, rx=1))
    for fx in (49, 89):
        b.append(rect(fx, 18, 19, 10, "#fde68a", rx=1.5))
        b.append(text(fx + 9.5, 25.5, "01", 6.5, NAVY, weight=700))
    # hub with ports
    b.append(rect(124, 4, 42, 54, BLUE_L, BLUE, rx=5))
    for i in range(3):
        b.append(rect(130, 12 + i * 14, 11, 7, NAVY, rx=1.5))
    b.append(rect(144, 11, 18, 9, "#fde68a", rx=1.5))
    b.append(text(153, 17.8, "1", 6.5, NAVY, weight=700))
    b.append(text(150, 32, "2", 7, NAVY))
    b.append(text(150, 46, "3", 7, NAVY))
    return svg(168, 62, "".join(b))


def settings_phone():
    b = []
    w, h = 118, 176
    b.append(rect(1, 1, w - 2, h - 2, NAVY, rx=14))
    b.append(rect(6, 6, w - 12, h - 12, WHITE, rx=10))
    b.append(text(14, 24, "Settings", 10, NAVY, anchor="start", weight=700))
    rows = [("Battery", "80%", "val"), ("Screen lock", "None", "val"), ("USB debugging", True, "tog"),
            ("adb auth timeout", "Off", "val"), ("Auto updates", False, "tog"), ("Auto restart", False, "tog")]
    y = 30
    for k, v, kind in rows:
        b.append(text(13, y + 15, k, 8.6, NAVY, anchor="start"))
        if kind == "val":
            b.append(text(w - 12, y + 15, v, 8.6, BLUE, anchor="end", weight=700))
        else:
            b.append(rect(w - 34, y + 7, 22, 12, BLUE if v else "#cbd5e1", rx=6))
            cx = w - 18 if v else w - 28
            b.append(f'<circle cx="{cx}" cy="{y + 13}" r="4.6" fill="#fff"/>')
        b.append(line([(12, y + 22), (w - 12, y + 22)], GRAY_L, 1))
        y += 22
    return svg(w, h, "".join(b))


ALL = {"hero": hero, "labels": labels, "settings_phone": settings_phone}
