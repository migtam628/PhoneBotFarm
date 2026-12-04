from pathlib import Path
HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent / "docs"
import html
import re
import diagrams as D

SHEET_URL = "https://claude.ai/artifact/WMVbRxpJR9KKWviq7iXfps"


def amz(asin):
    return f"https://www.amazon.com/dp/{asin}"


def code(s, lang=""):
    s = s.strip("\n")
    out = []
    for ln in s.split("\n"):
        e = html.escape(ln)
        m = re.match(r"^(\s*)(#(?!!).*)$", e)
        if m:
            e = f'{m.group(1)}<span class="c">{m.group(2)}</span>'
        else:
            m = re.search(r"(\s{2,}#\s.*)$", e)
            if m:
                e = e[: m.start()] + f'<span class="c">{m.group(1)}</span>'
        out.append(e)
    label = f'<div class="lang">{lang}</div>' if lang else ""
    return f'<div class="code">{label}<pre>' + "\n".join(out) + "</pre></div>"


def fig(name, caption):
    return f'<figure>{D.ALL[name]()}<figcaption>{caption}</figcaption></figure>'


def callout(kind, title, body):
    return f'<div class="callout {kind}"><div class="ct">{title}</div>{body}</div>'


CSS = """
@font-face { font-family: Inter; src: local('Inter'); }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: Inter, 'DejaVu Sans', sans-serif; font-size: 9.5pt; line-height: 1.46; color: #1e293b; margin: 0; }
h1 { font-size: 20pt; line-height: 1.15; color: #0b1f3a; margin: 0 0 4pt; letter-spacing: -0.3pt; }
h1 .num { color: #2563eb; margin-right: 6pt; }
.section { break-before: page; }
.keep { break-inside: avoid; }
.flow { margin-top: 24pt; padding-top: 14pt; border-top: 2px solid #e2e8f0; }
h1 { break-after: avoid; }
.lede { break-after: avoid; }
.lede { font-size: 10.8pt; color: #475569; margin: 0 0 12pt; }
h2 { font-size: 12.5pt; color: #0b1f3a; margin: 16pt 0 5pt; break-after: avoid; }
h3 { font-size: 10.5pt; color: #0b1f3a; margin: 11pt 0 3pt; break-after: avoid; }
p { margin: 0 0 7pt; }
a { color: #1d4ed8; text-decoration: none; }
ul, ol { margin: 0 0 8pt; padding-left: 17pt; }
li { margin-bottom: 3pt; }
b, strong { color: #0b1f3a; }
code { font-family: 'DejaVu Sans Mono', monospace; font-size: 8.4pt; background: #eef2f7; padding: 0.5pt 3pt; border-radius: 3pt; color: #0b1f3a; }
.code { background: #0f172a; border-radius: 7pt; padding: 8pt 11pt; margin: 6pt 0 10pt; break-inside: avoid; position: relative; }
.code pre { margin: 0; font-family: 'DejaVu Sans Mono', monospace; font-size: 7.8pt; line-height: 1.48; color: #e2e8f0; white-space: pre-wrap; }
.code .c { color: #7dd3fc; }
.code .lang { position: absolute; top: 5pt; right: 9pt; font-size: 7pt; color: #64748b; font-family: Inter; text-transform: uppercase; letter-spacing: 0.6pt; }
figure { margin: 8pt 0 12pt; break-inside: avoid; }
figure svg { display: block; }
figcaption { font-size: 8.6pt; color: #64748b; margin-top: 4pt; }
table { width: 100%; border-collapse: collapse; margin: 6pt 0 10pt; font-size: 8.6pt; }
th { text-align: left; background: #0b1f3a; color: #fff; font-weight: 600; padding: 5pt 6pt; }
td { padding: 4.5pt 6pt; border-bottom: 1px solid #e2e8f0; vertical-align: top; }
tr { break-inside: avoid; }
tr:nth-child(even) td { background: #f8fafc; }
td.n, th.n { text-align: right; white-space: nowrap; }
tr.sub td { background: #eef2f7 !important; font-weight: 600; color: #0b1f3a; }
tr.grand td { background: #0b1f3a !important; color: #fff; font-weight: 700; font-size: 9.6pt; }
tr.grp td { background: #fff !important; font-weight: 700; color: #2563eb; padding-top: 9pt; border-bottom: 1.5px solid #2563eb; font-size: 8.6pt; text-transform: uppercase; letter-spacing: 0.5pt; }
tr.alt td { color: #64748b; font-style: italic; }
.callout { border-radius: 8pt; padding: 8pt 11pt; margin: 8pt 0 10pt; break-inside: avoid; font-size: 9.3pt; }
.callout .ct { font-weight: 700; margin-bottom: 2pt; }
.callout p:last-child, .callout ul:last-child { margin-bottom: 0; }
.tip { background: #ecfdf5; border-left: 4pt solid #059669; }
.tip .ct { color: #047857; }
.warn { background: #fffbeb; border-left: 4pt solid #d97706; }
.warn .ct { color: #b45309; }
.danger { background: #fef2f2; border-left: 4pt solid #dc2626; }
.danger .ct { color: #b91c1c; }
.note { background: #eff6ff; border-left: 4pt solid #2563eb; }
.note .ct { color: #1d4ed8; }
.cols { display: flex; gap: 14pt; }
.cols > div { flex: 1; }
.steps { counter-reset: s; list-style: none; padding-left: 0; }
.steps > li { break-inside: avoid; counter-increment: s; position: relative; padding-left: 24pt; margin-bottom: 6pt; }
.steps > li::before { content: counter(s); float: left; margin-left: -24pt; width: 16pt; height: 16pt; border-radius: 50%; background: #0b1f3a; color: #fff; font-size: 8.4pt; font-weight: 700; text-align: center; line-height: 16pt; }
.check { list-style: none; padding-left: 0; }
.check li { padding-left: 17pt; position: relative; }
.check li::before { content: ""; position: absolute; left: 0; top: 2pt; width: 9pt; height: 9pt; border: 1.3pt solid #0b1f3a; border-radius: 2pt; }
.kv { display: flex; gap: 8pt; margin: 14pt 0; }
.kv > div { flex: 1; background: #f1f5f9; border-radius: 8pt; padding: 9pt 10pt; }
.kv .v { font-size: 16pt; font-weight: 700; color: #0b1f3a; line-height: 1.1; }
.kv .k { font-size: 8.4pt; color: #475569; margin-top: 2pt; }
.pill { display: inline-block; font-size: 7.6pt; font-weight: 700; padding: 1pt 5pt; border-radius: 8pt; letter-spacing: 0.3pt; }
.p-req { background: #dbeafe; color: #1d4ed8; }
.p-rec { background: #d1fae5; color: #047857; }
.p-opt { background: #e2e8f0; color: #475569; }
/* cover */
.cover-band { background: #0b1f3a; color: #fff; border-radius: 12pt; padding: 26pt 24pt 22pt; margin-bottom: 14pt; }
.cover-band .eyebrow { font-size: 8.6pt; letter-spacing: 1.6pt; text-transform: uppercase; color: #93c5fd; font-weight: 700; }
.cover-band h1 { color: #fff; font-size: 30pt; margin: 8pt 0 8pt; letter-spacing: -0.6pt; }
.cover-band .sub { font-size: 11.5pt; color: #cbd5e1; max-width: 430pt; }
.toc { columns: 2; column-gap: 20pt; padding-left: 0; list-style: none; margin-top: 6pt; }
.toc li { break-inside: avoid; padding: 4pt 0; border-bottom: 1px dotted #cbd5e1; display: flex; gap: 8pt; }
.toc .tn { color: #2563eb; font-weight: 700; width: 16pt; }
.small { font-size: 8.6pt; color: #64748b; }
.mono { font-family: 'DejaVu Sans Mono', monospace; font-size: 8.4pt; }
"""

