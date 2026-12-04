from pathlib import Path
HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent / "docs"
import ast
import html
import re
import sys

sys.path.insert(0, str(HERE))
import ipdiagrams as D

# Reuse the main guide's stylesheet so both PDFs match.
_src = open(HERE.parent / "setup-guide" / "build.py").read()
CSS = next(n.value.value for n in ast.parse(_src).body
           if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "CSS")
CSS += """
.cover-band { padding: 22pt 22pt 18pt; }
.toc li { padding: 3pt 0; }
.codewrap { break-inside: avoid; padding-top: 6pt; margin-bottom: 10pt; }
.codewrap .code { margin: 0; }
.badge { display:inline-block; font-size:8pt; font-weight:700; padding:1pt 6pt; border-radius:8pt; margin-right:4pt; }
.b-a { background:#dbeafe; color:#1d4ed8; } .b-b { background:#ede9fe; color:#5b21b6; } .b-c { background:#d1fae5; color:#047857; }
td.yes { color:#047857; font-weight:600; } td.no { color:#b91c1c; font-weight:600; } td.mid { color:#b45309; font-weight:600; }
"""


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
    return f'<div class="codewrap"><div class="code">{label}<pre>' + "\n".join(out) + "</pre></div></div>"


def fig(name, caption):
    return f'<figure>{D.ALL[name]()}<figcaption>{caption}</figcaption></figure>'


def callout(kind, title, body):
    return f'<div class="callout {kind}"><div class="ct">{title}</div>{body}</div>'


parts = []
A = parts.append

# ------------------------------------------------------------------ COVER
A(f"""
<div class="cover-band">
  <div class="eyebrow">Companion guide · MT Tech Services test lab · December 2026</div>
  <h1>One Public IP<br>per Phone</h1>
  <div class="sub">Three ways to give each of the ten test phones its own internet address, so you can test your technician and client apps the way real users reach them. Includes VyOS steps, diagrams, checks and how to undo each change.</div>
</div>
<div class="kv">
  <div><div class="v">3</div><div class="k">options: IPv6, static IPv4 block, SIM per phone</div></div>
  <div><div class="v">$0</div><div class="k">to start with IPv6 on your AT&amp;T Fiber</div></div>
  <div><div class="v">10</div><div class="k">phones, PF-01 to PF-10</div></div>
  <div><div class="v">~1 h</div><div class="k">to set up option A, start to finish</div></div>
</div>
{fig("before_after", "Figure 1. Today VyOS hides all ten phones behind your one AT&amp;T address (left). This guide gives each phone an address of its own (right), so your servers see ten separate clients.")}
{callout("note", "Scope", "<p>This guide is for testing your own MT Tech Services apps and servers: per-IP rate limits, IP allowlists, login security alerts, audit logs and real network conditions. It uses addresses your ISP or carrier assigns to you. It doesn't cover proxy services or rotating addresses to disguise traffic.</p>")}
<h2>Contents</h2>
<ul class="toc">
  <li><span class="tn">1</span>Choose an option</li>
  <li><span class="tn">2</span>Before you start</li>
  <li><span class="tn">3</span>Option A: IPv6 for every phone</li>
  <li><span class="tn">4</span>Option B: Static IPv4 block</li>
  <li><span class="tn">5</span>Option C: A SIM in each phone</li>
  <li><span class="tn">6</span>Test your apps</li>
  <li><span class="tn">7</span>Troubleshooting and undo</li>
</ul>
""")

