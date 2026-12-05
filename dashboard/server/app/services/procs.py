"""Process groups that work the same on Linux, macOS and Windows.

A job or a Maestro run starts in a group of its own, so Stop can end the program and
everything it started, including children that outlive it.

- Linux and macOS: a new session. The group id is the leader's pid, and members are the
  live processes with that group id.
- Windows: a Job Object. Every process the leader starts joins it automatically, even
  after the leader has exited, and the whole job can be ended at once.

Groups are keyed by the leader's pid, which callers already have as proc.pid.
"""
from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import time

import psutil

WINDOWS = os.name == "nt"
_jobs: dict[int, "_WinJob"] = {}  # Windows only: leader pid -> its Job Object


async def spawn(*cmd: str, **kw) -> asyncio.subprocess.Process:
    """create_subprocess_exec, with the program in a group of its own."""
    if not WINDOWS:
        return await asyncio.create_subprocess_exec(*cmd, start_new_session=True, **kw)
    proc = await asyncio.create_subprocess_exec(
        *cmd, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP, **kw)
    try:
        _jobs[proc.pid] = _WinJob(proc.pid)
    except OSError:
        pass  # no job: ending the group falls back to the process tree
    return proc


def members(pid: int) -> int:
    """How many processes in the group are still running."""
    if WINDOWS:
        job = _jobs.get(pid)
        if job:
            return job.active()
        return len(_tree(pid))
    return len(_posix_members(pid))


def signal_group(pid: int, sig: int) -> None:
    """Ask the group to stop (SIGTERM or SIGINT), or force it (SIGKILL)."""
    if not WINDOWS:
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        return
    if sig == getattr(signal, "SIGKILL", 9):
        job = _jobs.get(pid)
        if job:
            job.terminate()
        else:
            for p in _tree(pid):
                try:
                    p.kill()
                except psutil.Error:
                    pass
        return
    # The nearest thing to SIGTERM: Ctrl+Break to the console group the leader started.
    # It only reaches programs that share the dashboard's console, so Stop always
    # follows it up with a forced end after the grace period.
    try:
        os.kill(pid, signal.CTRL_BREAK_EVENT)
    except OSError:
        pass


async def end_group(pid: int, grace: float) -> int:
    """Ask the group to stop, then force whatever is left after `grace` seconds.
    Returns how many processes had to be stopped."""
    count = members(pid)
    if not count:
        forget(pid)
        return 0
    signal_group(pid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while members(pid) and time.monotonic() < deadline:
        await asyncio.sleep(0.2)
    if members(pid):
        signal_group(pid, getattr(signal, "SIGKILL", 9))
        for _ in range(25):
            if not members(pid):
                break
            await asyncio.sleep(0.2)
    forget(pid)
    return count


def forget(pid: int) -> None:
    """Drop the group's bookkeeping once nothing in it is left running."""
    job = _jobs.get(pid)
    if job and not job.active():
        job.close()
        _jobs.pop(pid, None)


def alive(pid: int) -> bool:
    """True if the process exists and isn't a zombie waiting to be collected."""
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


# ---- Linux and macOS --------------------------------------------------------------------

def _posix_members(pgid: int) -> list[int]:
    out = []
    for p in psutil.process_iter(["status"]):
        try:
            if os.getpgid(p.pid) == pgid and p.info["status"] != psutil.STATUS_ZOMBIE:
                out.append(p.pid)
        except (OSError, psutil.Error):
            continue
    return out


# ---- Windows ----------------------------------------------------------------------------

def _tree(pid: int) -> list[psutil.Process]:
    try:
        root = psutil.Process(pid)
        return [p for p in [root, *root.children(recursive=True)] if p.is_running()]
    except psutil.Error:
        return []


class _WinJob:
    """A Windows Job Object holding one program and everything it starts."""

    def __init__(self, pid: int):
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID,
                                                  wintypes.DWORD, wintypes.LPVOID]
        k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        class Accounting(ctypes.Structure):  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
            _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                        ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                        ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                        ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]

        self._k32, self._ctypes, self._Accounting = k32, ctypes, Accounting
        self.handle = k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        PROCESS_SET_QUOTA, PROCESS_TERMINATE = 0x0100, 0x0001
        hproc = k32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
        try:
            if not hproc or not k32.AssignProcessToJobObject(self.handle, hproc):
                err = ctypes.get_last_error()
                k32.CloseHandle(self.handle)
                self.handle = None
                raise ctypes.WinError(err)
        finally:
            if hproc:
                k32.CloseHandle(hproc)

    def active(self) -> int:
        if not self.handle:
            return 0
        info = self._Accounting()
        ok = self._k32.QueryInformationJobObject(self.handle, 1, self._ctypes.byref(info),
                                                 self._ctypes.sizeof(info), None)
        return int(info.ActiveProcesses) if ok else 0

    def terminate(self) -> None:
        if self.handle:
            self._k32.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        if self.handle:
            self._k32.CloseHandle(self.handle)
            self.handle = None
