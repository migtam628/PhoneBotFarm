"""Keep your own apps up to date on every phone.

Each app gets its builds from a GitHub release, a direct download link, or APKs you
upload. The dashboard checks the source every few minutes, downloads a new build when
there is one, and installs it on each ready phone that isn't busy with a job. Phones
that are busy or unplugged get it on a later pass.
"""
from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..config import STATE_DIR, load_secrets, save_secrets, settings
from . import adb, apk, health, jobs, phones

log = logging.getLogger("pf.apps")

APPS_DIR = STATE_DIR / "apps"
STATE = APPS_DIR / "apps.json"
MAX_APK = 500 * 1024 * 1024
KEEP_BUILDS = 3       # build files kept per app, the current one included
RETRY_AFTER = 600     # seconds before an automatic pass retries a failed phone
MAX_TRIES = 3         # automatic tries per build per phone; Install now always tries
START_DELAY = 10      # seconds after startup before the first automatic pass
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_]{20,255}$")
RESERVED = {"settings"}

HINTS = {
    "INSTALL_FAILED_UPDATE_INCOMPATIBLE": "The phone has this app signed with a different key (a debug "
                                          "build, for example). Use Uninstall and install to replace it.",
    "INSTALL_FAILED_VERSION_DOWNGRADE": "The phone has a newer version of the app.",
    "INSTALL_FAILED_INSUFFICIENT_STORAGE": "The phone is out of storage.",
    "INSTALL_FAILED_USER_RESTRICTED": "The phone blocked installs over USB. Turn on Install via USB in "
                                      "Developer options.",
    "INSTALL_FAILED_NO_MATCHING_ABIS": "This APK has no code for this phone's processor.",
    "INSTALL_FAILED_OLDER_SDK": "The app needs a newer Android version than this phone has.",
    "INSTALL_PARSE_FAILED_NO_CERTIFICATES": "The APK isn't signed.",
}


class AppError(ValueError):
    pass


class NotFound(KeyError):
    pass


_activity: dict[str, str] = {}             # app id -> what it's doing right now
_tasks: dict[str, asyncio.Task] = {}       # app id -> its running check or install pass


# ---- stored state -------------------------------------------------------------------

def _load() -> dict:
    try:
        d = json.loads(STATE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        d = {}
    d.setdefault("apps", [])
    d.setdefault("poll_minutes", 5)
    return d


def _save(d: dict) -> None:
    APPS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2))
    os.replace(tmp, STATE)


def _find(d: dict, app_id: str) -> dict:
    for a in d["apps"]:
        if a["id"] == app_id:
            return a
    raise NotFound(app_id)


def _edit(app_id: str, fn) -> dict:
    """Change one app's record. Runs without awaiting, so it can't interleave with another edit."""
    d = _load()
    a = _find(d, app_id)
    fn(a)
    _save(d)
    return a


def _set_phone(app_id: str, serial: str, **fields) -> None:
    def change(a):
        rec = a["phones"].setdefault(serial, {})
        rec.update(fields, at=time.time())
    try:
        _edit(app_id, change)
    except NotFound:
        pass  # the app was deleted mid-pass


def _token() -> str:
    return load_secrets().get("github_token", "")


def _api() -> str:
    return os.environ.get("PF_GITHUB_API", "https://api.github.com").rstrip("/")


# ---- settings and app records -----------------------------------------------------------

CONFIG = ("name", "source", "repo", "asset", "prereleases", "url", "auto")


def _repo(text: str) -> str:
    text = (text or "").strip()
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([^/\s]+/[^/\s]+?)(?:\.git)?(?:/.*)?$", text)
    if m:
        text = m.group(1)
    if not REPO_RE.match(text):
        raise AppError("Enter the GitHub repo as owner/name, for example migtam628/mt-tech-app.")
    return text


def _clean(body: dict) -> dict:
    name = (body.get("name") or "").strip()
    if not 1 <= len(name) <= 60:
        raise AppError("Give the app a name of up to 60 characters.")
    out = {"name": name, "source": body.get("source"), "repo": "", "asset": "", "prereleases": False,
           "url": "", "auto": bool(body.get("auto", True))}
    if out["source"] == "github":
        asset = (body.get("asset") or "*.apk").strip()
        if not 1 <= len(asset) <= 100:
            raise AppError("The file pattern can be up to 100 characters, for example *-release.apk.")
        out.update(repo=_repo(body.get("repo", "")), asset=asset, prereleases=bool(body.get("prereleases")))
    elif out["source"] == "url":
        url = (body.get("url") or "").strip()
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.netloc or len(url) > 1000:
            raise AppError("Enter a download link that starts with https://.")
        out["url"] = url
    elif out["source"] != "upload":
        raise AppError("Pick where the app's builds come from.")
    return out