# ------------------------------------------------------------------ 1 CHOOSE
A(f"""
<div class="section">
<h1><span class="num">1</span>Choose an option</h1>
<p class="lede">All three work with your current network: AT&amp;T Fiber (BGW320 in IP passthrough) as the main connection, VyOS behind it, and the phones on VLAN 60. You can combine them, for example IPv6 for daily work and SIMs for field-condition tests.</p>
<table>
<tr><th style="width:24%"></th><th style="width:25%"><span class="badge b-a">A</span>IPv6</th><th style="width:25%"><span class="badge b-b">B</span>Static IPv4 block</th><th><span class="badge b-c">C</span>SIM in each phone</th></tr>
<tr><td><b>Monthly cost</b></td><td class="yes">Free</td><td class="mid">AT&amp;T add-on, priced by quote</td><td class="mid">One data plan per phone</td></tr>
<tr><td><b>Unique address per phone</b></td><td class="yes">Yes</td><td class="yes">Yes</td><td class="mid">IPv6 yes; IPv4 shared by the carrier</td></tr>
<tr><td><b>Address stays the same</b></td><td class="no">No, changes about daily</td><td class="yes">Yes, never changes</td><td class="no">No</td></tr>
<tr><td><b>Works if your servers are IPv4-only</b></td><td class="no">No</td><td class="yes">Yes</td><td class="mid">Yes, but over a shared IPv4</td></tr>
<tr><td><b>Matches techs in the field</b></td><td>No, home network</td><td>No, home network</td><td class="yes">Yes, real cellular</td></tr>
<tr><td><b>Setup time</b></td><td>About 1 hour</td><td>About 1 hour, after AT&amp;T sets up the block</td><td>About 15 minutes per phone</td></tr>
<tr><td><b>Reachable from the internet</b></td><td>No, blocked by the firewall in 3.3</td><td>No, there are no port forwards</td><td>No, the carrier blocks it</td></tr>
</table>
{fig("decision", "Figure 2. Pick by what you need to test. If unsure, start with A: it costs nothing and takes about an hour.")}
{callout("tip", "Check if your servers accept IPv6", "<p>From any machine with IPv6, run <code>dig AAAA api.yourdomain.com +short</code>. If it prints an address, run <code>curl -6 -s https://api.yourdomain.com/health</code> (or any endpoint you have). A normal reply means option A will reach your apps. No AAAA record means your servers only use IPv4, so use option B or C.</p>")}
</div>
""")

# ------------------------------------------------------------------ 2 BEFORE YOU START
A(f"""
<div class="section">
<h1><span class="num">2</span>Before you start</h1>
<p class="lede">Do these three things first, whichever option you choose. They make each phone easy to find, make every router change reversible, and give you one way to check the result.</p>
<h2>2.1 Give each phone a fixed local address</h2>
<p>Android uses a random Wi-Fi MAC address for each network by default. That breaks address reservations, so switch each phone to its real MAC first.</p>
{fig("mac_screens", "Figure 3. On each phone: open the PF-LAB network's settings, set MAC address type to Phone MAC, then copy the Wi-Fi MAC address from About phone › Status information. Menu names can differ slightly between One UI versions.")}
<p>Add the MAC addresses to <code>~/pf/phones.csv</code> on the host, then reserve one address per phone on VyOS. Use addresses outside the 100–200 range the router hands out on its own:</p>
{code('''configure
set service dhcp-server shared-network-name PFLAB subnet 192.168.60.0/24 static-mapping PF-01 ip-address 192.168.60.11
set service dhcp-server shared-network-name PFLAB subnet 192.168.60.0/24 static-mapping PF-01 mac aa:bb:cc:dd:ee:01
# repeat both lines for PF-02 (.12) through PF-10 (.20)
commit
save''', "VyOS")}
<p>Turn Wi-Fi off and on again on each phone so it picks up its new address: PF-01 gets 192.168.60.11, PF-02 gets .12, and so on up to PF-10 at .20.</p>

<h2>2.2 Make every router change reversible</h2>
<p>Save a copy of the working configuration before you change anything. Then apply each change with <code>commit-confirm</code> instead of <code>commit</code>:</p>
{code('''configure
save /config/before-public-ip.boot     # a copy you can load later
# ... make the changes from section 3 or 4 ...
commit-confirm 10                      # apply, with a 10-minute safety timer
# test that you can still reach the router and the internet, then:
confirm
save''', "VyOS")}
{callout("warn", "How commit-confirm protects you", "<p>If you don't type <code>confirm</code> within 10 minutes, VyOS reboots into the configuration from before your change. So if a change cuts you off from the router, wait 10 minutes and it fixes itself. To undo everything later, run <code>load /config/before-public-ip.boot</code>, then <code>commit</code> and <code>save</code>.</p>")}

<h2>2.3 Add a test page to your own server</h2>
<p>You need one way to see which address each phone arrives from. Add a tiny <code>/whoami</code> endpoint to a server you control. It replies with the caller's address, and the access log records it along with the phone's label.</p>
<div class="cols">
<div>{code('''location = /whoami {
    default_type text/plain;
    return 200 "$remote_addr\\n";
}''', "nginx")}</div>
<div>{code('''// Express: behind a proxy, set
// app.set('trust proxy', 1) first
app.get('/whoami', (req, res) =>
  res.type('text').send(req.ip + '\\n'));''', "node")}</div>
</div>
<p>Then save this script on the host as <code>~/pf/whoami.sh</code>. It opens the test page on every phone, tagged with that phone's label. Open Chrome once on each phone first and finish its welcome screens, or the page won't load.</p>
{code('''#!/usr/bin/env bash
# Open the whoami page on every phone, one at a time.
URL="https://api.yourdomain.com/whoami"
tail -n +2 ~/pf/phones.csv | while IFS=, read -r label serial port _; do
  adb -s "$serial" shell am start -a android.intent.action.VIEW \\
      -d "'$URL?phone=$label'" < /dev/null > /dev/null
  echo "opened on $label"
  sleep 3
done''', "bash")}
<p>Run it with <code>bash ~/pf/whoami.sh</code>. Then, on the server, <code>grep 'whoami?phone=' /var/log/nginx/access.log | tail -n 10</code> lists the address each phone arrived from.</p>
{fig("verify_flow", "Figure 4. How the check works. The host tells each phone to open the test page. Your server logs the address each request came from. Ten different addresses means the setup works.").replace("<figure>", '<figure style="width:86%;margin-left:auto;margin-right:auto">')}
</div>
""")

