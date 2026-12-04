"""SVG diagrams for the phone farm guide."""

NAVY = "#0b1f3a"
SLATE = "#475569"
MUTED = "#64748b"
LINE = "#94a3b8"
BLUE = "#2563eb"
BLUE_L = "#dbeafe"
RED = "#dc2626"
RED_L = "#fee2e2"
AMBER = "#d97706"
AMBER_L = "#fef3c7"
GREEN = "#059669"
GREEN_L = "#d1fae5"
PURPLE = "#7c3aed"
PURPLE_L = "#ede9fe"
GRAY_L = "#e2e8f0"
WHITE = "#ffffff"

FONT = "Inter, 'DejaVu Sans', sans-serif"


def svg(w, h, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="100%" font-family="{FONT}">'
        '<defs>'
        f'<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{SLATE}"/></marker>'
        f'<marker id="arrB" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{BLUE}"/></marker>'
        f'<marker id="arrA" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#0ea5e9"/></marker>'
        '</defs>'
        f'{body}</svg>'
    )


def text(x, y, s, size=11, color=NAVY, anchor="middle", weight=400, italic=False):
    st = ' font-style="italic"' if italic else ""
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
            f'text-anchor="{anchor}" font-weight="{weight}"{st}>{s}</text>')


def box(x, y, w, h, title, sub=None, fill=WHITE, stroke=SLATE, tsize=12, ssize=10.5, sub2=None, rx=8):
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>']
    lines = 1 + (1 if sub else 0) + (1 if sub2 else 0)
    total = tsize + (ssize + 3) * (lines - 1)
    ty = y + h / 2 - total / 2 + tsize * 0.85
    out.append(text(x + w / 2, ty, title, tsize, NAVY, weight=600))
    if sub:
        ty += ssize + 4
        out.append(text(x + w / 2, ty, sub, ssize, SLATE))
    if sub2:
        ty += ssize + 3
        out.append(text(x + w / 2, ty, sub2, ssize, SLATE))
    return "".join(out)


def line(pts, color=SLATE, width=2, dash=None, marker=None):
    d = " ".join(f"{x},{y}" for x, y in pts)
    da = f' stroke-dasharray="{dash}"' if dash else ""
    mk = f' marker-end="url(#{marker})"' if marker else ""
    return (f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="{width}" '
            f'stroke-linejoin="round" stroke-linecap="round"{da}{mk}/>')


def phone(x, y, w, h, label=None, lsize=9.5, fill=NAVY):
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{min(w, h) * 0.18:.1f}" fill="{fill}"/>',
           f'<rect x="{x + w * 0.1:.1f}" y="{y + h * 0.08:.1f}" width="{w * 0.8:.1f}" height="{h * 0.8:.1f}" rx="2" fill="#1e3a5f"/>']
    if label:
        out.append(text(x + w / 2, y + h / 2 + lsize * 0.35, label, lsize, WHITE, weight=600))
    return "".join(out)


def legend(x, y, items, gap=150):
    out = []
    for i, (label, color, dash) in enumerate(items):
        lx = x + i * gap
        out.append(line([(lx, y), (lx + 28, y)], color, 3 if not dash else 2.5, dash))
        out.append(text(lx + 36, y + 4, label, 10.5, SLATE, anchor="start"))
    return "".join(out)