parts = []
A = parts.append

# ------------------------------------------------------------------ COVER
A(f"""
<div class="cover-band">
  <div class="eyebrow">Build guide · December 2026</div>
  <h1>10-Phone Farm<br>Setup Guide</h1>
  <div class="sub">The hardware, wiring, power, safety, network and software you need to run ten Android phones from one host computer, with affordable specs and an itemized cost.</div>
</div>
<div class="kv">
  <div><div class="v">10</div><div class="k">Android phones (Galaxy A16 5G)</div></div>
  <div><div class="v">$2,255</div><div class="k">estimated total, itemized in section 2</div></div>
  <div><div class="v">~150 W</div><div class="k">worst-case power draw</div></div>
  <div><div class="v">1 day</div><div class="k">to assemble and set up</div></div>
</div>
{fig("system_overview", "Figure 1. The whole system. One host controls all ten phones over USB. The phones reach the internet over their own isolated Wi-Fi network, and the UPS keeps everything running through short power cuts.")}
<p class="small">Prices are estimates from December 2026. Live prices and links are in the companion equipment sheet: <a href="{SHEET_URL}">Phone Farm Equipment List</a>.</p>
{callout("note", "Scope", "<p>This guide covers building and running the lab: hardware, power, operating system and control software. Run it against apps and accounts you own or are allowed to test. Most platforms' terms forbid automated accounts and automated engagement.</p>")}
""")

# ------------------------------------------------------------------ CONTENTS
A(f"""
<div class="section">
<h1>How this guide works</h1>
<p class="lede">Work through the sections in order. Each step builds on the one before, and each section ends with a check so you know it worked before you move on.</p>
{D.roadmap()}
<h2>Contents</h2>
<ul class="toc">
  <li><span class="tn">1</span>Best affordable specs</li>
  <li><span class="tn">2</span>Itemized cost</li>
  <li><span class="tn">3</span>Power budget and wiring</li>
  <li><span class="tn">4</span>Assembly and rack layout</li>
  <li><span class="tn">5</span>Safety</li>
  <li><span class="tn">6</span>Host computer setup</li>
  <li><span class="tn">7</span>Phone preparation</li>
  <li><span class="tn">8</span>Connect, verify and view (scrcpy)</li>
  <li><span class="tn">9</span>Web dashboard (STF)</li>
  <li><span class="tn">10</span>Automation basics</li>
  <li><span class="tn">11</span>Network isolation (VLAN)</li>
  <li><span class="tn">12</span>Monitoring and maintenance</li>
  <li><span class="tn">13</span>Troubleshooting</li>
  <li><span class="tn">14</span>Scaling past 10, quick reference and sources</li>
</ul>
<h2>Time budget</h2>
<table>
<tr><th>Stage</th><th>What happens</th><th class="n">Time</th></tr>
<tr><td>Unbox and inspect</td><td>Check every phone's battery, Android version and locks</td><td class="n">~1 h</td></tr>
<tr><td>Assemble</td><td>Rack, hub, cables, fan, UPS, labels</td><td class="n">~1.5 h</td></tr>
<tr><td>Host computer</td><td>Install Ubuntu on the mini PC, then adb, Docker, Python, USB tuning</td><td class="n">~1.5 h</td></tr>
<tr><td>Phones</td><td>Developer options and settings, about 10 minutes each</td><td class="n">~2 h</td></tr>
<tr><td>Software</td><td>Verify, scrcpy, STF dashboard, first script</td><td class="n">~1 h</td></tr>
<tr class="sub"><td>Total</td><td>One full day, or two evenings</td><td class="n">~7 h</td></tr>
</table>
<h2>Conventions</h2>
<ul>
  <li><b>PF-01 … PF-10</b> are the phone labels. Hub port N always goes to phone PF-N.</li>
  <li><code>SERIAL</code> is a phone's adb serial number. <code>adb devices</code> lists them.</li>
  <li>Commands are for the host computer (Ubuntu) unless the text says otherwise. Lines starting with <code>#</code> are comments.</li>
  <li>The example addresses (VLAN 60 = <span class="mono">192.168.60.0/24</span>) are placeholders. Change them to match your network.</li>
</ul>
</div>
""")

# ------------------------------------------------------------------ 1 SPECS
A(f"""
<div class="section">
<h1><span class="num">1</span>Best affordable specs</h1>
<p class="lede">Spend money on the parts that keep the lab stable: the hub, power, cables and cooling. Save money on the parts you can swap later: the phones and the host computer.</p>
<table>
<tr><th style="width:15%">Part</th><th style="width:32%">Minimum spec</th><th style="width:23%">Recommended pick</th><th>Why</th></tr>
<tr><td><b>Phones</b></td><td>Android 14 or newer, 4 GB RAM or more, 64 GB storage or more, USB-C, unlocked with no carrier or Google-account lock, built-in charge limit</td><td>Samsung Galaxy A16 5G, renewed (~$137)<br><span class='small'>Alternative: Pixel 7a (~$160)</span></td><td>Cheap and current. Battery protection caps charging at 80%. Long Samsung security support. Pixel 7a: 8 GB RAM, but check used units for swollen batteries.</td></tr>
<tr><td><b>USB hub</b></td><td>Powered by an external PSU, 10 or more ports, 2 A or more per port, metal case. USB 2.0 is fine for adb.</td><td>Sipolar A-400, 10 ports, 120 W (~$100)</td><td>Can charge all 10 phones at once without browning out. Industrial build with a fan.</td></tr>
<tr><td><b>Cables</b></td><td>30 cm (1 ft) or shorter, carries data (not charge-only), rated 3 A</td><td>Smays 1 ft, 2 × 10-pack (~$24)</td><td>Short cables lose less voltage and stay tidy. Keep the second pack as spares.</td></tr>
<tr><td><b>Host computer</b></td><td>4-core x86 (Intel N100/N150), 16 GB RAM, 256 GB SSD or more, USB 3 ports, gigabit Ethernet</td><td>Beelink S12 Pro (N100, 16 GB, 500 GB), ~$339<br><span class='small'>Alternative: refurb Lenovo M920q Tiny (~$275)</span></td><td>adb, scrcpy and STF for 10 phones need little CPU. RAM matters more.</td></tr>
<tr><td><b>Rack</b></td><td>Metal, open, 10 slots, 1–2 cm between phones</td><td>10-slot metal rack (~$25)</td><td>Lets air through and keeps plastic away from the batteries.</td></tr>
<tr><td><b>Cooling</b></td><td>Quiet fan that moves air across the whole row</td><td>AC Infinity MULTIFAN S7 (~$23)</td><td>Keeps the batteries cool, which slows wear and swelling.</td></tr>
<tr><td><b>UPS</b></td><td>At least twice the peak load (300 W or more), battery outlets</td><td>APC BE600M1, 600 VA / 330 W (~$84)</td><td>Rides through power blips and covers the ~150 W worst case with headroom.</td></tr>
<tr><td><b>Safety</b></td><td>Extinguisher rated for lithium batteries, temperature alerts</td><td>StaySafe bundle + Govee H5051</td><td>Battery heat and swelling are the main real risk in a phone farm.</td></tr>
<tr><td><b>Network</b></td><td>Separate SSID on its own VLAN</td><td>Your existing gear, or a TP-Link EAP610</td><td>Keeps the phones off your main LAN.</td></tr>
</table>

<div class="cols">
<div>{callout("tip", "Save money here", "<ul><li><b>Phones:</b> renewed units are fine. Check each one on arrival (section 4).</li><li><b>Host computer:</b> an N100 mini PC is plenty. Buy on a sale ($319), or get a refurbished Lenovo M920q (boot menu key: F12).</li><li><b>Access point:</b> skip it if your current one supports multiple SSIDs with VLANs.</li><li><b>Label maker:</b> a paint pen works too.</li></ul>")}</div>
<div>{callout("warn", "Don't cut corners here", "<ul><li><b>Hub power supply:</b> an underpowered hub causes most random disconnects.</li><li><b>Cables:</b> cheap cables are often charge-only or flaky.</li><li><b>Cooling and charge limit:</b> heat is what kills batteries.</li><li><b>Fire extinguisher and alerts:</b> they're cheap insurance.</li></ul>")}</div>
</div>

</div>
""")

