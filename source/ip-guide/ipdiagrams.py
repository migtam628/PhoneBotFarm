from pathlib import Path
HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent / "docs"
"""Diagrams for the per-phone public IP guide."""
import sys
sys.path.insert(0, str(HERE.parent / "setup-guide"))
from diagrams import (svg, text, box, line, phone, NAVY, SLATE, MUTED, LINE, BLUE, BLUE_L, RED, RED_L,
                      AMBER, AMBER_L, GREEN, GREEN_L, PURPLE, PURPLE_L, GRAY_L, WHITE)

MONO = "'DejaVu Sans Mono', monospace"


def rect(x, y, w, h, fill, stroke=None, rx=6, sw=1.5, dash=None):
    s = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"{s}{d}/>'


def chip(x, y, w, h, label, fill=WHITE, stroke=SLATE, size=9.5, color=NAVY, weight=600, mono=False):
    fam = f' font-family="{MONO}"' if mono else ""
    return (rect(x, y, w, h, fill, stroke, rx=h / 2, sw=1.2) +
            f'<text x="{x + w / 2}" y="{y + h / 2 + size * 0.36:.1f}" font-size="{size}" fill="{color}" '
            f'text-anchor="middle" font-weight="{weight}"{fam}>{label}</text>')


def mtext(x, y, s, size=10, color=NAVY, anchor="start", weight=400):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
            f'font-weight="{weight}" font-family="{MONO}">{s}</text>')


def badge(cx, cy, n, r=10, fill=BLUE):
    return (f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}" stroke="{WHITE}" stroke-width="2"/>' +
            text(cx, cy + 4, str(n), 11, WHITE, weight=700))


# ------------------------------------------------------------------ 1 now vs goal
def before_after():
    b = []
    labels = [f"PF-{i:02d}" for i in range(1, 11)]
    ys = [38 + i * 18.5 for i in range(10)]
    # left panel
    b.append(rect(0, 0, 352, 236, "#f8fafc", GRAY_L, rx=10))
    b.append(text(176, 22, "Now: all 10 phones share one public IP", 12, NAVY, weight=700))
    for lab, y in zip(labels, ys):
        b.append(line([(76, y + 7), (148, 124)], LINE, 1.2))
    for lab, y in zip(labels, ys):
        b.append(chip(14, y, 62, 14, lab, size=9))
    b.append(box(148, 98, 72, 52, "VyOS", "NAT", fill=WHITE, tsize=12, ssize=10))
    b.append(line([(220, 124), (244, 124)], SLATE, 2, marker="arr"))
    b.append(box(246, 96, 96, 56, "1 public IP", "same for all 10", fill=AMBER_L, stroke=AMBER, tsize=11.5, ssize=9.5))
    # right panel
    ox = 368
    b.append(rect(ox, 0, 352, 236, "#f8fafc", GRAY_L, rx=10))
    b.append(text(ox + 176, 22, "Goal: each phone has its own public IP", 12, NAVY, weight=700))
    for i, (lab, y) in enumerate(zip(labels, ys)):
        b.append(line([(ox + 76, y + 7), (ox + 140, y + 7)], BLUE, 1.4))
        b.append(line([(ox + 200, y + 7), (ox + 236, y + 7)], BLUE, 1.4, marker="arrB"))
        b.append(chip(ox + 14, y, 62, 14, lab, size=9))
        b.append(chip(ox + 238, y, 104, 14, f"Public IP {i + 1}", fill=BLUE_L, stroke=BLUE, size=9, color="#1d4ed8"))
    b.append(rect(ox + 140, 32, 60, 194, WHITE, SLATE, rx=8))
    b.append(text(ox + 170, 126, "VyOS", 12, NAVY, weight=600))
    return svg(720, 236, "".join(b))