# ---------------------------------------------------------------- Figure 1
def system_overview():
    b = []
    # wires first
    b.append(line([(100, 52), (140, 52)], SLATE, 2.5))
    b.append(line([(250, 52), (290, 52)], SLATE, 2.5))
    b.append(line([(400, 52), (440, 52)], SLATE, 2.5))
    b.append(line([(345, 76), (345, 150)], SLATE, 2.5))
    b.append(line([(318, 76), (318, 112), (195, 112), (195, 150)], SLATE, 2.5))
    b.append(line([(400, 180), (440, 180)], BLUE, 4))
    for yy, ty in [(166, 150), (180, 205), (194, 260)]:
        b.append(line([(560, yy), (578, yy), (578, ty), (596, ty)], BLUE, 2.5))
    b.append(line([(560, 52), (655, 52), (655, 108)], PURPLE, 2.5, "6 5"))
    b.append(line([(345, 262), (345, 210)], RED, 2.5))
    b.append(line([(500, 262), (500, 210)], RED, 2.5))
    b.append(line([(258, 285), (290, 285)], RED, 2.5))
    # nodes
    b.append(box(10, 30, 90, 44, "Internet", fill=GRAY_L, stroke=LINE))
    b.append(box(140, 28, 110, 48, "Router", "VyOS", fill=WHITE))
    b.append(box(290, 28, 110, 48, "Switch", "Cisco 2960"))
    b.append(box(440, 28, 120, 48, "Wi-Fi AP", "SSID PF-LAB"))
    b.append(box(140, 150, 110, 52, "Your laptop", "browser → STF", sub2="or Tailscale"))
    b.append(box(290, 150, 110, 60, "Host PC", "Ubuntu · adb", sub2="STF · scripts", fill=BLUE_L, stroke=BLUE))
    b.append(box(440, 150, 120, 60, "Powered USB hub", "10 ports · 120 W", fill=BLUE_L, stroke=BLUE))
    b.append(box(290, 262, 270, 46, "UPS · APC BE600M1", "battery backup for host, hub and network", fill=RED_L, stroke=RED))
    b.append(box(178, 266, 80, 38, "Wall", fill=GRAY_L, stroke=LINE, tsize=11))
    # rack
    b.append(f'<rect x="590" y="108" width="125" height="200" rx="8" fill="#f1f5f9" stroke="{SLATE}" stroke-width="1.5"/>')
    b.append(text(652, 126, "Phone rack", 11.5, NAVY, weight=600))
    n = 1
    for r in range(2):
        for c in range(5):
            px = 600 + c * 22.5
            py = 138 + r * 78
            b.append(phone(px, py, 17, 34))
            b.append(text(px + 8.5, py + 47, f"{n:02d}", 9.5, SLATE))
            n += 1
    b.append(text(652, 297, "PF-01 … PF-10", 10.5, SLATE))
    # labels on wires
    b.append(text(420, 172, "USB", 10, BLUE, weight=600))
    b.append(text(608, 46, "Wi-Fi (VLAN 60)", 10, PURPLE, anchor="middle"))
    b.append(legend(20, 330, [("Ethernet", SLATE, None), ("USB data + power", BLUE, None),
                              ("Wi-Fi", PURPLE, "6 5"), ("AC power", RED, None)], gap=165))
    return svg(720, 342, "".join(b))


# ---------------------------------------------------------------- Roadmap
def roadmap():
    steps = [("1", "Buy"), ("2", "Assemble"), ("3", "Safety"), ("4", "Host PC"),
             ("5", "Phones"), ("6", "Verify"), ("7", "Dashboard"), ("8", "Automate")]
    b = []
    w, h, gap = 86, 58, 3
    for i, (num, label) in enumerate(steps):
        x = 4 + i * (w + gap)
        tip = 12
        pts = [(x, 4), (x + w - tip, 4), (x + w, 4 + h / 2), (x + w - tip, 4 + h), (x, 4 + h)]
        if i > 0:
            pts.append((x + tip, 4 + h / 2))
        fill = NAVY if i % 2 == 0 else "#1e3a8a"
        b.append('<polygon points="' + " ".join(f"{a},{c}" for a, c in pts) + f'" fill="{fill}"/>')
        cx = x + w / 2 + (4 if i > 0 else -2)
        b.append(text(cx, 28, num, 15, "#93c5fd", weight=700))
        b.append(text(cx, 46, label, 10.5, WHITE, weight=600))
    return svg(720, 66, "".join(b))