def _slug(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32] or "app"
    if base in RESERVED:
        base += "-app"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


def create(body: dict) -> dict:
    cfg = _clean(body)
    d = _load()
    if len(d["apps"]) >= 20:
        raise AppError("That's 20 apps already. Delete one first.")
    app = {"id": _slug(cfg["name"], {a["id"] for a in d["apps"]}), **cfg,
           "current": None, "check": {}, "phones": {}, "created": time.time()}
    d["apps"].append(app)
    _save(d)
    return app


def update(app_id: str, body: dict) -> dict:
    cfg = _clean(body)

    def change(a):
        if any(a.get(k) != cfg[k] for k in ("source", "repo", "asset", "prereleases", "url")):
            a["check"] = {}  # a different source: forget what the old one answered
        a.update(cfg)
    return _edit(app_id, change)


def delete(app_id: str) -> None:
    d = _load()
    _find(d, app_id)
    d["apps"] = [a for a in d["apps"] if a["id"] != app_id]
    _save(d)
    shutil.rmtree(APPS_DIR / app_id, ignore_errors=True)


def set_options(poll_minutes: int | None = None, token: str | None = None) -> dict:
    if poll_minutes is not None:
        if not 1 <= poll_minutes <= 1440:
            raise AppError("Check every 1 to 1440 minutes.")
        d = _load()
        d["poll_minutes"] = poll_minutes
        _save(d)
    if token is not None:
        token = token.strip()
        sec = load_secrets()
        if token:
            if not TOKEN_RE.match(token):
                raise AppError("That doesn't look like a GitHub token. They start with github_pat_ or ghp_.")
            sec["github_token"] = token
        else:
            sec.pop("github_token", None)
        save_secrets(sec)
    return {"poll_minutes": _load()["poll_minutes"], "has_token": bool(_token())}


async def listing() -> dict:
    d = _load()
    st = await phones.status()
    busy = jobs.busy_serials()
    known = [(p["serial"], p.get("label", ""), p["state"]) for p in st["phones"]]
    out = []
    for a in d["apps"]:
        rows = []
        seen = set()
        for serial, label, state in known:
            seen.add(serial)
            rows.append({"serial": serial, "label": label, "phone_state": state, "busy": serial in busy,
                         **_phone_view(a["phones"].get(serial))})
        for serial, rec in a["phones"].items():
            if serial not in seen:
                rows.append({"serial": serial, "label": "", "phone_state": "missing", "busy": False,
                             **_phone_view(rec)})
        chk = a.get("check") or {}
        out.append({**{k: a.get(k) for k in CONFIG}, "id": a["id"], "current": a.get("current"),
                    "check": {k: chk.get(k) for k in ("at", "ok", "message")},
                    "activity": _activity.get(a["id"], ""), "phones": rows})
    return {"apps": out, "poll_minutes": d["poll_minutes"], "has_token": bool(_token())}


def _phone_view(rec: dict | None) -> dict:
    rec = rec or {}
    return {"state": rec.get("state", ""), "version": rec.get("version", ""),
            "message": rec.get("message", ""), "at": rec.get("at")}


# ---- getting builds ----------------------------------------------------------------------

class _Redirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but never send the GitHub token to another host (GitHub sends
    asset downloads to a storage host that rejects requests carrying it)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            new.remove_header("Authorization")
        return new


_opener = urllib.request.build_opener(_Redirect)


def _open(url: str, headers: dict[str, str], token: str = "", timeout: float = 30):
    """Open url. Returns the response, or None for 304 Not Modified."""
    req = urllib.request.Request(url, headers={"User-Agent": "PhoneBotFarm-dashboard", **headers})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        return _opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None
        raise


def _github_error(e: urllib.error.HTTPError, repo: str, token: str) -> AppError:
    if e.code == 401:
        return AppError("GitHub refused the token. Paste a new one under GitHub access.")
    if e.code in (403, 429) and e.headers.get("X-RateLimit-Remaining") == "0":
        reset = e.headers.get("X-RateLimit-Reset")
        when = time.strftime("%H:%M", time.localtime(int(reset))) if reset and reset.isdigit() else "within the hour"
        more = "" if token else " A GitHub token raises the limit."
        return AppError(f"GitHub's hourly limit for checks was reached. It resets at {when}.{more}")
    if e.code == 404:
        return AppError(f"GitHub found no published release in {repo}. "
                        "If the repo is private, add a GitHub token that can read it.")
    return AppError(f"GitHub answered {e.code} {e.reason}.")