# ------------------------------------------------------------------ 3 IPv6
A(f"""
<div class="section">
<h1><span class="num">3</span>Option A: IPv6 for every phone</h1>
<p class="lede">AT&amp;T Fiber gives your connection a large block of IPv6 addresses. VyOS asks the gateway for one /64 block for VLAN 60 and announces it on the phones' Wi-Fi. Each phone then creates its own public IPv6 address automatically.</p>
{fig("ipv6_flow", "Figure 5. VyOS requests a /64 from the BGW320 (prefix delegation) and announces it to the phones (router advertisements). Each phone adds its own random ending, so all ten addresses are different.")}
<h2>3.1 Check the gateway settings</h2>
<ol class="steps">
  <li>On a computer on your network, open <code>http://192.168.1.254</code> (the BGW320's settings page). You'll need the Device Access Code printed on the label on the side of the gateway.</li>
  <li>Go to <b>Home Network › IPv6</b>. Make sure <b>IPv6</b>, <b>DHCPv6</b> and <b>DHCPv6 Prefix Delegation</b> are all <b>On</b>. Save if you changed anything. Menu names can vary slightly with the gateway's firmware.</li>
  <li>Leave <b>IP Passthrough</b> to VyOS as it is.</li>
</ol>
<h2>3.2 Ask for the block and announce it to the phones</h2>
<p>In the commands below, <code>eth0</code> is VyOS's port to the BGW320 and <code>eth1.60</code> is VLAN 60. Change the names if yours differ.</p>
{code('''configure
save /config/before-public-ip.boot
# accept the default route from the BGW320
set interfaces ethernet eth0 ipv6 address autoconf
# ask the BGW320 for one /64 and put it on VLAN 60 (router = ::1)
set interfaces ethernet eth0 dhcpv6-options pd 0 length 64
set interfaces ethernet eth0 dhcpv6-options pd 0 interface eth1.60 address 1
set interfaces ethernet eth0 dhcpv6-options pd 0 interface eth1.60 sla-id 0
# announce that /64 on the phones' Wi-Fi
set service router-advert interface eth1.60 prefix ::/64''', "VyOS")}
<p class="small"><code>prefix ::/64</code> tells VyOS to announce whatever /64 AT&amp;T delegated, so you don't need to type the real prefix. If it changes, the announcement follows automatically.</p>

<h2>3.3 Block incoming connections</h2>
<p>With IPv6 there's no NAT, so the firewall must stop the internet from reaching the phones and the router directly. Outgoing traffic and its replies still work.</p>
{code('''# phones: allow replies, drop new connections from the internet
set firewall ipv6 forward filter rule 10 action accept
set firewall ipv6 forward filter rule 10 state established
set firewall ipv6 forward filter rule 10 state related
set firewall ipv6 forward filter rule 20 action drop
set firewall ipv6 forward filter rule 20 inbound-interface name eth0
set firewall ipv6 forward filter rule 20 state new
# the router itself: allow replies, ICMPv6 and DHCPv6, drop the rest from eth0
set firewall ipv6 input filter rule 10 action accept
set firewall ipv6 input filter rule 10 state established
set firewall ipv6 input filter rule 10 state related
set firewall ipv6 input filter rule 20 action accept
set firewall ipv6 input filter rule 20 protocol ipv6-icmp
set firewall ipv6 input filter rule 30 action accept
set firewall ipv6 input filter rule 30 protocol udp
set firewall ipv6 input filter rule 30 destination port 546
set firewall ipv6 input filter rule 40 action drop
set firewall ipv6 input filter rule 40 inbound-interface name eth0
commit-confirm 10''', "VyOS")}
{callout("warn", "If you already have IPv6 firewall rules", "<p>Merge these into your existing rule numbers instead of pasting them over. If your main LAN also has IPv6, copy your VLAN 60 isolation rules from the main guide (section 11) to IPv6 too, so the phones can't reach your other devices.</p>")}

<h2>3.4 Check it</h2>
<ol class="steps">
  <li><b>Router.</b> In VyOS, run <code>show interfaces ethernet eth1 vif 60</code>. You should see an address ending in <code>::1/64</code> that starts with 2600 or another public prefix (not fe80).</li>
  <li><b>Phones.</b> On the host, list each phone's public IPv6 addresses:
  {code('''tail -n +2 ~/pf/phones.csv | while IFS=, read -r label serial _; do
  echo "== $label"
  adb -s "$serial" shell ip -6 addr show wlan0 scope global < /dev/null | grep inet6
done''', "bash")}</li>
  <li><b>Internet.</b> If everything looks right, type <code>confirm</code> and <code>save</code> in VyOS. Then run <code>~/pf/whoami.sh</code> from section 2.3. Your server's log should show ten different IPv6 addresses.</li>
</ol>
{callout("note", "Why the addresses change", "<p>Android picks a fresh random ending for outgoing connections about once a day, for privacy. Each phone always has its own address, but not the same one tomorrow. AT&amp;T can also change your /64, for example after the gateway restarts. If a test needs addresses that never change, use option B.</p>")}
</div>
""")