# ---------------------------------------------------------------- Figure 2: wiring
def wiring():
    b = []
    ports = [118 + i * 19 for i in range(10)]
    # AC lines (battery bus at x=222)
    b.append(line([(80, 182), (105, 182)], RED, 3))
    b.append(line([(197, 172), (222, 172), (222, 53), (240, 53)], RED, 2.5))
    b.append(line([(222, 112), (240, 112)], RED, 2.5))
    b.append(line([(222, 172), (240, 172)], RED, 2.5))
    b.append(line([(197, 218), (222, 218), (222, 270), (240, 270)], RED, 2.5))
    b.append(line([(350, 172), (380, 172)], RED, 2.5))
    b.append(line([(460, 172), (500, 172)], AMBER, 3.5))
    # USB upstream
    b.append(line([(350, 53), (545, 53), (545, 92)], BLUE, 4))
    # hub ports to phones (straight runs)
    for py in ports:
        b.append(line([(590, py), (630, py)], BLUE, 1.8))
    # boxes
    b.append(box(8, 160, 72, 44, "Wall", "outlet", fill=GRAY_L, stroke=LINE, tsize=11.5))
    b.append(f'<rect x="105" y="112" width="100" height="134" rx="8" fill="{RED_L}" stroke="{RED}" stroke-width="1.5"/>')
    b.append(text(155, 132, "UPS", 12.5, NAVY, weight=700))
    b.append(text(155, 147, "600 VA / 330 W", 10, SLATE))
    b.append(f'<rect x="113" y="154" width="84" height="36" rx="5" fill="{WHITE}" stroke="{RED}" stroke-width="1"/>')
    b.append(text(155, 169, "Battery", 10.5, NAVY, weight=600))
    b.append(text(155, 182, "outlets", 10.5, NAVY, weight=600))
    b.append(f'<rect x="113" y="200" width="84" height="36" rx="5" fill="{WHITE}" stroke="{LINE}" stroke-width="1"/>')
    b.append(text(155, 215, "Surge-only", 10.5, SLATE, weight=600))
    b.append(text(155, 228, "outlets", 10.5, SLATE, weight=600))
    b.append(box(240, 30, 110, 46, "Host PC", "~10–25 W"))
    b.append(box(240, 92, 110, 40, "Router / switch", "+ AP", tsize=11))
    b.append(box(240, 150, 110, 44, "Smart plug", "remote power-cycle", fill=GREEN_L, stroke=GREEN, tsize=11.5))
    b.append(box(240, 250, 110, 40, "USB charger", "→ cooling fan", tsize=11))
    b.append(box(380, 150, 80, 44, "Hub PSU", "12 V · 10 A", fill=AMBER_L, stroke=AMBER, tsize=11.5))
    b.append(f'<rect x="500" y="92" width="90" height="214" rx="8" fill="{BLUE_L}" stroke="{BLUE}" stroke-width="1.5"/>')
    b.append(text(533, 200, "USB", 12, NAVY, weight=700))
    b.append(text(533, 215, "hub", 12, NAVY, weight=700))
    for i, py in enumerate(ports):
        b.append(f'<rect x="578" y="{py - 4}" width="12" height="8" rx="1.5" fill="{BLUE}"/>')
        b.append(text(572, py + 3.5, str(i + 1), 9.5, NAVY, anchor="end", weight=600))
    for i, py in enumerate(ports):
        b.append(f'<rect x="630" y="{py - 8}" width="62" height="16" rx="3" fill="{NAVY}"/>')
        b.append(text(661, py + 3.5, f"PF-{i + 1:02d}", 9.5, WHITE, weight=600))
    # labels
    b.append(text(447, 45, "USB 3 upstream (rear port)", 10.5, BLUE, weight=600))
    b.append(text(480, 164, "12 V", 10, AMBER, weight=700))
    b.append(text(712, 326, "1 ft cables · hub port N → phone PF-N", 10.5, SLATE, anchor="end"))
    b.append(legend(20, 326, [("AC power", RED, None), ("12 V DC", AMBER, None), ("USB", BLUE, None)], gap=130))
    return svg(720, 336, "".join(b))