# ------------------------------------------------------------------ 2 COST
cost_rows = [
    ("grp", "Required"),
    ("Samsung Galaxy A16 5G (renewed, unlocked)", 10, 137, "B0DVLQB3V3"),
    ("Sipolar A-400 10-port powered USB hub, 120 W", 1, 101, "B01K4MZQJ8"),
    ("Smays 1 ft USB-C cables, 10-pack (one pack is spares)", 2, 12, "B07R14JVGW"),
    ("10-slot metal phone rack", 1, 25, "B0GSVDWWGF"),
    ("AC Infinity MULTIFAN S7 (dual 120 mm USB fan)", 1, 23, "B00JLV4BWC"),
    ("APC BE600M1 UPS, 600 VA / 330 W", 1, 84, "B01FWAZEIU"),
    ("StaySafe lithium-rated fire extinguisher bundle", 1, 50, "B0GYQ9YB6G"),
    ("Beelink S12 Pro mini PC (N100, 16 GB RAM) — the host computer", 1, 339, "B0DZWX9H7M"),
    ("sub", "Required subtotal", 2016),
    ("grp", "Recommended"),
    ("Kasa EP25 smart plug with energy monitoring, 2-pack", 1, 30, "B0DCD2CRWV"),
    ("Govee H5051 Wi-Fi thermometer with alerts", 1, 30, "B07FBCTQ3L"),
    ("YOJOCK USB-C power meter", 1, 15, "B09T3KHBFL"),
    ("Velcro reusable cable ties, 100-pack", 1, 14, "B001E1Y5O6"),
    ("sub", "Recommended subtotal", 89),
    ("grp", "Optional"),
    ("TP-Link EAP610 Wi-Fi 6 access point", 1, 95, "B09XM74VQL"),
    ("Brother PT-D210 label maker", 1, 55, "B09QXZ7ZRD"),
    ("sub", "Optional subtotal", 150),
]
rows_html = []
n = 0
for r in cost_rows:
    if r[0] == "grp":
        rows_html.append(f'<tr class="grp"><td colspan="5">{r[1]}</td></tr>')
    elif r[0] == "sub":
        rows_html.append(f'<tr class="sub"><td></td><td>{r[1]}</td><td></td><td></td><td class="n">${r[2]:,}</td></tr>')
    else:
        n += 1
        name, q, u, asin = r
        rows_html.append(f'<tr><td class="n">{n}</td><td><a href="{amz(asin)}">{name}</a></td><td class="n">{q}</td><td class="n">${u:,}</td><td class="n">${q * u:,}</td></tr>')
rows_html.append('<tr class="grand"><td></td><td>Grand total (estimated, before tax and shipping)</td><td></td><td></td><td class="n">$2,255</td></tr>')
rows_html.append(f'<tr class="alt"><td></td><td>Alternative, not counted: <a href="{amz("B0C8BW1P3Q")}">Google Pixel 7a</a> instead of the A16 5G</td><td class="n">–</td><td class="n">$160</td><td class="n">+$230 for 10</td></tr>')

A(f"""
<div class="flow">
<h1><span class="num">2</span>Itemized cost</h1>
<p class="lede">The estimated total is <b>$2,255</b> for everything, or <b>$2,016</b> for the required items alone, including the mini PC that runs everything. Prices were checked on December 3, 2026. Item names link to Amazon.</p>
<table>
<tr><th class="n" style="width:4%">#</th><th>Item</th><th class="n" style="width:7%">Qty</th><th class="n" style="width:11%">Unit price</th><th class="n" style="width:13%">Line total</th></tr>
{''.join(rows_html)}
</table>
{fig("cost_bar", "Figure 2. Where the money goes. The phones are about 61% of the total, so every $10 change in phone price moves the total by $100.")}
<h2>What you'll probably actually spend</h2>
<table>
<tr><th>Scenario</th><th>What's included</th><th class="n">Total</th><th class="n">Per phone</th></tr>
<tr><td>Everything</td><td>Required + recommended + optional</td><td class="n">$2,255</td><td class="n">$226</td></tr>
<tr><td><b>Use your existing access point</b></td><td>Skip the EAP610</td><td class="n"><b>$2,160</b></td><td class="n">$216</td></tr>
<tr><td>Same, and no label maker</td><td>Required + recommended</td><td class="n">$2,105</td><td class="n">$211</td></tr>
<tr><td>Bare minimum</td><td>Required only</td><td class="n">$2,016</td><td class="n">$202</td></tr>
</table>
{callout("warn", "Price notes", "<ul><li>Prices were checked on December 3, 2026, using normal (not sale) prices where a price history was available. Prices for renewed phones change week to week, so check the live prices in the <a href='" + SHEET_URL + "'>equipment sheet</a> and type real prices into its Unit price column. The totals update automatically.</li><li>The mini PC price rose from about $200 to $339 in 2026 because of a RAM shortage. Watch for sales: it hit $319 on December 3.</li><li>The phone rack, fire-extinguisher bundle, USB-C tester and cables are estimates. Their exact Amazon prices could not be confirmed. The hub price comes from an eBay listing for the same model.</li><li>Sales tax and shipping are not included. Florida sales tax plus Miami-Dade surtax (7%) adds about $158 to the full list.</li><li>The EAP610 is powered by PoE. If your switch port doesn't supply PoE, add an 802.3at injector (about $15–20).</li></ul>")}
</div>
""")