def _download(resp, app_id: str, label: str) -> tuple[Path, str, int]:
    """Stream a response into a temp file in the app's folder. Returns (path, sha256, size)."""
    folder = APPS_DIR / app_id
    folder.mkdir(parents=True, exist_ok=True)
    length = int(resp.headers.get("Content-Length") or 0)
    if length > MAX_APK:
        raise AppError(f"{label} is larger than 500 MB.")
    fd, tmp = tempfile.mkstemp(suffix=".part", dir=folder)
    digest, size = hashlib.sha256(), 0
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := resp.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_APK:
                    raise AppError(f"{label} is larger than 500 MB.")
                digest.update(chunk)
                out.write(chunk)
                mb = f" ({size // (1024 * 1024)} of {length // (1024 * 1024)} MB)" if length > 2 * 1024 * 1024 else ""
                _activity[app_id] = f"Downloading {label}{mb}…"
    except BaseException:
        os.unlink(tmp)
        raise
    return Path(tmp), digest.hexdigest(), size


def _store(app_id: str, tmp: Path, sha: str, size: int, **extra) -> dict:
    """Read the downloaded APK and keep it as the app's build file."""
    try:
        info = apk.read_manifest(tmp)
    except apk.ApkError:
        tmp.unlink(missing_ok=True)
        raise
    name = f"{info['version_code'] or 0}-{sha[:12]}.apk"
    os.replace(tmp, APPS_DIR / app_id / name)
    return {"file": name, **info, "label": apk.describe(info), "sha256": sha, "size": size,
            "fetched": time.time(), **extra}


def _fetch_github(a: dict, token: str) -> dict:
    """Look at the newest release. Returns {"build": ... or None, "message", "etag", "asset_key"}."""
    chk = a.get("check") or {}
    base = f"{_api()}/repos/{a['repo']}/releases"
    url = f"{base}?per_page=10" if a["prereleases"] else f"{base}/latest"
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if chk.get("etag") and a.get("current"):
        headers["If-None-Match"] = chk["etag"]
    try:
        resp = _open(url, headers, token)
        if resp is None:
            cur = a["current"]
            return {"build": None, "message": f"No new build. Newest is {cur.get('release') or cur['label']}.",
                    "etag": chk["etag"], "asset_key": chk.get("asset_key")}
        with resp:
            etag = resp.headers.get("ETag", "")
            body = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise _github_error(e, a["repo"], token) from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise AppError(f"Couldn't reach GitHub: {getattr(e, 'reason', e)}") from e

    if a["prereleases"]:
        releases = [r for r in body if not r.get("draft")]
        if not releases:
            raise AppError(f"GitHub found no published release in {a['repo']}.")
        rel = releases[0]
    else:
        rel = body
    tag = rel.get("tag_name") or rel.get("name") or "the newest release"
    assets = rel.get("assets") or []
    hits = [x for x in assets if fnmatch.fnmatch(x["name"].lower(), a["asset"].lower())]
    if not hits:
        names = ", ".join(x["name"] for x in assets[:8]) or "none"
        raise AppError(f"Release {tag} has no file matching {a['asset']}. Its files: {names}.")
    if len(hits) > 1:
        names = ", ".join(x["name"] for x in hits[:5])
        raise AppError(f"{len(hits)} files in release {tag} match {a['asset']} ({names}). "
                       f"Make the file pattern match one, for example {hits[0]['name']}.")
    asset = hits[0]
    key = f"{asset.get('id')}:{asset.get('updated_at')}:{asset.get('size')}"
    cur = a.get("current")
    if cur and key == chk.get("asset_key"):
        return {"build": None, "message": f"No new build. Newest is {tag}, {cur['label']}.",
                "etag": etag, "asset_key": key}
    if (asset.get("size") or 0) > MAX_APK:
        raise AppError(f"{asset['name']} in {tag} is larger than 500 MB.")

    _activity[a["id"]] = f"Downloading {asset['name']}…"
    try:
        dl = _open(asset["url"], {"Accept": "application/octet-stream"}, token, timeout=60)
        with dl:
            tmp, sha, size = _download(dl, a["id"], asset["name"])
    except urllib.error.HTTPError as e:
        raise _github_error(e, a["repo"], token) from e
    except (urllib.error.URLError, OSError) as e:
        raise AppError(f"The download of {asset['name']} failed: {getattr(e, 'reason', e)}") from e
    if cur and sha == cur.get("sha256"):
        tmp.unlink()
        return {"build": None, "message": f"No new build. Newest is {tag}, {cur['label']}.",
                "etag": etag, "asset_key": key}
    build = _store(a["id"], tmp, sha, size, origin=f"GitHub release {tag}", release=tag,
                   asset=asset["name"], published=rel.get("published_at"))
    return {"build": build, "message": f"Downloaded {tag}: {build['label']}.", "etag": etag, "asset_key": key}