# ------------------------------------------------------------------ 4 STATIC BLOCK
A(f"""
<div class="section">
<h1><span class="num">4</span>Option B: Static IPv4 block</h1>
<p class="lede">Buy a block of fixed public IPv4 addresses from AT&amp;T, then tell VyOS to send each phone's traffic out from its own address. Use this when your servers are IPv4-only, or when you test features that need addresses that never change, like IP allowlists.</p>
{fig("static_map", "Figure 6. Each phone's local address is mapped to its own public address by one NAT rule. A block of 16 addresses (/28) leaves 13 usable: ten for the phones and three spare. A block of 8 leaves only 5, which isn't enough.")}
<h2>4.1 Order the block</h2>
<ol class="steps">
  <li>Call AT&amp;T and ask to add a <b>block of 16 static IP addresses (a /28)</b> to your Fiber account. AT&amp;T prices static IPs by quote.</li>
  <li>Write down what they give you: the <b>block</b> (for example 203.0.113.0/28), the <b>gateway address</b> (usually the second-to-last address, .14 here) and the <b>subnet mask</b> (255.255.255.240).</li>
  <li>Ask them to confirm the BGW320 settings for your account while you're on the phone. AT&amp;T offers help configuring the gateway for static addresses.</li>
</ol>
<h2>4.2 Turn on the block on the BGW320</h2>
<ol class="steps">
  <li>Open <code>http://192.168.1.254</code> and go to <b>Home Network › Subnets &amp; DHCP</b>.</li>
  <li>Under <b>Public Subnet</b>, set <b>Public Subnet Enable</b> to <b>On</b>.</li>
  <li>Enter the <b>gateway address</b> AT&amp;T gave you and the <b>subnet mask</b>, then save. Keep IP Passthrough to VyOS turned on.</li>
</ol>
<h2>4.3 Map each phone to its address on VyOS</h2>
<div class="keep"><p>This plan keeps every number lined up:</p>
<table>
<tr><th>Phone</th><th>Local IP</th><th class="n">NAT rule (option B)</th><th>Public IP (option B example)</th></tr>
<tr><td>PF-01</td><td class="mono">192.168.60.11</td><td class="n">11</td><td class="mono">203.0.113.1</td></tr>
<tr><td>PF-02</td><td class="mono">192.168.60.12</td><td class="n">12</td><td class="mono">203.0.113.2</td></tr>
<tr><td>PF-03 … PF-09</td><td class="mono">192.168.60.13 … .19</td><td class="n">13 … 19</td><td class="mono">203.0.113.3 … .9</td></tr>
<tr><td>PF-10</td><td class="mono">192.168.60.20</td><td class="n">20</td><td class="mono">203.0.113.10</td></tr>
</table>
<p class="small">203.0.113.0/28 is a documentation example. Use the block AT&amp;T gives you.</p></div>
<p>Each phone needs the public address added to VyOS's <code>eth0</code> port and one NAT rule. Rather than typing 50 lines, run this on the host to write them for you:</p>
{code('''BLOCK=203.0.113        # first three parts of your block
for n in $(seq 1 10); do
  r=$((n + 10))
  echo "set interfaces ethernet eth0 address '$BLOCK.$n/28'"
  echo "set nat source rule $r description 'PF-$(printf %02d $n)'"
  echo "set nat source rule $r outbound-interface name eth0"
  echo "set nat source rule $r source address 192.168.60.$r"
  echo "set nat source rule $r translation address $BLOCK.$n"
done > ~/pf/static-ip-commands.txt
cat ~/pf/static-ip-commands.txt''', "bash")}
<p>Before pasting, check which number your VLAN 60 NAT rule uses: run <code>show nat source rules</code> in VyOS. Rules 11–20 must have <b>lower</b> numbers than that rule, because VyOS checks rules in order and uses the first match. If it's 20 or lower, renumber it first (for example to 100).</p>
{code('''configure
save /config/before-public-ip.boot
# paste the 50 lines from static-ip-commands.txt here
commit-confirm 10''', "VyOS")}
{callout("danger", "Keep the router closed to the internet", "<p>The new public addresses sit on VyOS itself. If you use SSH on VyOS, limit it to your LAN address so it isn't offered on them: <code>set service ssh listen-address 192.168.50.1</code> (use VyOS's own LAN address). Don't add port forwards (destination NAT) for the phones. Without them, nothing on the internet can start a connection to a phone.</p>")}
<h2>4.4 Check it</h2>
<ol class="steps">
  <li>Run <code>~/pf/whoami.sh</code>. The server log should show <code>203.0.113.1</code> for PF-01, <code>.2</code> for PF-02, and so on.</li>
  <li>In VyOS, <code>show nat source translations</code> lists the live mappings.</li>
  <li>If the addresses are right, type <code>confirm</code>, then <code>save</code>.</li>
</ol>
</div>
""")