# ------------------------------------------------------------------ 3 POWER
A(f"""
<div class="flow">
<h1><span class="num">3</span>Power budget and wiring</h1>
<p class="lede">One rule covers most of it: the hub's power supply feeds only the phones, and everything that must stay on runs from the UPS battery outlets.</p>
{fig("wiring", "Figure 3. Power and USB wiring. The smart plug sits between the UPS and the hub's power supply, so you can power-cycle all ten phones' USB connections remotely without touching the host computer.")}
{fig("power_budget", "Figure 4. Estimated power budget. Typical draw is about 50 W. The worst case, with every phone charging at once, is about 150 W. That fits within the hub's 120 W supply for the phones and the UPS's 330 W rating for everything.")}
<h2>Wiring rules</h2>
<ol class="steps">
  <li><b>Battery outlets:</b> the host computer, the network gear, and the smart plug that feeds the hub's power supply.</li>
  <li><b>Surge-only outlets:</b> a small USB charger for the fan. The fan doesn't need battery backup.</li>
  <li><b>Never</b> plug a power strip or surge protector into the UPS, and never daisy-chain USB hubs.</li>
  <li>Connect the hub's upstream cable to a <b>rear USB 3 port</b> on the host computer. Rear ports connect directly to the motherboard; avoid front-panel ports and other hubs.</li>
  <li>The 80% charge cap (section 7) means a phone sits at its limit and runs mostly on hub power, topping up only now and then. That keeps heat and battery wear low.</li>
</ol>
{callout("tip", "Measure, don't guess", "<p>The Kasa EP25 shows live watts for the whole hub. The USB-C meter shows the draw on a single phone. Take readings once while the phones are idle and once during a heavy job, then compare them with Figure 4.</p>")}
</div>
""")

# ------------------------------------------------------------------ 4 ASSEMBLY + 5 SAFETY
A(f"""
<div class="flow">
<h1><span class="num">4</span>Assembly and rack layout</h1>
<p class="lede">Choose a spot with a hard, non-flammable surface and good airflow. Keep it out of direct sun and away from curtains, paper and bedding.</p>
{fig("rack_layout", "Figure 5. Rack layout. The phones stand in numbered order with gaps between them, the fan blows along the row, and the hub sits behind or under the rack with short cables.")}
<h2>Arrival checks for renewed phones</h2>
<ul class="check">
  <li><b>No swelling.</b> The screen sits flush, the back is flat, and the phone doesn't rock on a table.</li>
  <li><b>Battery health.</b> Open Samsung Members, then Diagnostics, then Battery status. Return any phone with a weak battery.</li>
  <li><b>No locks.</b> If setup asks for a previous owner's Google account (FRP lock) or shows a carrier lock, return the phone.</li>
  <li><b>Android version.</b> Check Settings → About phone → Software information. Section 9 explains why this matters for STF.</li>
  <li><b>USB port.</b> Plug the phone into the hub and confirm it charges and shows up as a USB device.</li>
</ul>
<ol class="steps">
  <li><b>Inspect and charge.</b> Run the arrival checks above. Charge each phone to about 50% before it goes in the rack.</li>
  <li><b>Label everything.</b> Put PF-01 to PF-10 on the back of each phone (top corner), on both ends of each cable, and next to each hub port.</li>
  <li><b>Place the rack and hub.</b> Put the hub behind or under the rack so the 1 ft cables reach without strain. Mount the fan at one end, blowing along the row.</li>
  <li><b>Cable it.</b> Hub port N goes to phone PF-N. Leave a little slack at each USB-C plug, with no tight bends. Bundle the cables in groups of five with velcro ties.</li>
  <li><b>Connect the host.</b> Run the hub's upstream cable to a rear USB 3 port on the host computer.</li>
  <li><b>Power it.</b> Hub power supply → smart plug → UPS battery outlet. Host computer and network gear → UPS battery outlets. Fan → USB charger → UPS surge outlet.</li>
  <li><b>Sensor and extinguisher.</b> Put the Govee sensor at the top middle of the rack, which is the warmest spot, and set an alert at 35 °C. Mount the extinguisher near the room's exit, not behind the rack.</li>
</ol>
{callout("tip", "Check", "<p>Turn on the hub. All 10 phones should show that they're charging. On the host computer, <code>lsusb -d 04e8: | wc -l</code> should print <b>10</b> (04e8 is Samsung's USB vendor ID).</p>")}

<h1 style="margin-top:18pt"><span class="num">5</span>Safety</h1>
{callout("danger", "The real risk is the batteries", "<p>Ten lithium batteries charging around the clock is the one part of this build that can hurt you. Batteries swell when they're kept hot and full, and a swollen battery can catch fire. The steps below keep that risk low.</p>")}
<div class="cols">
<div>
<h3>Prevent</h3>
<ul class="check">
  <li>Turn on Battery protection (80% cap) on every phone.</li>
  <li>Run the fan full-time and keep the gaps between phones.</li>
  <li>Let screens turn off when they're not needed. Screen-on time adds heat and burns in AMOLED panels.</li>
  <li>Keep the room below about 27 °C if you can.</li>
  <li>Have a smoke detector in the room.</li>
</ul>
</div>
<div>
<h3>Detect and respond</h3>
<ul class="check">
  <li>Rack alert at <b>35 °C</b>. Investigate any battery above <b>40 °C</b> (the section 12 script reports it). Unplug any battery at <b>45 °C</b>.</li>
  <li>Swelling signs: the screen lifts or gaps at the edges, the back bulges, or the phone rocks on a flat table.</li>
  <li>If a phone is swollen: unplug it, power it off, move it to a metal tray or sand away from anything that burns, and recycle it at a battery drop-off. Don't press or puncture it.</li>
  <li>Check the extinguisher gauge monthly. Replace the UPS battery every 3–5 years.</li>
</ul>
</div>
</div>
</div>
""")