# ------------------------------------------------------------------ 2 decision tree
def decision():
    b = []
    cols = [(15, 210), (245, 210), (505, 200)]
    # connectors
    b.append(line([(360, 52), (360, 66), (120, 66), (120, 84)], SLATE, 1.8, marker="arr"))
    b.append(line([(360, 66), (350, 66), (350, 84)], SLATE, 1.8, marker="arr"))
    b.append(line([(360, 66), (605, 66), (605, 84)], SLATE, 1.8, marker="arr"))
    b.append(line([(120, 134), (120, 158)], SLATE, 1.8, marker="arr"))
    b.append(line([(350, 134), (350, 158)], SLATE, 1.8, marker="arr"))
    b.append(line([(605, 134), (605, 158)], SLATE, 1.8, marker="arr"))
    b.append(line([(605, 204), (605, 230)], GREEN, 2, marker="arr"))
    b.append(line([(505, 181), (458, 181)], RED, 2, marker="arr"))
    b.append(text(617, 222, "Yes", 10.5, GREEN, anchor="start", weight=700))
    b.append(text(482, 174, "No", 10.5, RED, weight=700))
    # nodes
    b.append(box(250, 10, 220, 42, "What do your tests need?", fill=GRAY_L, stroke=LINE, tsize=12))
    b.append(box(15, 84, 210, 50, "Real cellular conditions", "like techs in the field", tsize=11, ssize=9.5))
    b.append(box(245, 84, 210, 50, "Addresses that never change", "IP allowlists, audit logs", tsize=11, ssize=9.5))
    b.append(box(505, 84, 200, 50, "A different address per phone", "at no extra cost", tsize=11, ssize=9.5))
    b.append(box(15, 158, 210, 46, "C · SIM in each phone", "section 5", fill=GREEN_L, stroke=GREEN, tsize=11.5, ssize=9.5))
    b.append(box(245, 158, 210, 46, "B · Static IPv4 block", "section 4", fill=PURPLE_L, stroke=PURPLE, tsize=11.5, ssize=9.5))
    b.append(box(505, 158, 200, 46, "Do your servers", "accept IPv6?", fill=AMBER_L, stroke=AMBER, tsize=11, ssize=11))
    b.append(box(525, 232, 160, 42, "A · IPv6", "section 3", fill=BLUE_L, stroke=BLUE, tsize=11.5, ssize=9.5))
    return svg(720, 280, "".join(b))


# ------------------------------------------------------------------ 3 phone settings screens
def _screen(x, y, w, h, crumb, title, rows, hl, n, cap):
    b = [rect(x, y, w, h, NAVY, rx=18), rect(x + 7, y + 7, w - 14, h - 14, WHITE, rx=12)]
    b.append(text(x + 20, y + 24, "9:41", 8.5, MUTED, anchor="start"))
    if crumb:
        b.append(text(x + 18, y + 42, crumb, 9, MUTED, anchor="start"))
    b.append(text(x + 18, y + 60, title, 13, NAVY, anchor="start", weight=700))
    ry = y + 72
    for i, (k, v) in enumerate(rows):
        rh = 34 if (v and len(k) + len(v) > 30) else 26
        if i == hl:
            b.append(rect(x + 11, ry + 1, w - 22, rh - 2, BLUE_L, BLUE, rx=5, sw=1.4))
        if rh == 34:
            b.append(text(x + 18, ry + 14, k, 9.5, NAVY, anchor="start", weight=600 if i == hl else 400))
            b.append(text(x + 18, ry + 27, v, 9, BLUE if i == hl else MUTED, anchor="start"))
        else:
            b.append(text(x + 18, ry + 17, k, 9.5, NAVY, anchor="start", weight=600 if i == hl else 400))
            if v:
                b.append(text(x + w - 18, ry + 17, v, 9, BLUE if i == hl else MUTED, anchor="end",
                              weight=600 if i == hl else 400))
        if i != hl:
            b.append(line([(x + 16, ry + rh), (x + w - 16, ry + rh)], GRAY_L, 1))
        if i == hl:
            b.append(badge(x + w - 2, ry + rh / 2, n))
        ry += rh
    b.append(text(x + w / 2, y + h + 22, cap, 10.5, NAVY, weight=600))
    return "".join(b)


