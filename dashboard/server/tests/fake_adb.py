"""Fake adb used by the tests and the demo. No phones needed. Runs on Linux, macOS and Windows.

$FAKE/devices has one line per phone: "serial state model temp_tenths battery_level"
Touch $FAKE/unplugged/SERIAL to make a phone vanish. Screens come from
$FAKE/screens/SERIAL.png (or default.png). Every command a phone receives is
appended to $FAKE/log.
"""
import os
import shutil
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

F = Path(os.environ["FAKE"])
# The pinned scrcpy v5.0.1 jar. Tests that use a stand-in jar set FAKE_JAR_SHA256 to the stand-in's hash, the same value
# they give the dashboard as its pinned hash, so "the phone already has the right jar" still means something.
SCRCPY_JAR_SHA256 = os.environ.get("FAKE_JAR_SHA256") or "764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536"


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


def out(text: str) -> None:
    sys.stdout.buffer.write(text.encode())  # bytes, so "\r\n" stays as the phone sends it
    sys.stdout.buffer.flush()


def err(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


def log(serial: str, args: list[str]) -> None:
    append(F / "log", f"{serial} {' '.join(args)}\n")


def devices() -> list[list[str]]:
    rows = []
    for line in (F / "devices").read_text().splitlines():
        parts = line.split()
        if parts:
            rows.append((parts + ["", "", "", ""])[:5])
    return rows


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "start-server":
        # Like the real adb: the server forks into the background and keeps the parent's
        # stdout/stderr unless the caller detached them.
        if os.environ.get("FAKE_FORK"):
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                             stdin=subprocess.DEVNULL, stdout=1, stderr=2)
        return 0
    if cmd == "kill-server":
        return 0
    if cmd == "version":
        out("Android Debug Bridge version 1.0.41\nVersion 37.0.3-fake\n")
        return 0
    if cmd == "devices":
        text = "List of devices attached\n"
        for s, st, m, _, _ in devices():
            if (F / "unplugged" / s).exists():
                continue
            if argv[1:2] == ["-l"]:
                text += f"{s}\t{st} usb:1-1.{s[-1]} product:a15 model:{m} device:a15 transport_id:1\n"
            else:
                text += f"{s}\t{st}\n"
        out(text + "\n")
        return 0
    if cmd != "-s" or len(argv) < 3:
        err(f"fake adb: unhandled: {' '.join(argv)}")
        return 1
    return phone(argv[1], argv[2:])