# ------------------------------------------------------------------ 6 HOST
A(f"""
<div class="flow">
<h1><span class="num">6</span>Host computer setup</h1>
<p class="lede">The host computer is the Beelink mini PC running Ubuntu Server 24.04 LTS. It ships with Windows 11, so the first job is to replace Windows with Ubuntu. After that, you manage it over SSH with no screen attached.</p>
<h2>6.1 Install Ubuntu on the mini PC</h2>
<p>You need a USB stick of 8 GB or more, and a monitor and keyboard for about 30 minutes. This erases Windows from the mini PC.</p>
<ol class="steps">
  <li><b>Make the installer.</b> On your Mac, download the Ubuntu Server 24.04 LTS ISO from ubuntu.com/download/server. Write it to the USB stick with balenaEtcher.</li>
  <li><b>Boot from the stick.</b> Connect the monitor (HDMI), keyboard, Ethernet and the USB stick to the mini PC. Power it on and tap the boot-menu key (F7 on most Beelink models), then pick the USB stick.</li>
  <li><b>Install.</b> Choose <i>Use an entire disk</i> for the internal SSD. Set the hostname to <code>pf-host</code>, create your user, and tick <i>Install OpenSSH server</i>. Skip the optional snaps.</li>
  <li><b>Power-loss setting.</b> Reboot into the BIOS (Del at power-on). Find the power-loss setting, often called <i>State After G3</i> or <i>Restore on AC Power Loss</i>, and set it to <b>Power On</b>. The host then starts by itself after a power cut that outlasts the UPS.</li>
  <li><b>Go headless.</b> Give the mini PC a DHCP reservation on your router, unplug the monitor and keyboard, and connect from your Mac: <code>ssh you@pf-host</code>.</li>
</ol>
<h2>6.2 Packages and remote access</h2>
<p>Install the basics, then Tailscale, so you can reach the host and the dashboard from anywhere without opening ports:</p>
{code('''sudo apt update && sudo apt -y upgrade
sudo apt -y install curl unzip git usbutils python3-venv android-sdk-platform-tools-common
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up''', "bash")}
<h2>6.3 adb from Google's official platform-tools</h2>
<p>Ubuntu's own adb package lags behind. Install Google's current build and use it for everything. The <code>android-sdk-platform-tools-common</code> package installed in 6.2 adds the udev rules that let a normal user access the phones.</p>
{code('''curl -LO https://dl.google.com/android/repository/platform-tools-latest-linux.zip
sudo unzip -o platform-tools-latest-linux.zip -d /opt
echo 'export PATH=/opt/platform-tools:$PATH' >> ~/.bashrc
echo 'export ADB=/opt/platform-tools/adb' >> ~/.bashrc   # scrcpy will use this adb too
sudo usermod -aG plugdev $USER
source ~/.bashrc && adb version''', "bash")}
{callout("warn", "Use one adb everywhere", "<p>If two different adb binaries run on the same machine, they keep killing each other's server, and every phone drops at random. You'll see the message <i>adb server version doesn't match this client</i>. Setting <code>ADB</code> as shown above makes scrcpy use the same adb.</p>")}
<h2>6.4 Stop Linux from suspending USB devices</h2>
<p>USB autosuspend can put idle phones to sleep and cause random disconnects. Turn it off at the kernel level:</p>
{code('''sudo sed -i 's/GRUB_CMDLINE_LINUX_DEFAULT="/&usbcore.autosuspend=-1 /' /etc/default/grub
sudo update-grub && sudo reboot
cat /sys/module/usbcore/parameters/autosuspend    # should print -1''', "bash")}
<h2>6.5 Docker (for the STF dashboard)</h2>
{code('''curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER      # log out and back in afterwards
docker run --rm hello-world''', "bash")}
<h2>6.6 Python environment for automation</h2>
{code('''mkdir -p ~/pf && cd ~/pf
python3 -m venv venv && source venv/bin/activate
pip install -U uiautomator2 adbutils''', "bash")}
<h2>6.7 scrcpy (screen mirroring)</h2>
<p>scrcpy needs a screen. On a headless host computer, run it from your Mac or laptop instead (section 8). On a Mac: <code>brew install scrcpy</code> and <code>brew install --cask android-platform-tools</code>. On a Linux desktop, use the static build from the scrcpy GitHub releases page.</p>
{callout("tip", "Check", "<p><code>adb version</code> shows the version from /opt/platform-tools, autosuspend prints <b>-1</b>, and <code>hello-world</code> runs.</p>")}
</div>
""")

# ------------------------------------------------------------------ 7 PHONES
A(f"""
<div class="flow">
<h1><span class="num">7</span>Phone preparation</h1>
<p class="lede">Do these steps by hand on each phone once, about 10 minutes per phone. Section 7.2 then applies the rest to all ten phones from the host computer at once.</p>
<h2>7.1 On each phone (One UI 7 / 8 menu names)</h2>
<table>
<tr><th style="width:5%">#</th><th style="width:38%">Setting</th><th>Where, and why</th></tr>
<tr><td>1</td><td><b>Finish setup, skip extras</b></td><td>Connect to the PF-LAB Wi-Fi. Add an account only if your apps need one.</td></tr>
<tr><td>2</td><td><b>Update once</b></td><td>Settings → Software update. Install updates now, before automation starts depending on a specific version.</td></tr>
<tr><td>3</td><td><b>Battery protection: Maximum (80%)</b></td><td>Settings → Battery → Battery protection. This is the most important setting in the whole build.</td></tr>
<tr><td>4</td><td><b>Screen lock: None</b></td><td>Settings → Lock screen → Screen lock type. Automation can't type a PIN.</td></tr>
<tr><td>5</td><td><b>Developer options on</b></td><td>Settings → About phone → Software information → tap Build number 7 times.</td></tr>
<tr><td>6</td><td><b>USB debugging on</b></td><td>Developer options. Also turn on <i>Disable adb authorization timeout</i> so the phone doesn't forget the host computer.</td></tr>
<tr><td>7</td><td><b>Auto system updates off</b></td><td>Developer options → Auto update system, and Software update → Auto download over Wi-Fi. This prevents surprise reboots and version changes.</td></tr>
<tr><td>8</td><td><b>Auto restart off</b></td><td>Settings → Device care → Auto optimization → turn off automatic restart.</td></tr>
<tr><td>9</td><td><b>Play Store auto-update off</b></td><td>Play Store → Settings → Network preferences → Auto-update apps → Don't auto-update.</td></tr>
<tr><td>10</td><td><b>Authorize the host computer</b></td><td>Plug into its hub port, then tap <i>Allow USB debugging</i> with <i>Always allow from this computer</i> checked.</td></tr>
</table>
<h2>7.2 Apply the rest to all phones from the host computer</h2>
<p>This turns off animations (automation becomes faster and more reliable), sets the screen to low brightness and dark mode, and lets screens time out after 2 minutes. Scripts wake the screens when they need them.</p>
{code('''for s in $(adb devices | awk 'NR>1 && $2=="device"{print $1}'); do
  adb -s "$s" shell settings put global window_animation_scale 0
  adb -s "$s" shell settings put global transition_animation_scale 0
  adb -s "$s" shell settings put global animator_duration_scale 0
  adb -s "$s" shell settings put system screen_brightness_mode 0
  adb -s "$s" shell settings put system screen_brightness 20
  adb -s "$s" shell settings put system screen_off_timeout 120000
  adb -s "$s" shell cmd uimode night yes
  echo "configured $s"
done''', "bash")}
{callout("warn", "Don't keep the screens on 24/7", "<p>The A16 has an AMOLED screen. Keeping it lit all day causes burn-in and extra heat. Wake a screen only when a job needs it: <code>adb -s SERIAL shell input keyevent KEYCODE_WAKEUP</code>. When mirroring with scrcpy, add <code>--turn-screen-off</code> to keep the phone's own screen dark.</p>")}
<h2>7.3 Map serials to labels</h2>
<p>Run <code>adb devices -l</code>, then unplug and replug one cable at a time to see which serial belongs to which port. Record the results in <code>~/pf/phones.csv</code>, which your scripts will read:</p>
{code('''label,serial,hub_port,notes
PF-01,R5CXA1B2C3D,1,
PF-02,R5CXA1B2C3E,2,
...''', "csv")}
</div>
""")