def mac_screens():
    b = []
    b.append(_screen(20, 8, 200, 236, "Settings › Connections", "Wi-Fi",
                     [("Wi-Fi", "On"), ("Current network", ""), ("PF-LAB  ⚙", "Connected"),
                      ("Available networks", ""), ("Home-5G", "")],
                     2, 1, "Tap the gear next to PF-LAB"))
    b.append(_screen(260, 8, 200, 236, "Wi-Fi › PF-LAB", "View more",
                     [("Auto reconnect", "On"), ("IP settings", "DHCP"), ("Proxy", "None"),
                      ("MAC address type", "Phone MAC"), ("Metered network", "Auto")],
                     3, 2, "Set MAC address type to Phone MAC"))
    b.append(_screen(500, 8, 200, 236, "About phone ›", "Status information",
                     [("Phone number", ""), ("Phone Wi-Fi MAC address", "aa:bb:cc:dd:ee:01"),
                      ("Bluetooth address", ""), ("Serial number", "R5CXA1B2C3D")],
                     1, 3, "Write down the Wi-Fi MAC"))
    b.append(line([(226, 126), (254, 126)], SLATE, 2, marker="arr"))
    b.append(line([(466, 126), (494, 126)], SLATE, 2, marker="arr"))
    return svg(720, 276, "".join(b))


# ------------------------------------------------------------------ 4 IPv6 flow
def ipv6_flow():
    b = []
    y0 = 34
    b.append(line([(92, y0 + 26), (118, y0 + 26)], SLATE, 2.5))
    b.append(line([(240, y0 + 26), (268, y0 + 26)], BLUE, 2.5, marker="arrB"))
    b.append(line([(400, y0 + 26), (428, y0 + 26)], PURPLE, 2.5, "6 4", marker="arr"))
    b.append(box(10, y0, 82, 52, "Internet", fill=GRAY_L, stroke=LINE, tsize=11.5))
    b.append(box(118, y0 - 4, 122, 60, "BGW320", "IP passthrough", sub2="hands out a /64", tsize=11.5, ssize=9.5))
    b.append(box(268, y0 - 4, 132, 60, "VyOS", "eth0 asks for the /64", sub2="eth1.60 = prefix::1", fill=BLUE_L, stroke=BLUE, tsize=11.5, ssize=9.5))
    b.append(box(428, y0, 92, 52, "Wi-Fi AP", "SSID PF-LAB", tsize=11, ssize=9.5))
    b.append(text(254, y0 - 12, "DHCPv6-PD", 9.5, BLUE, weight=600))
    b.append(text(414, y0 - 12, "router adverts", 9.5, PURPLE, weight=600))
    chips = [("PF-01", "…:5c3e:9f12:77ab:1e4"), ("PF-02", "…:a91d:3c2:6e50:b7f"), ("PF-03", "…:d204:88e1:19c0:4aa"),
             ("…", ""), ("PF-10", "…:3f7b:c615:2e08:91d")]
    for i, (lab, addr) in enumerate(chips):
        cy = 8 + i * 24
        if lab == "…":
            b.append(text(618, cy + 13, "⋮", 12, SLATE))
            continue
        b.append(line([(520, y0 + 26), (538, y0 + 26), (538, cy + 9), (548, cy + 9)], PURPLE, 1.3, "4 3"))
        b.append(rect(548, cy, 166, 18, WHITE, SLATE, rx=9, sw=1.1))
        b.append(text(570, cy + 12.5, lab, 9, NAVY, weight=700))
        b.append(mtext(592, cy + 12.5, addr, 8, "#1d4ed8"))
    # anatomy
    ay = 150
    b.append(text(10, ay, "How each phone builds its address", 11.5, NAVY, anchor="start", weight=700))
    b.append(rect(10, ay + 10, 300, 34, BLUE_L, BLUE, rx=6))
    b.append(mtext(160, ay + 32, "2600:1700:abcd:1234", 13, "#1d4ed8", anchor="middle", weight=700))
    b.append(rect(314, ay + 10, 300, 34, GREEN_L, GREEN, rx=6))
    b.append(mtext(464, ay + 32, ":5c3e:9f12:77ab:01e4", 13, "#047857", anchor="middle", weight=700))
    b.append(text(160, ay + 62, "The /64 prefix from AT&T, sent by VyOS.", 10, SLATE))
    b.append(text(160, ay + 76, "Same for all ten phones.", 10, SLATE))
    b.append(text(464, ay + 62, "Made up by the phone itself.", 10, SLATE))
    b.append(text(464, ay + 76, "Unique per phone; changes about daily.", 10, SLATE))
    return svg(720, 236, "".join(b))