# ------------------------------------------------------------------ 5 SIM
A(f"""
<div class="section">
<h1><span class="num">5</span>Option C: A SIM in each phone</h1>
<p class="lede">Put a data SIM in each phone and switch it from Wi-Fi to mobile data. The phones then reach your apps over the cellular network, like your technicians do in the field. adb still works over USB, so the host keeps full control.</p>
{fig("sim_flow", "Figure 7. With Wi-Fi off, each phone connects through its own SIM and carrier. The USB connection to the host doesn't change.")}
<h2>5.1 Set up each phone</h2>
<ol class="steps">
  <li><b>Get the plans.</b> One data plan per phone. The A16 5G phones in this lab are unlocked, so any carrier's SIM works. If you're testing for field techs, use the same carrier they use.</li>
  <li><b>Insert the SIM.</b> Power the phone off, open the SIM tray with the SIM tool, insert the nano-SIM and power on. Write the line's number in the <code>notes</code> column of <code>phones.csv</code>.</li>
  <li><b>Turn on mobile data.</b> Settings › Connections › Mobile networks: mobile data on. The carrier usually sets up the APN automatically.</li>
  <li><b>Switch from Wi-Fi to cellular for a test run.</b> Android prefers Wi-Fi when both are available, so turn Wi-Fi off from the host:
  {code('''adb -s SERIAL shell cmd wifi set-wifi-enabled disabled   # use cellular
adb -s SERIAL shell cmd wifi set-wifi-enabled enabled    # back to PF-LAB''', "bash")}</li>
  <li><b>Check it.</b> Run <code>~/pf/whoami.sh</code> with Wi-Fi off.</li>
</ol>
{callout("note", "What to expect from carrier addresses", "<p>Carriers share IPv4 addresses between many customers and change them often (carrier-grade NAT). Over IPv4, two phones on the same carrier can even show the same address. Over IPv6, each phone gets its own. Your apps see exactly what they'll see from techs in the field, which is the point of this option.</p>")}
{callout("tip", "Use it to test patchy networks", "<p>Cellular is where your apps meet slow uploads, dropped connections and handoffs between Wi-Fi and mobile data. Switch Wi-Fi off in the middle of a job to test offline sync and retries.</p>")}
</div>
""")