# ---------------------------------------------------------------- Figure 3: power budget
def power_budget():
    rows = [("Phones (10)", 30, 105), ("Host PC", 10, 25), ("Wi-Fi AP", 8, 13), ("Cooling fan", 3, 5)]
    x0, scale = 150, 1.55
    b = []
    # grid
    for v in range(0, 351, 50):
        gx = x0 + v * scale
        b.append(f'<line x1="{gx}" y1="20" x2="{gx}" y2="228" stroke="{GRAY_L}" stroke-width="1"/>')
        b.append(text(gx, 244, f"{v} W", 10, MUTED))
    y = 30
    for name, typ, worst in rows:
        b.append(text(x0 - 10, y + 15, name, 11, NAVY, anchor="end", weight=600))
        b.append(f'<rect x="{x0}" y="{y}" width="{worst * scale}" height="22" rx="3" fill="{BLUE_L}" stroke="{BLUE}" stroke-width="1"/>')
        b.append(f'<rect x="{x0}" y="{y}" width="{typ * scale}" height="22" rx="3" fill="{BLUE}"/>')
        lx = x0 + max(worst, 124) * scale + 6
        b.append(text(lx, y + 15, f"{typ} / {worst} W", 10.5, SLATE, anchor="start"))
        y += 34
    # total
    tt, tw = sum(r[1] for r in rows), sum(r[2] for r in rows)
    b.append(f'<line x1="20" y1="{y - 4}" x2="700" y2="{y - 4}" stroke="{LINE}" stroke-width="1"/>')
    y += 4
    b.append(text(x0 - 10, y + 15, "Total", 11.5, NAVY, anchor="end", weight=700))
    b.append(f'<rect x="{x0}" y="{y}" width="{tw * scale}" height="22" rx="3" fill="{BLUE_L}" stroke="{NAVY}" stroke-width="1.2"/>')
    b.append(f'<rect x="{x0}" y="{y}" width="{tt * scale}" height="22" rx="3" fill="{NAVY}"/>')
    b.append(text(x0 + tw * scale + 6, y + 15, f"≈{tt} / {tw} W", 10.5, NAVY, anchor="start", weight=600))
    # limits
    hx = x0 + 120 * scale
    b.append(f'<line x1="{hx}" y1="22" x2="{hx}" y2="60" stroke="{AMBER}" stroke-width="2" stroke-dasharray="5 4"/>')
    b.append(text(hx + 4, 18, "Hub PSU limit 120 W (phones only)", 10, AMBER, anchor="start", weight=600))
    ux = x0 + 330 * scale
    b.append(f'<line x1="{ux}" y1="22" x2="{ux}" y2="228" stroke="{RED}" stroke-width="2" stroke-dasharray="5 4"/>')
    b.append(text(ux - 4, 18, "UPS limit 330 W", 10, RED, anchor="end", weight=600))
    # key
    b.append(f'<rect x="150" y="256" width="14" height="10" fill="{BLUE}"/>')
    b.append(text(170, 265, "Typical (screens mostly off, battery capped at 80%)", 10.5, SLATE, anchor="start"))
    b.append(f'<rect x="460" y="256" width="14" height="10" fill="{BLUE_L}" stroke="{BLUE}"/>')
    b.append(text(480, 265, "Worst case (all charging at once)", 10.5, SLATE, anchor="start"))
    return svg(720, 274, "".join(b))