def _fetch_url(a: dict) -> dict:
    chk = a.get("check") or {}
    cur = a.get("current")
    headers = {}
    if cur and chk.get("etag"):
        headers["If-None-Match"] = chk["etag"]
    if cur and chk.get("last_modified"):
        headers["If-Modified-Since"] = chk["last_modified"]
    label = urllib.parse.urlsplit(a["url"]).path.rsplit("/", 1)[-1] or "the APK"
    _activity[a["id"]] = f"Checking {label}…"
    try:
        resp = _open(a["url"], headers, timeout=60)
        if resp is None:
            return {"build": None, "message": f"No new build. Still {cur['label']}.",
                    "etag": chk.get("etag", ""), "last_modified": chk.get("last_modified", "")}
        with resp:
            etag, modified = resp.headers.get("ETag", ""), resp.headers.get("Last-Modified", "")
            tmp, sha, size = _download(resp, a["id"], label)
    except urllib.error.HTTPError as e:
        raise AppError(f"The download link answered {e.code} {e.reason}.") from e
    except (urllib.error.URLError, OSError) as e:
        raise AppError(f"Couldn't download {label}: {getattr(e, 'reason', e)}") from e
    if cur and sha == cur.get("sha256"):
        tmp.unlink()
        return {"build": None, "message": f"No new build. Still {cur['label']}.", "etag": etag,
                "last_modified": modified}
    build = _store(a["id"], tmp, sha, size, origin=f"Download link ({label})")
    return {"build": build, "message": f"Downloaded {build['label']}.", "etag": etag, "last_modified": modified}


def _prune(app_id: str, keep: str) -> None:
    files = sorted((APPS_DIR / app_id).glob("*.apk"), key=lambda p: p.stat().st_mtime, reverse=True)
    for i, f in enumerate(p for p in files if p.name != keep):
        if i >= KEEP_BUILDS - 1:
            f.unlink(missing_ok=True)


def _use_build(app_id: str, build: dict) -> None:
    def change(a):
        old = a.get("current")
        if old and old.get("package") != build["package"]:
            a["phones"] = {}  # a different app id: what we knew about phones no longer applies
        a["current"] = build
    _edit(app_id, change)
    _prune(app_id, build["file"])


async def check(app_id: str) -> str:
    """Look for a new build and download it. Returns a message for the user."""
    a = _find(_load(), app_id)
    if a["source"] == "upload":
        return "This app gets new builds by upload."
    _activity[app_id] = "Checking for a new build…"
    try:
        if a["source"] == "github":
            res = await asyncio.to_thread(_fetch_github, a, _token())
        else:
            res = await asyncio.to_thread(_fetch_url, a)
    except (AppError, apk.ApkError) as e:
        failed = {"at": time.time(), "ok": False, "message": str(e)}
        _edit(app_id, lambda x: x.__setitem__("check", {**(x.get("check") or {}), **failed}))
        raise AppError(str(e)) from e
    finally:
        _activity.pop(app_id, None)
    if res["build"]:
        _use_build(app_id, res.pop("build"))
    res.pop("build", None)
    _edit(app_id, lambda x: x.__setitem__("check", {**res, "at": time.time(), "ok": True}))
    return res["message"]


async def add_upload(app_id: str, src: Path, filename: str) -> str:
    a = _find(_load(), app_id)
    folder = APPS_DIR / app_id
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with open(src, "rb") as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    fd, name = tempfile.mkstemp(suffix=".part", dir=folder)
    os.close(fd)  # Windows can't rename a file that is still open
    tmp = Path(name)
    shutil.copyfile(src, tmp)
    try:
        build = _store(app_id, tmp, digest.hexdigest(), src.stat().st_size, origin=f"Uploaded {filename}")
    except apk.ApkError as e:
        raise AppError(str(e)) from e
    old = a.get("current") or {}
    _use_build(app_id, build)
    note = f" Note: it's {build['package']}, and the last build was {old['package']}." \
        if old and old.get("package") != build["package"] else ""
    if a["auto"]:
        kick(app_id)
        return f"Saved {build['label']}. Installing it on the ready phones.{note}"
    return f"Saved {build['label']}. Press Install now to put it on the phones.{note}"