# ------------------------------------------------------------------ 5 static block
def static_map():
    b = []
    rows = [("PF-01", "192.168.60.11", "203.0.113.1"), ("PF-02", "192.168.60.12", "203.0.113.2"),
            ("PF-03", "192.168.60.13", "203.0.113.3"), None, ("PF-10", "192.168.60.20", "203.0.113.10")]
    ys = [20, 50, 80, 106, 126]
    for r, y in zip(rows, ys):
        if r is None:
            b.append(text(88, y + 6, "⋮", 12, SLATE))
            b.append(text(420, y + 6, "⋮", 12, SLATE))
            continue
        b.append(line([(172, y + 9), (210, y + 9)], SLATE, 1.4))
        b.append(line([(318, y + 9), (356, y + 9)], PURPLE, 1.6, marker="arr"))
        b.append(line([(482, y + 9), (500, y + 9), (500, 82), (520, 82)], PURPLE, 1.4))
        b.append(rect(8, y, 164, 18, WHITE, SLATE, rx=9, sw=1.1))
        b.append(text(30, y + 12.5, r[0], 9, NAVY, weight=700))
        b.append(mtext(54, y + 12.5, r[1], 8.5, SLATE))
        b.append(chip(358, y, 124, 18, r[2], fill=PURPLE_L, stroke=PURPLE, size=9, color="#5b21b6", mono=True))
    b.append(box(210, 14, 108, 136, "VyOS", "1:1 NAT", sub2="rules 11–20", fill=WHITE, tsize=12, ssize=10))
    b.append(box(520, 50, 112, 64, "BGW320", "Public Subnet on", sub2="gateway .14", tsize=11.5, ssize=9.5))
    b.append(line([(632, 82), (652, 82)], SLATE, 2.2, marker="arr"))
    b.append(box(654, 60, 60, 44, "Internet", fill=GRAY_L, stroke=LINE, tsize=10))
    b.append(text(90, 12, "Phone · local IP", 9.5, MUTED, weight=600))
    b.append(text(420, 12, "Its public IP", 9.5, MUTED, weight=600))
    # block anatomy
    ay = 172
    b.append(text(8, ay, "A /28 block = 16 addresses, 13 you can use (example 203.0.113.0/28)", 11, NAVY, anchor="start", weight=700))
    cw = 44
    for i in range(16):
        x = 8 + i * cw
        if i in (0, 15):
            f, s, c = GRAY_L, LINE, MUTED
        elif i <= 10:
            f, s, c = PURPLE_L, PURPLE, "#5b21b6"
        elif i <= 13:
            f, s, c = GREEN_L, GREEN, "#047857"
        else:
            f, s, c = AMBER_L, AMBER, "#b45309"
        b.append(rect(x, ay + 10, cw - 3, 28, f, s, rx=4, sw=1.1))
        b.append(text(x + (cw - 3) / 2, ay + 28, f".{i}", 10, c, weight=700))
    items = [(GRAY_L, LINE, "Network / broadcast (not usable)"), (PURPLE_L, PURPLE, "PF-01 to PF-10"),
             (GREEN_L, GREEN, "Spare"), (AMBER_L, AMBER, "AT&T gateway address")]
    lx = 8
    for f, s, lab in items:
        b.append(rect(lx, ay + 50, 12, 12, f, s, rx=2, sw=1.1))
        b.append(text(lx + 18, ay + 60, lab, 10, SLATE, anchor="start"))
        lx += 34 + len(lab) * 5.6
    return svg(720, 246, "".join(b))