# ---------------------------------------------------------------- Figure 4: rack layout
def rack_layout():
    b = []
    # FRONT VIEW
    b.append(text(200, 18, "FRONT VIEW", 11, MUTED, weight=700))
    # fan
    b.append(f'<rect x="14" y="70" width="34" height="80" rx="6" fill="{GREEN_L}" stroke="{GREEN}" stroke-width="1.5"/>')
    b.append(f'<circle cx="31" cy="92" r="12" fill="none" stroke="{GREEN}" stroke-width="1.5"/>')
    b.append(f'<circle cx="31" cy="128" r="12" fill="none" stroke="{GREEN}" stroke-width="1.5"/>')
    b.append(text(31, 166, "Fan", 10.5, GREEN, weight=600))
    # airflow arrows
    for yy in (82, 110, 138):
        b.append(line([(52, yy), (78, yy)], "#0ea5e9", 2, marker="arrA"))
    # rack base & frame
    b.append(f'<rect x="80" y="150" width="318" height="12" rx="3" fill="{SLATE}"/>')
    b.append(f'<rect x="80" y="56" width="5" height="96" fill="{LINE}"/>')
    b.append(f'<rect x="393" y="56" width="5" height="96" fill="{LINE}"/>')
    for i in range(10):
        x = 90 + i * 30.5
        b.append(phone(x, 66, 24, 84))
        b.append(text(x + 12, 112, f"{i + 1:02d}", 10, WHITE, weight=700))
        b.append(line([(x + 12, 150), (x + 12, 178)], BLUE, 1.6))
    b.append(f'<rect x="88" y="178" width="302" height="26" rx="5" fill="{BLUE_L}" stroke="{BLUE}" stroke-width="1.5"/>')
    b.append(text(239, 196, "USB hub (behind or under the rack) · port N → PF-N", 10.5, NAVY, weight=600))
    b.append(text(239, 225, "Label each phone, both cable ends and the hub port", 10.5, SLATE))
    b.append(line([(118, 40), (118, 62)], SLATE, 1.2, marker="arr"))
    b.append(text(122, 38, "PF-01 sticker on the back, top corner", 10, SLATE, anchor="start"))

    # TOP VIEW
    ox = 440
    b.append(text(ox + 140, 18, "TOP VIEW · AIRFLOW", 11, MUTED, weight=700))
    b.append(f'<rect x="{ox + 40}" y="44" width="222" height="124" rx="6" fill="#f8fafc" stroke="{LINE}" stroke-width="1.5"/>')
    b.append(text(ox + 151, 60, "BACK", 9.5, MUTED, weight=700))
    b.append(text(ox + 151, 160, "FRONT (screens)", 9.5, MUTED, weight=700))
    b.append(f'<rect x="{ox}" y="62" width="28" height="88" rx="5" fill="{GREEN_L}" stroke="{GREEN}" stroke-width="1.5"/>')
    b.append(text(ox + 14, 182, "Fan", 10.5, GREEN, weight=600))
    for yy in (80, 132):
        b.append(line([(ox + 32, yy), (ox + 254, yy)], "#0ea5e9", 1.6, "4 4", marker="arrA"))
    for i in range(10):
        x = ox + 52 + i * 20.5
        b.append(f'<rect x="{x}" y="100" width="15" height="12" rx="2" fill="{NAVY}"/>')
    b.append(text(ox + 151, 198, "Leave 1–2 cm between phones so air", 10.5, SLATE))
    b.append(text(ox + 151, 212, "reaches both faces of every phone", 10.5, SLATE))
    return svg(720, 236, "".join(b))


# ---------------------------------------------------------------- Figure 5: network
def network():
    b = []
    b.append(line([(90, 58), (130, 58)], SLATE, 2.5))
    b.append(line([(270, 58), (320, 58)], SLATE, 4))
    b.append(text(295, 50, "trunk", 10, SLATE))
    b.append(line([(440, 58), (500, 58)], SLATE, 4))
    b.append(text(470, 50, "trunk", 10, SLATE))
    b.append(line([(380, 88), (380, 172)], SLATE, 2.5))
    b.append(line([(350, 88), (350, 126), (220, 126), (220, 172)], SLATE, 2.5))
    b.append(line([(600, 88), (600, 166)], PURPLE, 2.5, "6 5"))
    b.append(line([(440, 205), (500, 205)], BLUE, 3.5))
    b.append(text(470, 197, "USB", 10, BLUE, weight=600))
    b.append(box(10, 36, 80, 44, "Internet", fill=GRAY_L, stroke=LINE))
    b.append(box(130, 28, 140, 60, "VyOS router", "VLAN 50 · 192.168.50.0/24", sub2="VLAN 60 · 192.168.60.0/24", ssize=10))
    b.append(box(320, 28, 120, 60, "Switch", "Cisco 2960"))
    b.append(box(500, 28, 200, 60, "Access point", "SSID “Home” → VLAN 50", sub2="SSID “PF-LAB” → VLAN 60", ssize=10.5))
    b.append(box(150, 172, 140, 58, "Laptop", "VLAN 50", sub2="or remote via Tailscale"))
    b.append(box(320, 172, 120, 58, "Host PC", "VLAN 50", sub2="access port", fill=BLUE_L, stroke=BLUE))
    b.append(f'<rect x="500" y="166" width="200" height="78" rx="8" fill="{PURPLE_L}" stroke="{PURPLE}" stroke-width="1.5"/>')
    for i in range(10):
        b.append(phone(512 + i * 18.2, 176, 13, 24))
    b.append(text(600, 218, "10 phones on VLAN 60", 11.5, NAVY, weight=600))
    b.append(text(600, 234, "DHCP .100 – .200", 10.5, SLATE))
    # rules
    b.append(f'<rect x="10" y="258" width="690" height="50" rx="8" fill="#f8fafc" stroke="{LINE}" stroke-width="1"/>')
    b.append(text(24, 278, "Firewall:", 11, NAVY, anchor="start", weight=700))
    b.append(text(92, 278, "VLAN 60 → internet", 11, NAVY, anchor="start"))
    b.append(text(212, 278, "ALLOW", 11, GREEN, anchor="start", weight=700))
    b.append(text(270, 278, "VLAN 60 → VLAN 50 (your LAN)", 11, NAVY, anchor="start"))
    b.append(text(452, 278, "BLOCK", 11, RED, anchor="start", weight=700))
    b.append(text(510, 278, "VLAN 50 → VLAN 60", 11, NAVY, anchor="start"))
    b.append(text(628, 278, "ALLOW", 11, GREEN, anchor="start", weight=700))
    b.append(text(24, 297, "Phones get internet but can’t see your other devices. Your LAN can still reach them (Wi-Fi ADB, admin).", 10.5, SLATE, anchor="start"))
    return svg(720, 316, "".join(b))


