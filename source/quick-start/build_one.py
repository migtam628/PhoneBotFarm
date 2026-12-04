from pathlib import Path
HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent / "docs"
import ast, html, re, sys
sys.path.insert(0, str(HERE))
import onediagrams as D

_src = open(HERE.parent / "setup-guide" / "build.py").read()
BASE = next(n.value.value for n in ast.parse(_src).body
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "CSS")
SHEET_URL = "https://claude.ai/artifact/WMVbRxpJR9KKWviq7iXfps"

CSS = BASE + """
body { font-size: 9.5pt; line-height: 1.36; }
.top { display:flex; gap:12pt; align-items:stretch; margin-bottom:7pt; }
.band { flex:1; background:#0b1f3a; color:#fff; border-radius:10pt; padding:9pt 15pt 9pt; }
.band .eyebrow { font-size:7.2pt; letter-spacing:1.4pt; text-transform:uppercase; color:#93c5fd; font-weight:700; }
.band h1 { color:#fff; font-size:19pt; margin:3pt 0 3pt; }
.band .sub { font-size:9.5pt; color:#cbd5e1; }
.facts { width:2.05in; display:flex; flex-direction:column; gap:4pt; }
.facts div { flex:1; background:#f1f5f9; border-radius:7pt; padding:4pt 9pt; display:flex; align-items:center; gap:7pt; }
.facts .v { font-size:13pt; font-weight:700; color:#0b1f3a; min-width:0.62in; }
.facts .k { font-size:8.2pt; color:#475569; line-height:1.2; }
.hero { margin:4pt auto 5pt; width:94%; }
.grid { display:grid; grid-template-columns: 1fr 1fr; gap:5pt 9pt; }
.card { border:1px solid #e2e8f0; border-radius:8pt; padding:5pt 9pt 4pt; }
.card h2 { font-size:10.8pt; margin:0 0 3pt; display:flex; align-items:center; gap:6pt; }
.card h2 .n { display:inline-flex; width:15pt; height:15pt; border-radius:50%; background:#2563eb; color:#fff; font-size:8.5pt; align-items:center; justify-content:center; flex:none; }
.card h2 .t { font-weight:500; color:#64748b; font-size:8.6pt; margin-left:auto; }
.card ul { margin:0; padding-left:12pt; }
.card li { margin-bottom:1.5pt; }
.card p { margin:0 0 3pt; }
.split { display:flex; gap:8pt; align-items:flex-start; }
.split > .txt { flex:1; }
.code { padding:5pt 8pt; margin:3pt 0 3pt; border-radius:5pt; }
.code pre { font-size:7.3pt; line-height:1.38; }
.code .lang { display:none; }
.mini { width:100%; border-collapse:collapse; font-size:8.6pt; margin:2pt 0 3pt; }
.mini td { padding:1.5pt 4pt; border-bottom:1px solid #e2e8f0; vertical-align:top; }
.mini td:first-child { white-space:nowrap; }
.bottom { display:flex; gap:9pt; margin-top:5pt; }
.bottom .callout { flex:1; margin:0; padding:6pt 10pt; font-size:9.2pt; }
.bottom .callout p { margin:0; }
.foot { margin-top:5pt; font-size:7.6pt; color:#64748b; display:flex; justify-content:space-between; }
"""


def code(s):
    out = []
    for ln in s.strip("\n").split("\n"):
        e = html.escape(ln)
        m = re.match(r"^(\s*)(#.*)$", e)
        if m:
            e = f'{m.group(1)}<span class="c">{m.group(2)}</span>'
        else:
            m = re.search(r"(\s{2,}#\s.*)$", e)
            if m:
                e = e[: m.start()] + f'<span class="c">{m.group(1)}</span>'
        out.append(e)
    return '<div class="code"><pre>' + "\n".join(out) + "</pre></div>"


def card(n, title, body, t=""):
    tt = f'<span class="t">{t}</span>' if t else ""
    return f'<div class="card"><h2><span class="n">{n}</span>{title}{tt}</h2>{body}</div>'