# ------------------------------------------------------------------ 8 VERIFY + SCRCPY
A(f"""
<div class="flow">
<h1><span class="num">8</span>Connect, verify and view</h1>
<h2>8.1 Verify all ten</h2>
{code('''adb devices -l                 # expect 10 lines ending in "device"
lsusb -d 04e8: | wc -l         # expect 10 Samsung devices on the bus
lsusb -t                       # shows which USB controller the hub hangs off''', "bash")}
<table>
<tr><th style="width:18%">State shown</th><th style="width:34%">Meaning</th><th>Fix</th></tr>
<tr><td><code>device</code></td><td>Connected and authorized</td><td>Nothing to fix.</td></tr>
<tr><td><code>unauthorized</code></td><td>The debugging prompt wasn't accepted</td><td>Unlock the phone and tap <i>Allow</i> with <i>Always allow</i> checked.</td></tr>
<tr><td><code>offline</code></td><td>adb lost contact with the phone</td><td>Replug the cable. If that doesn't work, run <code>adb kill-server &amp;&amp; adb start-server</code>.</td></tr>
<tr><td>(missing)</td><td>Cable, port or setting problem</td><td>Swap the cable (it may be charge-only), try another port, and check that USB debugging is on.</td></tr>
</table>
<h2>8.2 Quick health check</h2>
{code('''for s in $(adb devices | awk 'NR>1 && $2=="device"{print $1}'); do
  model=$(adb -s "$s" shell getprop ro.product.model)
  ver=$(adb -s "$s" shell getprop ro.build.version.release)
  lvl=$(adb -s "$s" shell dumpsys battery | awk -F': ' '/^ *level:/{print $2; exit}')
  echo "$s  $model  Android $ver  battery ${lvl}%"
done''', "bash")}
<h2>8.3 View and control a phone with scrcpy</h2>
<p>scrcpy mirrors a phone's screen to a window and lets you use it with your mouse and keyboard. It installs nothing on the phone.</p>
{code('''# one phone, physical screen stays off
scrcpy -s SERIAL --turn-screen-off --stay-awake

# all ten as small windows (on a host computer with a desktop)
for s in $(adb devices | awk 'NR>1 && $2=="device"{print $1}'); do
  scrcpy -s "$s" --max-size 640 --video-bit-rate 2M --max-fps 15 \\
         --window-title "$s" --turn-screen-off &
done''', "bash")}
<p>Keep the bitrate and size low when mirroring all ten at once, because every phone shares one USB 2.0 link on the hub.</p>
<h3>From your Mac or laptop to a headless host computer (SSH tunnel)</h3>
<p>The scrcpy documentation describes this method. It works well for one phone at a time:</p>
{code('''adb kill-server                                   # on your Mac: free local port 5037
ssh -CN -L5037:localhost:5037 -R27183:localhost:27183 user@pf-host
# keep that running, then in a second terminal on your Mac:
scrcpy -s SERIAL''', "bash")}
{callout("tip", "Check", "<p>Ten phones show <code>device</code>, every phone reports its battery level, and scrcpy opens a working window for at least one phone.</p>")}
</div>
""")

# ------------------------------------------------------------------ 9 STF
A(f"""
<div class="flow">
<h1><span class="num">9</span>Web dashboard (DeviceFarmer STF)</h1>
<p class="lede">STF shows every phone in a browser, live, with remote control, app install, logs and a shell. It's the easiest way to watch the whole rack from your laptop or phone over Tailscale.</p>
<h2>9.1 Docker Compose file</h2>
<p>Save this as <code>~/stf/docker-compose.yml</code>. Change <code>--public-ip</code> to the host computer's LAN or Tailscale IP. Both containers use host networking, so STF talks directly to the host's adb server.</p>
{code('''services:
  rethinkdb:
    image: rethinkdb:2.4
    restart: unless-stopped
    network_mode: host
    command: rethinkdb --bind 127.0.0.1 --no-http-admin
    volumes:
      - rethinkdb-data:/data

  stf:
    image: devicefarmer/stf:latest
    restart: unless-stopped
    network_mode: host
    depends_on: [rethinkdb]
    environment:
      - RETHINKDB_PORT_28015_TCP=tcp://127.0.0.1:28015
    command: stf local --public-ip 192.168.50.20   # host computer's IP

volumes:
  rethinkdb-data:''', "yaml")}
<h2>9.2 Start it</h2>
{code('''adb start-server                 # STF uses the host's adb server
cd ~/stf && docker compose up -d
docker compose logs -f stf       # wait for the phones to show up, then Ctrl+C''', "bash")}
<p>Open <b>http://HOST-IP:7100</b> and sign in with any name and email. In <code>stf local</code> mode, that sign-in is the only login there is.</p>
{callout("danger", "Never expose STF to the internet", "<p>Anyone who can reach port 7100 can control every phone, because local mode has no real authentication. Keep it on your LAN or Tailscale only, and never port-forward it.</p>")}
{callout("warn", "Check Android version support first", "<p>STF's README lists support up to Android 15. Phones that arrive on Android 16 may connect but show a black screen in the dashboard. Test with one phone first. If the screen doesn't stream, use scrcpy to view the phones. Automation (section 10) is unaffected.</p>")}
<h2>9.3 Run it as a service</h2>
<p>Because of <code>restart: unless-stopped</code>, Docker restarts both containers after a reboot. To make sure adb is already running when they start, add a small systemd unit:</p>
{code('''# /etc/systemd/system/adb.service
[Unit]
Description=adb server
After=network.target
[Service]
Type=forking
User=YOUR_USER
ExecStart=/opt/platform-tools/adb start-server
ExecStop=/opt/platform-tools/adb kill-server
[Install]
WantedBy=multi-user.target''', "ini")}
{code('''sudo systemctl daemon-reload && sudo systemctl enable --now adb''', "bash")}
{callout("tip", "Check", "<p>The dashboard at :7100 lists 10 devices, and you can open one and tap around remotely.</p>")}
</div>
""")

# ------------------------------------------------------------------ 10 AUTOMATION
A(f"""
<div class="flow">
<h1><span class="num">10</span>Automation basics</h1>
<p class="lede">Every tool sits on top of one adb server. Your scripts use an automation library to tap, type and read each phone's screen, with a separate worker for each phone.</p>
{fig("software_stack", "Figure 6. Software stack. Everything above the adb layer is interchangeable, so you can mix scrcpy, STF and scripts on the same phones.")}
<h2>10.1 First script: run a job on all ten in parallel</h2>
<p>This neutral example wakes each phone, opens Settings, saves a screenshot and returns to the home screen. Replace <code>job()</code> with your own workload.</p>
{code('''# ~/pf/run_all.py
import csv, os, time
from concurrent.futures import ThreadPoolExecutor
import uiautomator2 as u2

PHONES = list(csv.DictReader(open(os.path.expanduser("~/pf/phones.csv"))))
os.makedirs("shots", exist_ok=True)

def job(p):
    d = u2.connect(p["serial"])
    d.screen_on()
    d.app_start("com.android.settings")
    time.sleep(2)
    d.screenshot(f"shots/{p['label']}.png")
    d.app_stop("com.android.settings")
    d.press("home")
    return p["label"], "ok"

def safe(p):
    try:
        return job(p)
    except Exception as e:            # one bad phone must not stop the rest
        return p["label"], f"FAILED: {e}"

with ThreadPoolExecutor(max_workers=len(PHONES)) as pool:
    for label, result in pool.map(safe, PHONES):
        print(label, result)''', "python")}
{code('''cd ~/pf && source venv/bin/activate && python run_all.py''', "bash")}
<h2>10.2 Rules for a reliable job runner</h2>
<div class="cols">
<div><ul>
  <li><b>One job per phone at a time.</b> Never run two scripts against the same phone at once.</li>
  <li><b>Address phones by serial, report them by label.</b> <code>phones.csv</code> is the single source of truth.</li>
  <li><b>Every job has the same shape:</b> wake, run, screenshot on failure, go home, let the screen sleep.</li>
</ul></div>
<div><ul>
  <li><b>Timeouts and one retry.</b> After that, mark the phone as needing attention and alert yourself instead of looping.</li>
  <li><b>Log every run:</b> time, label, job, result and duration. This log is what you'll debug from.</li>
  <li><b>Inspect screens</b> with uiautomator2's web inspector (uiauto.dev) to find element IDs before you script taps.</li>
</ul></div>
</div>
<h2>10.3 Appium, if you prefer it</h2>
<p>If you already write Appium tests, or need cross-platform test suites, Appium runs on the same lab:</p>
{code('''npm i -g appium && appium driver install uiautomator2 && appium''', "bash")}
</div>
""")