# ---------------------------------------------------------------- Figure 6: software stack
def software_stack():
    b = []
    def band(y, h, fill, stroke, title, sub):
        return (f'<rect x="20" y="{y}" width="640" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
                + text(340, y + h / 2 - 2, title, 12, NAVY, weight=700) + text(340, y + h / 2 + 13, sub, 10.5, SLATE))
    b.append(band(10, 44, PURPLE_L, PURPLE, "Your scripts and job runner", "Python · one worker per phone · cron or systemd timers"))
    for i, (t, s1, s2) in enumerate([("scrcpy", "view and control", "one phone at a time"),
                                     ("STF dashboard", "all phones in", "a web browser"),
                                     ("uiautomator2 / Appium", "automation API", "tap, type, read screen")]):
        x = 20 + i * 216
        b.append(box(x, 68, 208, 62, t, s1, sub2=s2, fill=BLUE_L, stroke=BLUE))
    b.append(band(144, 42, GREEN_L, GREEN, "adb server on the host", "one adb version for everything · port 5037"))
    b.append(band(200, 42, AMBER_L, AMBER, "USB hub → adbd on each phone", "10 USB connections · identified by serial number"))
    b.append(band(256, 40, GRAY_L, LINE, "Ubuntu Server 24.04 LTS + Docker", "STF and RethinkDB run as containers"))
    for y1, y2 in [(54, 68), (130, 144), (186, 200), (242, 256)]:
        b.append(line([(680, y1 + 2), (680, y2 - 2)], SLATE, 1.6, marker="arr"))
        b.append(line([(700, y2 - 2), (700, y1 + 2)], SLATE, 1.6, marker="arr"))
    b.append(text(690, 312, "commands ↓ · results ↑", 10, MUTED, anchor="end"))
    return svg(720, 318, "".join(b))


# ---------------------------------------------------------------- Cost bar
def cost_bar():
    segs = [("Phones", 1370, BLUE), ("Required gear", 646, NAVY), ("Recommended", 89, GREEN), ("Optional", 150, LINE)]
    total = sum(s[1] for s in segs)
    scale = 690 / total
    b = []
    x = 15
    for name, v, c in segs:
        w = v * scale
        b.append(f'<rect x="{x}" y="10" width="{w - 2}" height="34" fill="{c}" rx="3"/>')
        if w > 60:
            b.append(text(x + w / 2, 32, f"${v:,}", 12, WHITE, weight=700))
        x += w
    x = 15
    for i, (name, v, c) in enumerate(segs):
        lx = 15 + i * 175
        b.append(f'<rect x="{lx}" y="56" width="12" height="12" rx="2" fill="{c}"/>')
        b.append(text(lx + 18, 66, f"{name} · ${v:,} ({v / total * 100:.0f}%)", 10.5, SLATE, anchor="start"))
    return svg(720, 76, "".join(b))


ALL = {
    "system_overview": system_overview,
    "roadmap": roadmap,
    "wiring": wiring,
    "power_budget": power_budget,
    "rack_layout": rack_layout,
    "network": network,
    "software_stack": software_stack,
    "cost_bar": cost_bar,
}
