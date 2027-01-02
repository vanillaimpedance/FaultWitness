"""Keep a process group or Windows job alive only for one phase."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .storage import decode, encode, inside


def windows_job(process):
    import ctypes as c
    from ctypes import wintypes as w

    class Limits(c.Structure):
        _fields_ = [
            ("process_time", c.c_longlong),
            ("job_time", c.c_longlong),
            ("flags", w.DWORD),
            ("min_ws", c.c_size_t),
            ("max_ws", c.c_size_t),
            ("active", w.DWORD),
            ("affinity", c.c_size_t),
            ("priority", w.DWORD),
            ("scheduling", w.DWORD),
        ]

    class Extended(c.Structure):
        _fields_ = [("basic", Limits), ("io", c.c_ulonglong * 6), ("memory", c.c_size_t * 4)]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    limits = Extended()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (
        kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
        and kernel.AssignProcessToJobObject(job, int(process._handle))
    ):
        error = c.get_last_error()
        kernel.CloseHandle(job)
        raise c.WinError(error)
    return lambda: kernel.CloseHandle(job)


def environment(home):
    env = {
        name: str(home)
        for name in (
            "HOME",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "TMP",
            "TEMP",
            "TMPDIR",
            "XDG_DATA_HOME",
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
        )
    }
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    return env


def run_process(work, request, stop=None):
    home = work.parent / "home"
    home.mkdir()
    log = work.parent / "worker.log"
    timed_out = False
    start = time.monotonic()
    code = None
    error = None
    # The base interpreter avoids the Windows venv launcher creating a
    # grandchild before job assignment. No site packages are loaded.
    argv = [
        sys._base_executable,
        *request["flags"],
        str(Path(__file__).with_name("native.py" if "adapter" in request else "worker.py")),
    ]
    try:
        with (
            log.open("xb") as stream,
            subprocess.Popen(
                argv,
                cwd=work,
                env=environment(home),
                stdin=subprocess.PIPE,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
                # Only the coordinator handles console cancellation. Otherwise an
                # interrupted child can look like a completed abnormal exit.
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            ) as process,
        ):
            close_job = None
            try:
                if os.name == "nt":
                    close_job = windows_job(process)
                # The worker waits for this request before importing project code.
                payload = encode(request)
                deadline = time.monotonic() + request["timeout"]
                while True:
                    if stop is not None and stop.is_set():
                        raise InterruptedError("scan interrupted")
                    remaining = deadline - time.monotonic()
                    try:
                        process.communicate(
                            payload, timeout=min(remaining, 0.25) if stop else remaining
                        )
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic() >= deadline:
                            raise
                        payload = None
                code = process.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                if close_job:
                    close_job()
                elif os.name != "nt":
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if process.poll() is None:
                    process.kill()
                process.wait()
    except OSError as exc:
        error = str(exc)
    elapsed = time.monotonic() - start
    receipt = None
    if not timed_out and not error:
        try:
            receipt = decode(inside(work.parent, "receipt.json").read_bytes())
        except (ValueError, OSError) as exc:
            error = f"missing or invalid receipt: {exc}"
    diagnostic = ""
    if log.exists():
        with inside(work.parent, "worker.log").open("rb") as stream:
            diagnostic = stream.read(16384).decode("utf-8", "replace")
    return {
        "timeout": timed_out,
        "exit": code,
        "elapsed": elapsed,
        "error": error,
        "log": diagnostic,
        "receipt": receipt,
    }