# ------------------------------------------------------------------ 6 TEST
A(f"""
<div class="section">
<h1><span class="num">6</span>Test your apps</h1>
<p class="lede">With separate addresses, the ten phones look like ten separate users on separate networks. These are the tests that need that, and the option that fits each one.</p>
<table>
<tr><th style="width:22%">Feature</th><th>What to check</th><th style="width:13%">Best option</th></tr>
<tr><td><b>Login security</b></td><td>Sign in to the same tech account from PF-01, then from PF-02. Does your app flag the new location or send a new-sign-in alert?</td><td><span class="badge b-a">A</span><span class="badge b-b">B</span></td></tr>
<tr><td><b>Per-IP rate limits</b></td><td>Push one phone over your API's limit. It should get blocked while the other nine keep working.</td><td><span class="badge b-a">A</span><span class="badge b-b">B</span></td></tr>
<tr><td><b>IP allowlists</b></td><td>Allow PF-01 to PF-03's addresses on a client portal. PF-04 must be refused with a clear message.</td><td><span class="badge b-b">B</span></td></tr>
<tr><td><b>Audit logs</b></td><td>Each job update, photo upload and signature should record the right phone's address.</td><td><span class="badge b-b">B</span></td></tr>
<tr><td><b>Sessions</b></td><td>A session started on PF-01 can't be reused from PF-02. Logging out on one phone doesn't sign out the others.</td><td><span class="badge b-a">A</span><span class="badge b-b">B</span></td></tr>
<tr><td><b>IPv6 support</b></td><td>Every part of the app works over IPv6: API, uploads, websockets, maps and push notifications.</td><td><span class="badge b-a">A</span></td></tr>
<tr><td><b>Field conditions</b></td><td>Slow or dropped connections, switching from Wi-Fi to cellular mid-job, offline sync when signal returns.</td><td><span class="badge b-c">C</span></td></tr>
</table>
{callout("warn", "Failover changes the results", "<p>If AT&amp;T goes down and VyOS switches to your T-Mobile backup, options A and B stop working: all ten phones fall back to one shared address, and the AT&amp;T IPv6 block disappears. Run <code>~/pf/whoami.sh</code> before a test session, and again if a result looks wrong.</p>")}
</div>
""")