cards = [
card(1, "Buy the gear", f"""
<ul>
<li>10 renewed Galaxy A16 5G phones, a 10-port powered USB hub, 1 ft cables, a rack, a fan, a UPS, a fire extinguisher and a Beelink mini PC as the host.</li>
<li>Required gear <b>$2,016</b>, everything <b>$2,255</b> (Dec 2026). Links and live prices: <a href="{SHEET_URL}">Equipment sheet</a>.</li>
</ul>""", "~1 h to unbox"),
card(2, "Check and label each phone", f"""
<ul>
<li>Return any phone that's swollen, has a weak battery or is locked to an old owner's account.</li>
</ul>
<div class="split" style="align-items:center"><div class="txt"><ul><li>Label PF-01 to PF-10 on the back, both cable ends and the hub port.</li></ul></div><div style="width:1.45in">{D.labels()}</div></div>"""),
card(3, "Assemble and wire", """
<ul>
<li>Hub port N → phone PF-N. Hub cable → a <b>rear</b> USB 3 port on the host.</li>
<li>Hub power → smart plug → UPS battery outlet, like the host and network gear.</li>
<li>Fan along the row, gaps between phones. <b>Never</b> plug a power strip into the UPS.</li>
</ul>""", "~1.5 h"),
card(4, "Install Ubuntu on the host", """
<ul>
<li>Write Ubuntu Server 24.04 LTS to a USB stick (balenaEtcher) and boot it (F7).</li>
<li>Use the entire disk, name it <code>pf-host</code>, tick <i>Install OpenSSH server</i>.</li>
<li>BIOS (Del): <i>Restore on AC Power Loss</i> → <b>Power On</b>. Then <code>ssh you@pf-host</code>.</li>
</ul>""", "~1.5 h with step 5"),
card(5, "Install Google's adb", code("""
sudo apt -y install unzip \\
  android-sdk-platform-tools-common
U=https://dl.google.com/android/repository
Z=platform-tools-latest-linux.zip
curl -LO $U/$Z && sudo unzip -o $Z -d /opt
echo 'PATH=/opt/platform-tools:$PATH' >>~/.bashrc
sudo usermod -aG plugdev $USER   # log out, in""") + "<p>Then turn off USB autosuspend (guide 6.4).</p>"),
card(6, "Set up each phone", f"""
<div class="split"><div class="txt"><ul>
<li><b>Battery protection: Maximum (80%).</b> Screen lock: None.</li>
<li>Tap <i>Build number</i> 7 times. Turn on USB debugging and <i>Disable adb authorization timeout</i>.</li>
<li>Auto updates and auto restart off.</li>
<li>Plug in and tap <i>Always allow</i>.</li>
</ul></div><div style="width:0.86in">{D.settings_phone()}</div></div>""", "~10 min each"),
card(7, "Apply settings and map the ports", """
<ul>
<li>Run the guide 7.2 loop: animations off and a 2&#8209;minute screen timeout on all ten.</li>
<li>Replug cables one by one to match each serial to its port. Save them in <code>~/pf/phones.csv</code>.</li>
</ul>"""),
card(8, "Check all ten", code("""
adb devices -l          # 10 lines say "device"
lsusb -d 04e8: | wc -l  # prints 10""") + """
<table class="mini">
<tr><td><code>unauthorized</code></td><td>Unlock it, tap Allow, tick Always allow.</td></tr>
<tr><td><code>offline</code>, missing</td><td>Replug or swap port; restart adb.</td></tr>
</table>"""),
]

doc = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Phone Farm Quick Start</title>
<style>{CSS}</style></head><body>
<div class="top">
  <div class="band">
    <div class="eyebrow">Quick start · MT Tech Services test lab · December 2026</div>
    <h1>10-Phone Farm Setup on One Page</h1>
    <div class="sub">Eight steps, about 7 hours. Section numbers point to the full Phone Farm Setup Guide.</div>
  </div>
</div>
<div class="hero">{D.hero()}</div>
<div class="grid">{''.join(cards)}</div>
<div class="bottom">
  <div class="callout danger"><div class="ct">Safety: the batteries are the real risk</div><p>Keep the 80% cap, fan and gaps. Alert at <b>35 °C</b>, check at <b>40 °C</b>, unplug at <b>45 °C</b>. Swollen phone: unplug, power off, metal tray away from anything that burns.</p></div>
  <div class="callout note"><div class="ct">Next, in the full guide</div><p>Phones on their own Wi-Fi, <b>PF-LAB on VLAN 60</b> (11), STF dashboard (9), automation (10), health checks (12). Public IP per phone: companion guide.</p></div>
</div>
</body></html>"""
open(HERE / "onepager.html", "w").write(doc)
print("ok")