# ---- putting builds on phones ----------------------------------------------------------------

async def installed_version(serial: str, package: str) -> dict | None:
    """The version of package on the phone, or None if it isn't installed."""
    out = await adb.check("shell", "dumpsys", "package", package, serial=serial, timeout=30)
    m = re.search(r"Package \[" + re.escape(package) + r"\][^\n]*\n(.*?)(?=\n\s*Package \[|\Z)", out, re.S)
    if not m:
        return None
    code = re.search(r"versionCode=(\d+)", m.group(1))
    name = re.search(r"versionName=(\S+)", m.group(1))
    return {"version_code": int(code.group(1)) if code else None, "version_name": name.group(1) if name else None}


def explain(err: str) -> str:
    m = re.search(r"\b(INSTALL_[A-Z_]+)", err)
    if m and m.group(1) in HINTS:
        return f"{m.group(1)}: {HINTS[m.group(1)]}"
    lines = [x for x in err.strip().splitlines() if x.strip()]
    return (lines[-1] if lines else "The install failed.")[:300]


async def _bring_up(a: dict, cur: dict, serial: str, force: bool, owned: bool = False) -> str:
    """Make one phone match the current build. Returns installed/current/failed/newer/waiting/skipped.
    owned: the caller already holds the phone (a test run updating its apps first)."""
    rec = a["phones"].get(serial, {})  # "sha" is the build we last installed there
    tries = rec.get("tries", 0) + 1 if rec.get("fail_sha") == cur["sha256"] else 1
    if (not force and rec.get("state") == "failed" and rec.get("fail_sha") == cur["sha256"]
            and (rec.get("tries", 0) >= MAX_TRIES or time.time() - rec.get("at", 0) < RETRY_AFTER)):
        return "skipped"
    if not owned and not jobs.hold(serial, f"installing {a['name']}"):
        _set_phone(a["id"], serial, state="waiting", message="Busy with a job. Installs when it's free.")
        return "waiting"
    try:
        try:
            have = await installed_version(serial, cur["package"])
        except adb.AdbError as e:
            _set_phone(a["id"], serial, state="failed", fail_sha=cur["sha256"], tries=tries,
                       message=f"Couldn't check the phone: {e}")
            return "failed"
        code = cur.get("version_code") or 0
        if have and (have["version_code"] or 0) > code:
            _set_phone(a["id"], serial, state="newer", version=apk.describe(have), sha="",
                       message="The phone has a newer version. Uninstall it there to go back to this build.")
            return "newer"
        if have and (have["version_code"] or 0) == code and rec.get("sha") == cur["sha256"]:
            _set_phone(a["id"], serial, state="current", version=apk.describe(have), message="")
            return "current"
        _set_phone(a["id"], serial, state="installing", message="")
        _activity.setdefault(a["id"], f"Installing {cur['label']}…")
        try:
            await adb.install(serial, str(APPS_DIR / a["id"] / cur["file"]))
        except adb.AdbError as e:
            _set_phone(a["id"], serial, state="failed", fail_sha=cur["sha256"], tries=tries, message=explain(str(e)),
                       version=apk.describe(have) if have else "")
            return "failed"
        _set_phone(a["id"], serial, state="current", sha=cur["sha256"], tries=0, version=cur["label"], message="")
        return "installed"
    finally:
        if not owned:
            jobs.release(serial)


async def install_pass(app_id: str, serials: list[str] | None = None, force: bool = False,
                       owned: bool = False) -> dict:
    """Bring the chosen phones (default: every ready one) up to the current build."""
    a = _find(_load(), app_id)
    cur = a.get("current")
    if not cur:
        return {"message": "There's no build yet.", "counts": {}}
    if not (APPS_DIR / app_id / cur["file"]).exists():
        raise AppError("The build file is missing. Check for a new build or upload one.")
    st = await phones.status(max_age=5)
    ready = {p["serial"] for p in st["phones"] if p["state"] == "device"}
    targets = [s for s in (serials or sorted(ready)) if s in ready]
    sem = asyncio.Semaphore(3)  # the phones share one USB link

    async def one(s):
        async with sem:
            return s, await _bring_up(a, cur, s, force, owned)

    results = dict(await asyncio.gather(*(one(s) for s in targets)))
    counts: dict[str, int] = {}
    for r in results.values():
        counts[r] = counts.get(r, 0) + 1
    return {"message": _summary(a["name"], cur, counts), "counts": counts, "results": results}