# ------------------------------------------------------------------ 11 NETWORK
A(f"""
<div class="flow">
<h1><span class="num">11</span>Network isolation</h1>
<p class="lede">Give the phones their own SSID on their own VLAN. They get internet access but can't see anything else on your network. adb runs over USB, so the phones don't need the network to be controlled.</p>
{fig("network", "Figure 7. Network layout. The host computer stays on your main LAN and controls the phones over USB. The phones use Wi-Fi only for internet access.")}
<h2>11.1 Example VyOS config (1.4+ syntax, adjust the interface names)</h2>
{code('''# VLAN 60 gateway and DHCP
set interfaces ethernet eth1 vif 60 description 'PF-LAB'
set interfaces ethernet eth1 vif 60 address '192.168.60.1/24'
set service dhcp-server shared-network-name PFLAB subnet 192.168.60.0/24 subnet-id 60
set service dhcp-server shared-network-name PFLAB subnet 192.168.60.0/24 option default-router 192.168.60.1
set service dhcp-server shared-network-name PFLAB subnet 192.168.60.0/24 option name-server 192.168.60.1
set service dhcp-server shared-network-name PFLAB subnet 192.168.60.0/24 range 0 start 192.168.60.100
set service dhcp-server shared-network-name PFLAB subnet 192.168.60.0/24 range 0 stop 192.168.60.200

# Phones may not start connections into your LAN; replies are allowed
set firewall ipv4 forward filter rule 10 action accept
set firewall ipv4 forward filter rule 10 state established
set firewall ipv4 forward filter rule 10 state related
set firewall ipv4 forward filter rule 20 action drop
set firewall ipv4 forward filter rule 20 source address 192.168.60.0/24
set firewall ipv4 forward filter rule 20 destination address 192.168.50.0/24''', "vyos")}
<p>If the router provides DNS on 192.168.60.1, allow DNS from VLAN 60 to the router itself. If you use NAT source rules for each subnet, add one for 192.168.60.0/24. Then run <code>commit</code> and <code>save</code>.</p>
<h2>11.2 Switch and access point</h2>
<ul>
  <li><b>Cisco 2960:</b> make the uplinks to the router and to the access point trunks that carry VLANs 50 and 60. The host computer gets an access port on VLAN 50.</li>
  <li><b>Access point:</b> create SSID <b>PF-LAB</b> tagged to VLAN 60 (WPA2/WPA3), and turn on client isolation so the phones can't talk to each other. One access point easily handles 10 clients.</li>
</ul>
{callout("tip", "Check", "<p>From a phone (Chrome or <code>adb shell ping -c 3 8.8.8.8</code>) you can reach the internet. <code>adb shell ping -c 3 192.168.50.1</code> fails, or another LAN host is unreachable.</p>")}
</div>
""")

# ------------------------------------------------------------------ 12 MONITORING
A(f"""
<div class="flow">
<h1><span class="num">12</span>Monitoring and maintenance</h1>
<p class="lede">Let a script watch the rack every 10 minutes. It logs each phone's battery level and temperature, and alerts you when a phone drops offline or runs hot.</p>
<h2>12.1 Health script</h2>
{code('''#!/usr/bin/env bash
# ~/pf/pf-health.sh : log battery level/temperature, alert on problems
ALERT_URL="${ALERT_URL:-}"            # optional webhook (n8n, Telegram bot, etc.)
LOG=~/pf/health.csv
EXPECTED=10
alert() { [ -n "$ALERT_URL" ] && curl -s -X POST -d "$1" "$ALERT_URL" >/dev/null; }

serials=$(adb devices | awk 'NR>1 && $2=="device"{print $1}')
count=$(echo "$serials" | grep -c .)
[ "$count" -lt "$EXPECTED" ] && alert "Phone farm: only $count/$EXPECTED phones online"

for s in $serials; do
  b=$(adb -s "$s" shell dumpsys battery)
  lvl=$(awk -F': ' '/^ *level:/{print $2; exit}' <<<"$b")
  tmp=$(awk -F': ' '/^ *temperature:/{print $2/10; exit}' <<<"$b")
  echo "$(date -Is),$s,$lvl,$tmp" >> "$LOG"
  if awk -v t="$tmp" 'BEGIN{exit !(t>=40)}'; then
    alert "Phone farm: $s battery at ${tmp}C"
  fi
done''', "bash")}
{code('''chmod +x ~/pf/pf-health.sh
crontab -e
# add these two lines:
PATH=/opt/platform-tools:/usr/local/bin:/usr/bin:/bin
*/10 * * * * ALERT_URL=https://your-webhook-url ~/pf/pf-health.sh''', "bash")}
<h2>12.2 Maintenance schedule</h2>
<table>
<tr><th style="width:15%">When</th><th>Task</th></tr>
<tr><td><b>Every 10 min</b></td><td>Health script (automatic): phones online, battery temperatures</td></tr>
<tr><td><b>Weekly</b></td><td>Look over the rack: swelling, loose cables, dust. Reboot the phones one after another (<code>adb -s SERIAL reboot</code>, one every minute). Check free disk space on the host computer.</td></tr>
<tr><td><b>Monthly</b></td><td>Check battery health (Samsung Members). Clean the fan. Press the UPS self-test button. Update the host computer (<code>apt upgrade</code>). Check the extinguisher gauge.</td></tr>
<tr><td><b>Quarterly</b></td><td>Phone OS and app updates: update <b>one</b> phone, run your jobs on it for a day, then update the rest.</td></tr>
<tr><td><b>Yearly</b></td><td>Replace any phone with a weak or swollen battery. Replace cables that have failed before. Check the age of the UPS battery.</td></tr>
</table>
<h2>12.3 Remote recovery ladder</h2>
<ol class="steps">
  <li>A single phone stops responding: <code>adb -s SERIAL reboot</code>.</li>
  <li>adb itself is stuck: <code>adb kill-server &amp;&amp; adb start-server</code>, then <code>docker compose restart stf</code>.</li>
  <li>The hub has locked up and several phones are missing: switch the <b>Kasa smart plug</b> off for 10 seconds, then back on.</li>
  <li>Still broken: reboot the host computer over SSH or Tailscale. Go to the rack in person only if this fails.</li>
</ol>
</div>
""")