def phone(s: str, args: list[str]) -> int:
    row = next((r for r in devices() if r[0] == s), None)
    if not row or (F / "unplugged" / s).exists():
        err(f"error: device '{s}' not found")
        return 1
    _, st, m, t, lvl = row
    if st != "device":
        err(f"error: device {st}")
        return 1
    if os.environ.get("FAKE_DELAY"):
        time.sleep(float(os.environ["FAKE_DELAY"]))
    joined = " ".join(args)
    rec = F / "rec" / s

    if joined == "shell getprop ro.product.model":
        out(m.replace("_", " ") + "\r\n")
    elif joined == "shell getprop ro.build.version.release":
        out("15\r\n")
    elif joined == "shell dumpsys battery":
        out("Current Battery Service state:\r\n  AC powered: false\r\n  USB powered: true\r\n  status: 2\r\n"
            f"  level: {lvl}\r\n  scale: 100\r\n  voltage: 4100\r\n  temperature: {t}\r\n")
    elif joined == "exec-out screencap -p":
        f = F / "screens" / f"{s}.png"
        if not f.is_file():
            f = F / "screens" / "default.png"
        sys.stdout.buffer.write(f.read_bytes())
        sys.stdout.buffer.flush()
    elif joined == "shell wm size":
        out("Physical size: 1080x2340\r\n")
    elif joined.startswith(("shell input ", "shell settings put")) or joined in ("shell cmd uimode night yes", "reboot"):
        log(s, args)
    elif joined.startswith("shell dumpsys package "):
        # Installed apps live in $F/pkgs/SERIAL/PACKAGE as "versionCode versionName".
        pkg = args[3]
        f = F / "pkgs" / s / pkg
        if f.is_file():
            code, name = f.read_text().split()[:2]
            out(f"Packages:\r\n  Package [{pkg}] (1a2b3c4):\r\n    userId=10234\r\n"
                f"    versionCode={code} minSdk=24 targetSdk=35\r\n    versionName={name}\r\n")
        else:
            out(f"Dexopt state:\r\n  Unable to find package: {pkg}\r\n")
    elif args[0] == "push":
        # $F/pushed/SERIAL marks that a jar was pushed; sha256sum then finds it.
        log(s, args)
        (F / "pushed").mkdir(exist_ok=True)
        (F / "pushed" / s).write_text(args[2])
        out(f"{args[1]}: 1 file pushed, 0 skipped.\n")
    elif joined.startswith("shell sha256sum "):
        if (F / "pushed" / s).is_file():
            out(f"{SCRCPY_JAR_SHA256}  {args[2]}\n")
        else:
            out(f"sha256sum: {args[2]}: No such file or directory\n")
            return 1
    elif args[0] == "forward":
        # `forward tcp:0 localabstract:NAME` picks a free port and prints it; the server started
        # later by app_process listens on it. `forward --remove tcp:PORT` just gets logged.
        log(s, args)
        if args[1] == "--remove":
            return 0
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        (F / "scrcpy").mkdir(exist_ok=True)
        (F / "scrcpy" / f"{s}.port").write_text(str(port))
        out(f"{port}\n")
    elif args[0] == "shell" and "app_process" in args:
        log(s, args)
        i = args.index("com.genymobile.scrcpy.Server")
        options = dict(a.split("=", 1) for a in args[i + 2:] if "=" in a)
        import fake_scrcpy  # copied next to this file by the test setup
        return fake_scrcpy.serve(s, args[i + 1], options)
    elif args[0] == "install":
        log(s, args)
        apk = args[-1]
        out("Performing Streamed Install\n")
        # $F/install-fail/SERIAL makes installs on that phone fail with its text.
        fail = F / "install-fail" / s
        if fail.is_file():
            err(f"adb: failed to install {apk}: {fail.read_text().strip()}")
            return 1
        # Test APKs carry fake-info.txt: "package versionCode versionName".
        try:
            pkg, code, name = zipfile.ZipFile(apk).read("fake-info.txt").decode().split()[:3]
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            pkg = ""
        if pkg:
            (F / "pkgs" / s).mkdir(parents=True, exist_ok=True)
            (F / "pkgs" / s / pkg).write_text(f"{code} {name}\n")
        out("Success\n")
    elif joined == "logcat -c":
        return 0
    elif args[0] == "logcat" and "-d" in args:
        # $F/logcat/SERIAL is the phone's log; without it logcat fails, like a phone that won't give it up.
        log(s, args)
        f = F / "logcat" / s
        if not f.is_file():
            err("logcat: unable to open log device")
            return 1
        out(f.read_text().replace("\n", "\r\n"))
    elif joined == "logcat -v threadtime":
        out("12-04 10:00:00.000  1234  1234 I ActivityManager: Start proc com.mttech.tech\n")
        time.sleep(3600)
    elif args[:2] == ["shell", "screenrecord"]:
        # Writes a fake video that "records" until pkill -INT screenrecord or the time limit.
        log(s, args)
        rec.mkdir(parents=True, exist_ok=True)
        remote = args[-1]
        (rec / os.path.basename(remote)).write_text(f"fake mp4 {remote}")
        for _ in range(int(args[3]) * 10):
            if (rec / "stop").exists():
                break
            time.sleep(0.1)
        try:
            (rec / "stop").unlink()
        except FileNotFoundError:
            pass
        return 0
    elif joined == "shell pkill -f 'com[.]github[.]uiautomator'":
        log(s, args)
        return 1  # like the real pkill when nothing matched
    elif joined == "shell am force-stop com.github.uiautomator":
        log(s, args)
    elif joined == "shell pkill -INT screenrecord":
        rec.mkdir(parents=True, exist_ok=True)
        (rec / "stop").touch()
    elif args[:3] == ["shell", "rm", "-f"]:
        for x in args[3:]:
            try:
                (rec / os.path.basename(x)).unlink()
            except FileNotFoundError:
                pass
    elif args[0] == "pull":
        src = rec / os.path.basename(args[1])
        if src.is_file():
            shutil.copyfile(src, args[2])
            out(f"{args[1]}: 1 file pulled\n")
        else:
            err(f"adb: error: failed to stat remote object '{args[1]}': No such file or directory")
            return 1
    elif args[0] == "uninstall":
        log(s, args)
        f = F / "pkgs" / s / args[1]
        if f.is_file():
            f.unlink()
            out("Success\n")
        else:
            out("Failure [DELETE_FAILED_INTERNAL_ERROR]\n")
            return 1
    else:
        err(f"fake adb: unhandled: {joined}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
