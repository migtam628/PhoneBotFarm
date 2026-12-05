#!/usr/bin/env python3
"""Fake `maestro test` for the tests and the demo. No phones or Java needed.

Writes a JUnit report like Maestro's. A flow fails on a phone when its name (or file
name) is a line in $FAKE/maestro-fail/SERIAL. $FAKE/maestro-crash/SERIAL makes Maestro
print that file and exit without a report. $FAKE/maestro-hang makes it run until it is
stopped (every phone, or only the serials listed in the file). Every call is appended to $FAKE/maestro-calls.jsonl.
"""
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from xml.sax.saxutils import quoteattr

F = Path(os.environ["FAKE"])
sys.stdout.reconfigure(encoding="utf-8")  # Maestro prints ✅/❌; Windows pipes default to cp1252


def append(path: Path, line: str) -> None:
    """Append one line to a log several fake processes write at once. Windows appends
    aren't atomic, so there a lock directory (only one process can create it) guards it."""
    lock, got = path.with_name(path.name + ".lock"), False
    if os.name == "nt":
        for _ in range(500):
            try:
                os.mkdir(lock)
                got = True
                break
            except OSError:
                time.sleep(0.01)
    try:
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line)
    finally:
        if got:
            os.rmdir(lock)
argv = sys.argv[1:]
if argv[:1] == ["--version"]:
    print("2.13.0")
    sys.exit(0)
assert argv[0] == "test", argv
opts, flows, env = {}, [], {}
i = 1
while i < len(argv):
    a = argv[i]
    if a in ("--device", "--udid", "--driver-host-port", "--format", "--output", "--test-output-dir",
             "--debug-output", "--include-tags", "--exclude-tags"):
        opts[a] = argv[i + 1]
        i += 2
    elif a == "-e":
        k, v = argv[i + 1].split("=", 1)
        env[k] = v
        i += 2
    elif a.startswith("-"):
        opts[a] = True
        i += 1
    else:
        flows.append(a)
        i += 1
serial = opts.get("--device", "")
append(F / "maestro-calls.jsonl",
       json.dumps({"serial": serial, "port": opts.get("--driver-host-port"), "env": env,
                   "flows": [os.path.basename(f) for f in flows], "cwd": os.getcwd(),
                   "no_analytics": os.environ.get("MAESTRO_CLI_NO_ANALYTICS")}) + "\n")

crash = F / "maestro-crash" / serial
if crash.exists():
    print(crash.read_text(encoding="utf-8"))
    sys.exit(1)
hang = F / "maestro-hang"  # empty: every phone hangs; otherwise only the serials listed in it
if hang.exists() and (not hang.read_text().strip() or serial in hang.read_text().split()):
    print("Waiting for the app to start...", flush=True)
    while True:
        time.sleep(0.1)

fail = set()
if (F / "maestro-fail" / serial).exists():
    fail = {x.strip() for x in (F / "maestro-fail" / serial).read_text().splitlines() if x.strip()}
cases, failures, total = [], 0, 0.0
debug = Path(opts.get("--debug-output", "debug"))
for path in flows:
    text = Path(path).read_text(encoding="utf-8")
    m = re.search(r"^name:\s*(.+)$", text.split("\n---", 1)[0], re.M)
    name = m.group(1).strip() if m else Path(path).stem
    print(f"> Flow {name}", flush=True)
    secs = 0.2
    time.sleep(0.05)
    total += secs
    if name in fail or Path(path).stem in fail:
        failures += 1
        msg = "Element not found: Text matching regex: Sign in"
        cases.append(f'<testcase id={quoteattr(name)} name={quoteattr(name)} classname={quoteattr(name)} '
                     f'time="{secs}" status="ERROR"><failure>{msg}</failure></testcase>')
        debug.mkdir(parents=True, exist_ok=True)
        shutil.copy(F / "screens" / "default.png", debug / f"screenshot-❌-{int(time.time() * 1000)}-({name}).png")
        print(f"  ❌ {msg}", flush=True)
    else:
        cases.append(f'<testcase id={quoteattr(name)} name={quoteattr(name)} classname={quoteattr(name)} '
                     f'time="{secs}" status="SUCCESS"/>')
        print("  ✅ passed", flush=True)
out = Path(opts["--output"])
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<testsuites>\n'
               f'  <testsuite name="Test Suite" device={quoteattr(serial)} tests="{len(cases)}" '
               f'failures="{failures}" time="{total}">\n    ' + "\n    ".join(cases) +
               "\n  </testsuite>\n</testsuites>\n", encoding="utf-8")
sys.exit(1 if failures else 0)