def _summary(name: str, cur: dict, counts: dict[str, int]) -> str:
    parts = []
    if counts.get("installed"):
        parts.append(f"installed on {counts['installed']}")
    if counts.get("current"):
        parts.append(f"already on {counts['current']}")
    if counts.get("failed"):
        parts.append(f"failed on {counts['failed']}")
    if counts.get("waiting"):
        parts.append(f"waiting for {counts['waiting']} busy")
    if counts.get("newer"):
        parts.append(f"{counts['newer']} have a newer version")
    if not parts:
        return f"{name} {cur['label']}: no ready phones."
    return f"{name} {cur['label']}: " + ", ".join(parts) + "."


async def reinstall(app_id: str, serial: str) -> str:
    """Uninstall the app from one phone (its data too) and install the current build."""
    a = _find(_load(), app_id)
    cur = a.get("current")
    if not cur:
        raise AppError("There's no build yet.")
    if not jobs.hold(serial, f"installing {a['name']}"):
        raise AppError("That phone is busy with a job.")
    try:
        _set_phone(app_id, serial, state="installing", message="")
        r = await adb.run("uninstall", cur["package"], serial=serial, timeout=60)
        if r.code != 0 and "not installed" not in r.text.lower() and "DELETE_FAILED_INTERNAL_ERROR" not in r.text:
            msg = (r.err or r.out).decode(errors="replace").strip() or "The uninstall failed."
            _set_phone(app_id, serial, state="failed", fail_sha=cur["sha256"], tries=0, message=explain(msg))
            raise AppError(explain(msg))
        try:
            await adb.install(serial, str(APPS_DIR / app_id / cur["file"]))
        except adb.AdbError as e:
            _set_phone(app_id, serial, state="failed", fail_sha=cur["sha256"], tries=0, message=explain(str(e)))
            raise AppError(explain(str(e))) from e
        _set_phone(app_id, serial, state="current", sha=cur["sha256"], tries=0, version=cur["label"], message="")
        return f"Reinstalled {a['name']} {cur['label']}."
    finally:
        jobs.release(serial)


# ---- running in the background -----------------------------------------------------------

async def _work(app_id: str, check_first: bool, serials: list[str] | None, force: bool, alert: bool) -> None:
    try:
        if check_first:
            try:
                await check(app_id)
            except AppError:
                pass  # shown on the app; still install the build we have
        res = await install_pass(app_id, serials, force)
        c = res["counts"]
        if alert and (c.get("installed") or c.get("failed")) and settings().alert_url:
            try:
                await asyncio.to_thread(health.send_alert, f"Phone farm: {res['message']}")
            except Exception as e:  # the alert is a courtesy; never break the pass over it
                log.warning("app update alert failed: %s", e)
    except (AppError, NotFound) as e:
        log.info("app %s: %s", app_id, e)
    except Exception:
        log.exception("app %s: update pass failed", app_id)
    finally:
        _activity.pop(app_id, None)


def kick(app_id: str, *, check_first: bool = False, serials: list[str] | None = None,
         force: bool = False, alert: bool = False) -> bool:
    """Start a check and install pass in the background. False if one is already running."""
    t = _tasks.get(app_id)
    if t and not t.done():
        return False
    if check_first:
        _activity[app_id] = "Checking for a new build…"
    _tasks[app_id] = asyncio.create_task(_work(app_id, check_first, serials, force, alert))
    return True


async def tick() -> None:
    """One automatic pass over every app with automatic installs on."""
    d = _load()
    for a in d["apps"]:
        if not a.get("auto"):
            continue
        last = (a.get("check") or {}).get("at") or 0
        due = a["source"] != "upload" and time.time() - last >= d["poll_minutes"] * 60
        if kick(a["id"], check_first=due, alert=True):
            await _tasks[a["id"]]


async def run_forever() -> None:
    every = float(os.environ.get("PF_APPS_TICK", "60"))
    if every <= 0:
        return
    await asyncio.sleep(START_DELAY)
    while True:
        try:
            await tick()
        except Exception:
            log.exception("automatic app installs failed")
        await asyncio.sleep(every)


async def wait_idle() -> None:
    """Wait for background work to finish (for tests and shutdown)."""
    for t in list(_tasks.values()):
        if not t.done():
            await asyncio.wait({t})