# ------------------------------------------------------------------ 13 TROUBLESHOOTING
A(f"""
<div class="flow">
<h1><span class="num">13</span>Troubleshooting</h1>
<table>
<tr><th style="width:27%">Symptom</th><th style="width:30%">Likely cause</th><th>Fix</th></tr>
<tr><td>A phone is missing from <code>adb devices</code></td><td>Charge-only cable, bad port, or USB debugging off</td><td>Swap the cable first, then try another port. Check <code>lsusb -d 04e8:</code>. Confirm that USB debugging is on.</td></tr>
<tr><td><code>unauthorized</code></td><td>The prompt wasn't accepted, or keys were reset</td><td>Unlock the phone and accept the prompt with <i>Always allow</i>. Turn on <i>Disable adb authorization timeout</i>.</td></tr>
<tr><td>Phones drop off at random</td><td>USB autosuspend, a weak hub power supply, or a flaky cable</td><td>Confirm autosuspend prints -1. Check the hub's supply and wiring. Replace the cable of the phone that drops most.</td></tr>
<tr><td>All phones drop at the same moment</td><td>The adb server restarted, or two adb versions are running</td><td>Use one adb everywhere (section 6.3). Look in your shell history for another tool that starts its own adb.</td></tr>
<tr><td>Battery drains while plugged in</td><td>Port delivers too little current, cable too long, or screen on all the time</td><td>Measure with the USB meter. Use the 1 ft cables. Let the screen sleep and lower the brightness.</td></tr>
<tr><td>A phone runs hot (over 40 °C)</td><td>No airflow, phones packed tightly, or long screen-on time</td><td>Fan on, gaps between phones, screen off. Check the room temperature.</td></tr>
<tr><td>A phone rebooted overnight</td><td>Samsung auto-restart or an OS update</td><td>Turn off Auto optimization restart and auto system updates (section 7.1).</td></tr>
<tr><td>Black screen in STF</td><td>The phone runs an Android version STF doesn't support</td><td>View it with scrcpy instead, and check the STF releases page for updates.</td></tr>
<tr><td>scrcpy is choppy with 10 windows open</td><td>The shared USB 2.0 link is saturated</td><td>Use <code>--max-size 640 --video-bit-rate 2M --max-fps 15</code>, and only mirror the phones you're watching.</td></tr>
<tr><td>The hub resets when all phones charge at once</td><td>The power supply is overloaded</td><td>Charge in batches (unplug some). Keep the 80% cap on. Confirm the supply is the 12 V 10 A brick.</td></tr>
<tr><td>Automation taps land in the wrong place</td><td>Animations are on, or the screen was off</td><td>Run the section 7.2 commands again. Call <code>d.screen_on()</code> at the start of every job.</td></tr>
</table>
</div>
""")

# ------------------------------------------------------------------ 14 SCALING + REFERENCE
A(f"""
<div class="flow">
<h1><span class="num">14</span>Scaling past 10, quick reference and sources</h1>
<h2>Growing the lab</h2>
<table>
<tr><th style="width:18%">Phones</th><th>What changes</th></tr>
<tr><td><b>11–20</b></td><td>Add a second 10-port hub on a <b>different</b> rear USB port. Check with <code>lsusb -t</code> that it lands on a separate controller if you can. Add a second rack and fan. The UPS still has headroom.</td></tr>
<tr><td><b>20–30</b></td><td>Watch the USB controller limits (<code>dmesg</code> errors about not enough bandwidth or resources). Add a PCIe USB card or a second host computer. Consider a 1000 VA UPS.</td></tr>
<tr><td><b>30+</b></td><td>Use several host computers, each running an STF provider for its own phones, with one central STF app and database. Dedicate a circuit and put the rack in a ventilated cabinet.</td></tr>
</table>
<h2>Command cheat sheet</h2>
<table>
<tr><th style="width:46%">Command</th><th>What it does</th></tr>
<tr><td><code>adb devices -l</code></td><td>Lists phones, their state and model</td></tr>
<tr><td><code>adb -s SERIAL shell</code></td><td>Opens a shell on one phone</td></tr>
<tr><td><code>adb -s SERIAL install app.apk</code></td><td>Installs an app</td></tr>
<tr><td><code>adb -s SERIAL reboot</code></td><td>Reboots one phone</td></tr>
<tr><td><code>adb -s SERIAL shell input keyevent KEYCODE_WAKEUP</code></td><td>Wakes the screen</td></tr>
<tr><td><code>adb -s SERIAL shell dumpsys battery</code></td><td>Shows battery level, temperature and status</td></tr>
<tr><td><code>adb -s SERIAL exec-out screencap -p &gt; s.png</code></td><td>Takes a screenshot</td></tr>
<tr><td><code>adb kill-server &amp;&amp; adb start-server</code></td><td>Resets adb</td></tr>
<tr><td><code>scrcpy -s SERIAL --turn-screen-off</code></td><td>Mirrors and controls one phone</td></tr>
<tr><td><code>docker compose logs -f stf</code></td><td>Shows the STF logs</td></tr>
<tr><td><code>lsusb -d 04e8: | wc -l</code></td><td>Counts the Samsung phones on USB</td></tr>
</table>
<h2>Sources</h2>
<ul class="small">
  <li>scrcpy: <a href="https://github.com/Genymobile/scrcpy">github.com/Genymobile/scrcpy</a> (options, SSH tunnel method)</li>
  <li>DeviceFarmer STF: <a href="https://github.com/DeviceFarmer/stf">github.com/DeviceFarmer/stf</a> and <a href="https://hub.docker.com/r/devicefarmer/stf">hub.docker.com/r/devicefarmer/stf</a></li>
  <li>uiautomator2: <a href="https://github.com/openatx/uiautomator2">github.com/openatx/uiautomator2</a></li>
  <li>Android platform-tools: <a href="https://developer.android.com/tools/releases/platform-tools">developer.android.com/tools/releases/platform-tools</a></li>
  <li>Linux USB power management (autosuspend): <a href="https://docs.kernel.org/driver-api/usb/power-management.html">docs.kernel.org</a></li>
  <li>Samsung Battery protection: Samsung support, "Protect battery / Battery protection" (One UI)</li>
  <li>Pixel 7a battery program: Google Pixel support, Extended Repair Program (April 2025)</li>
  <li>Equipment prices and links: <a href="{SHEET_URL}">Phone Farm Equipment List (live sheet)</a></li>
</ul>
</div>
""")

doc = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>10-Phone Farm Setup Guide</title>
<style>{CSS}</style></head><body>{''.join(parts)}</body></html>"""
from bs4 import BeautifulSoup, Tag
soup = BeautifulSoup(doc, "html.parser")
def nxt(el):
    el = el.next_sibling
    while el is not None and not isinstance(el, Tag):
        el = el.next_sibling
    return el
for h1 in soup.find_all("h1"):
    if h1.find_parent(class_="cover-band"):
        continue
    group = [h1]
    el = nxt(h1)
    if el is not None and "lede" in (el.get("class") or []):
        group.append(el); el = nxt(el)
    if el is not None and el.name in ("h2", "h3"):
        group.append(el); el = nxt(el)
        if el is not None and el.name == "p":
            group.append(el); el = nxt(el)
    if el is not None and el.name != "h2":
        group.append(el)
    wrap = soup.new_tag("div", attrs={"class": "keep"})
    h1.insert_before(wrap)
    for g in group:
        wrap.append(g.extract())
doc = str(soup)
open(HERE / "guide.html", "w").write(doc)
print("written", len(doc))