# ------------------------------------------------------------------ 6 SIM
def sim_flow():
    b = []
    px = [210, 280, 350, 470]
    labs = ["PF-01", "PF-02", "PF-03", "PF-10"]
    # USB
    for x in px:
        b.append(line([(130, 150), (150, 150), (150, 196), (x + 15, 196), (x + 15, 172)], BLUE, 2))
    # radio
    for x in px:
        b.append(line([(x + 15, 104), (585, 40)], PURPLE, 1.6, "5 4"))
    b.append(box(10, 112, 120, 60, "Host PC", "adb over USB", sub2="(unchanged)", fill=BLUE_L, stroke=BLUE, tsize=11.5, ssize=9.5))
    for x, l in zip(px, labs):
        b.append(phone(x, 112, 30, 58))
        b.append(text(x + 15, 212, l, 9.5, NAVY, weight=600))
        b.append(chip(x - 6, 90, 42, 13, "SIM", fill=GREEN_L, stroke=GREEN, size=8, color="#047857"))
    b.append(text(420, 146, "⋯", 16, SLATE))
    # tower
    tx = 585
    b.append(line([(tx, 34), (tx - 26, 150)], NAVY, 2.5))
    b.append(line([(tx, 34), (tx + 26, 150)], NAVY, 2.5))
    for yy in (70, 104, 136):
        w = (yy - 34) * 26 / 116
        b.append(line([(tx - w, yy), (tx + w, yy)], NAVY, 1.8))
    b.append(line([(tx - 8, 70), (tx + 13, 104)], NAVY, 1.3))
    b.append(line([(tx + 8, 70), (tx - 13, 104)], NAVY, 1.3))
    for r in (12, 22):
        b.append(f'<path d="M{tx - r},{34 - r * 0.6} A{r},{r} 0 0 1 {tx + r},{34 - r * 0.6}" fill="none" stroke="{PURPLE}" stroke-width="1.8"/>')
    b.append(f'<circle cx="{tx}" cy="34" r="4" fill="{PURPLE}"/>')
    b.append(line([(tx + 30, 120), (640, 120)], SLATE, 2, marker="arr"))
    b.append(box(642, 96, 72, 48, "Carrier", "→ Internet", fill=GRAY_L, stroke=LINE, tsize=11, ssize=9.5))
    b.append(text(296, 40, "Wi-Fi off, mobile data on", 10.5, PURPLE, weight=700))
    b.append(text(296, 56, "cmd wifi set-wifi-enabled disabled", 9.5, SLATE))
    return svg(720, 220, "".join(b))


# ------------------------------------------------------------------ 7 verify
def verify_flow():
    b = []
    y = 14
    b.append(line([(150, y + 28), (196, y + 28)], BLUE, 2.2, marker="arrB"))
    b.append(line([(330, y + 28), (384, y + 28)], PURPLE, 2.2, marker="arr"))
    b.append(line([(530, y + 28), (576, y + 28)], SLATE, 2.2, marker="arr"))
    b.append(box(10, y, 140, 56, "Host PC", "whoami.sh", fill=BLUE_L, stroke=BLUE, tsize=11.5, ssize=9.5))
    b.append(box(196, y, 134, 56, "Phone PF-01", "opens the test URL", tsize=11.5, ssize=9.5))
    b.append(box(384, y, 146, 56, "Your server", "GET /whoami", tsize=11.5, ssize=9.5))
    b.append(box(576, y, 136, 56, "Access log", "one line per phone", fill=GRAY_L, stroke=LINE, tsize=11.5, ssize=9.5))
    b.append(text(173, y + 20, "adb", 9.5, BLUE, weight=600))
    b.append(text(357, y + 20, "own IP", 9.5, PURPLE, weight=600))
    b.append(text(553, y + 20, "logs", 9.5, SLATE, weight=600))
    ly = 86
    b.append(rect(10, ly, 702, 78, "#0f172a", rx=8))
    logs = ["2600:1700:abcd:1234:5c3e:9f12:77ab:1e4   \"GET /whoami?phone=PF-01 HTTP/1.1\" 200",
            "2600:1700:abcd:1234:a91d:3c2:6e50:b7f    \"GET /whoami?phone=PF-02 HTTP/1.1\" 200",
            "2600:1700:abcd:1234:d204:88e1:19c0:4aa   \"GET /whoami?phone=PF-03 HTTP/1.1\" 200"]
    for i, l in enumerate(logs):
        b.append(mtext(24, ly + 22 + i * 18, l, 9.5, "#e2e8f0"))
    b.append(mtext(24, ly + 22 + 3 * 18 - 2, "…  ten different addresses = it works", 9.5, "#7dd3fc"))
    return svg(720, 170, "".join(b))


ALL = {
    "before_after": before_after,
    "decision": decision,
    "mac_screens": mac_screens,
    "ipv6_flow": ipv6_flow,
    "static_map": static_map,
    "sim_flow": sim_flow,
    "verify_flow": verify_flow,
}