# ------------------------------------------------------------------ 7 TROUBLESHOOT
A(f"""
<div class="section">
<h1><span class="num">7</span>Troubleshooting and undo</h1>
<table>
<tr><th style="width:27%">Symptom</th><th style="width:30%">Likely cause</th><th>Fix</th></tr>
<tr><td>Phones have no public IPv6 address</td><td>Prefix delegation is off on the BGW320, or VyOS didn't get a block</td><td>Check the three settings in 3.1. Run <code>show interfaces ethernet eth1 vif 60</code>. If there's no ::1 address, restart the BGW320, then VyOS.</td></tr>
<tr><td>IPv6 addresses but no internet</td><td>No default route, or the firewall is dropping replies</td><td>Run <code>show ipv6 route</code>: you need a default route via eth0. Check that rule 10 in both filters in 3.3 allows established and related.</td></tr>
<tr><td>whoami shows one address for every phone</td><td>Your server only has IPv4 (A), NAT rules numbered after the VLAN 60 rule (B), or failover to T-Mobile</td><td>Check the server's AAAA record (section 1). Run <code>show nat source rules</code> and renumber. Check which WAN is active.</td></tr>
<tr><td>A phone's address changed overnight</td><td>Normal for IPv6 on Android</td><td>Use option B if the test needs a fixed address.</td></tr>
<tr><td>Phones lose internet after option B</td><td>Addresses missing from eth0, wrong mask, or Public Subnet off on the BGW320</td><td>Compare <code>show interfaces ethernet eth0</code> with the block AT&amp;T gave you. Recheck 4.2.</td></tr>
<tr><td>A SIM phone still uses Wi-Fi</td><td>Android prefers Wi-Fi</td><td>Turn Wi-Fi off with the command in 5.1.</td></tr>
<tr><td>Can't reach the router after a change</td><td>A firewall or address mistake</td><td>Wait 10 minutes: <code>commit-confirm</code> restores the previous configuration.</td></tr>
</table>
<h2>Undo an option</h2>
<p>The quickest way back is the copy you saved in section 2.2:</p>
{code('''configure
load /config/before-public-ip.boot
commit
save''', "VyOS")}
<p>To remove one option and keep the rest of your later changes, delete its parts instead:</p>
<div class="cols">
<div>{code('''# Option A
delete interfaces ethernet eth0 dhcpv6-options
delete interfaces ethernet eth0 ipv6 address autoconf
delete service router-advert interface eth1.60
commit
save''', "VyOS")}</div>
<div>{code('''# Option B (repeat for 2-10 / 12-20)
delete nat source rule 11
delete interfaces ethernet eth0 address '203.0.113.1/28'
commit
save''', "VyOS")}</div>
</div>
<p>For option C, turn Wi-Fi back on with the command in 5.1 and remove the SIMs. Keep the IPv6 firewall rules from 3.3 even after removing option A. They do no harm and protect you if IPv6 is turned on later.</p>
<h2>Quick reference</h2>
<table>
<tr><th>Task</th><th>Command</th></tr>
<tr><td>See each phone's public IPv6</td><td><code>adb -s SERIAL shell ip -6 addr show wlan0 scope global</code></td></tr>
<tr><td>Check all ten from your server</td><td><code>bash ~/pf/whoami.sh</code></td></tr>
<tr><td>Phone to cellular / back to Wi-Fi</td><td><code>adb -s SERIAL shell cmd wifi set-wifi-enabled disabled</code> / <code>enabled</code></td></tr>
<tr><td>Router: VLAN 60 address</td><td><code>show interfaces ethernet eth1 vif 60</code></td></tr>
<tr><td>Router: NAT rules and live mappings</td><td><code>show nat source rules</code> · <code>show nat source translations</code></td></tr>
<tr><td>Safe apply / keep / undo</td><td><code>commit-confirm 10</code> · <code>confirm</code> · <code>load /config/before-public-ip.boot</code></td></tr>
</table>
<h2>Sources</h2>
<ul class="small">
  <li>VyOS router advertisements, including the ::/64 prefix for DHCPv6-PD: <a href="https://docs.vyos.io/en/1.4/configuration/service/router-advert.html">docs.vyos.io</a></li>
  <li>VyOS DHCPv6 prefix delegation example (pd length 64, interface, router-advert): <a href="https://forum.vyos.io/t/how-to-configure-vyos-to-be-used-with-ipv6-slaac-dhcp6-pd-from-isp/12403">forum.vyos.io</a></li>
  <li>VyOS commit-confirm (reboots into the previous configuration if not confirmed): <a href="https://docs.vyos.io/en/crux/cli.html">docs.vyos.io</a></li>
  <li>BGW320 in IP passthrough with IPv6, DHCPv6 and Prefix Delegation on, /64 delegated: <a href="https://help.firewalla.com/hc/en-us/community/posts/17426614804115/comments/17440547883667">Firewalla community</a></li>
  <li>AT&amp;T static IP blocks, usable counts and gateway Public Subnet setup: <a href="https://www.att.com/support/smallbusiness/article/internet/KM1181996/">att.com support</a></li>
  <li>Main build guide and equipment sheet: Phone Farm Setup Guide (PDF) and <a href="https://claude.ai/artifact/WMVbRxpJR9KKWviq7iXfps">Phone Farm Equipment List</a></li>
</ul>
</div>
""")

doc = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>One Public IP per Phone</title>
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
# keep each h2 with the element after it
for h2 in soup.find_all("h2"):
    if h2.find_parent(class_="keep"):
        continue
    el = nxt(h2)
    wrap = soup.new_tag("div", attrs={"class": "keep"})
    h2.insert_before(wrap)
    wrap.append(h2.extract())
    if el is not None and el.name not in ("h2", "h1"):
        wrap.append(el.extract())
open(HERE / "ipguide.html", "w").write(str(soup))
print("written")
