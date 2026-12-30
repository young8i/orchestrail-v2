"""A bounded child session. Only an authorized slot can reach Popen."""

import ctypes
import os
import signal
import sys
from pathlib import Path
import socket
import subprocess
import threading
import time
from contextlib import suppress
from dataclasses import dataclass, field

from fastapi import HTTPException

from ..diagnostics import PrivateDict, child_call
from ..workspace.platform import child, private_dir
from .output import LIMIT, Output
from .profile import FAILURE, profile, reject, tool_path


def darwin_memory(group):
    """Darwin does not implement RLIMIT_DATA. Sample only this child session's group."""
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    pids = (ctypes.c_int * 512)()
    size = ctypes.sizeof(pids)
    used = lib.proc_listpids(2, group, ctypes.byref(pids), size)  # PROC_PGRP_ONLY
    if used <= 0 or used >= size:
        raise OSError("process accounting unavailable")
    total = 0
    for pid in pids[: used // ctypes.sizeof(ctypes.c_int)]:
        # rusage_info_v0 starts with a 16-byte UUID, then ten uint64_t counters.
        counters = (ctypes.c_uint64 * 12)()
        if not lib.proc_pid_rusage(pid, 0, ctypes.byref(counters)):
            total += counters[8]  # ri_resident_size
        elif pid == group:
            raise OSError("process accounting unavailable")
    return total


class Job:
    """Windows kill-on-close and process/job memory limits."""

    def __init__(self, process):
        from ctypes import wintypes as w

        class Limits(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_longlong),
                ("job_time", ctypes.c_longlong),
                ("flags", w.DWORD),
                ("minimum", ctypes.c_size_t),
                ("maximum", ctypes.c_size_t),
                ("count", w.DWORD),
                ("mask", ctypes.c_size_t),
                ("priority", w.DWORD),
                ("scheduling", w.DWORD),
            ]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("limits", Limits),
                ("io", ctypes.c_ulonglong * 6),
                ("process", ctypes.c_size_t),
                ("job", ctypes.c_size_t),
                ("peak", ctypes.c_size_t),
                ("peak_job", ctypes.c_size_t),
            ]

        kernel = self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = w.HANDLE
        self.handle = w.HANDLE(kernel.CreateJobObjectW(None, None))
        info = Extended()
        info.limits.flags = 0x2000 | 0x200
        info.job = 2 * 1024**3
        if not (
            self.handle
            and kernel.SetInformationJobObject(
                self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)
            )
            and kernel.AssignProcessToJobObject(self.handle, w.HANDLE(process._handle))
        ):
            self.close()
            raise OSError("job unavailable")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def environment(home, port):
    # No inherited shell, proxy, Git, package-manager, browser or service settings.
    env = PrivateDict(PATH=tool_path(), LANG="C", LC_ALL="C", HOME=str(home), TMPDIR=str(home))
    if os.name == "nt":
        env.update(
            SystemRoot=os.environ["SystemRoot"],
            USERPROFILE=str(home),
            TEMP=str(home),
            TMP=str(home),
        )
    if port:
        env.update(PORT=str(port), HOST="127.0.0.1")
    return env


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Process:
    def __init__(self, command, root, argv, port=None):
        cwd, binary = command.authorize(root, argv)
        home = private_dir(child(root.parent, ".command-home"))
        self.output = Output()
        self.job = None
        self.stopped = threading.Event()
        self.watcher = None
        self.port = port
        args = list(argv)
        if os.name != "nt":
            args = [
                sys.executable,
                "-I",
                "-S",
                str(Path(__file__).with_name("limited.py")),
                binary,
                *args,
            ]
            binary = sys.executable
        self.process = child_call(
            subprocess.Popen,
            args,
            executable=binary,
            cwd=cwd,
            shell=False,
            env=environment(home, port),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
        try:
            if os.name == "nt":
                self.job = Job(self.process)
            self.reader = threading.Thread(
                target=self.output.consume, args=(self.process.stdout,), daemon=True
            )
            self.reader.start()
            if sys.platform == "darwin":
                self.watcher = threading.Thread(target=self.watch, daemon=True)
                self.watcher.start()
        except BaseException:
            self.process.kill()
            self.process.wait()
            self.process.stdout.close()
            raise

    def watch(self):
        while not self.stopped.wait(0.1):
            if self.process.poll() is not None:
                return
            try:
                if darwin_memory(self.process.pid) <= 2 * 1024**3:
                    continue
            except OSError:
                pass
            if not self.stopped.is_set():
                with suppress(ProcessLookupError):
                    os.killpg(self.process.pid, signal.SIGKILL)
            return

    def stop(self):
        self.stopped.set()
        if self.watcher:
            self.watcher.join()
        if self.job:
            self.job.close()
        elif os.name != "nt":
            with suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGKILL)
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.reader.join(3)
        if self.reader.is_alive():
            self.output.quarantined = True

    def ready(self, timeout):
        until = time.monotonic() + timeout
        while self.process.poll() is None:
            if self.output.quarantined:
                return False
            if time.monotonic() >= until:
                raise subprocess.TimeoutExpired("preview", timeout)
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.1):
                    return True
            except OSError:
                time.sleep(0.03)
        return False


@dataclass
class Result:
    status: str
    exit_code: int | None
    duration_ms: int
    truncated: bool
    data: bytes = field(repr=False)
    service: Process | None = field(default=None, repr=False)

    @property
    def category(self):
        if self.status == "PASS":
            return None
        if self.status == "QUARANTINED":
            return "EVIDENCE_INCOMPLETE"
        if self.status in FAILURE.values():
            return "FUNCTIONAL_FAILURE"
        return "ENV_INTERRUPTED"


def execute(project, root, step, *, argv=None, port=None):
    """Compare again with the control-plane record. Callers cannot supply a new step."""
    started = time.monotonic()
    process = service = code = None
    status = "ENV_COMMAND_ERROR"
    output = Output()
    try:
        if step not in profile(project).steps:
            reject()
        starting = step.slot == "preview_start"
        if starting:
            if os.name != "nt" and os.getuid() == 0:
                reject()
            port = unused_port()
        process = Process(step, root, step.argv if argv is None else argv, port)
        output = process.output
        if starting:
            if process.ready(step.timeout):
                service = process
                status = "PASS"
        else:
            code = child_call(process.process.wait, timeout=step.timeout)
            if code == 0:
                status = "PASS"
            elif code not in (126, 127, 137) and code > 0:
                status = FAILURE.get(step.slot, status)
    except HTTPException as error:
        if error.detail["code"] not in ("COMMAND_NOT_ALLOWED", "ENV_COMMAND_ERROR"):
            raise
        status = error.detail["code"]
    except subprocess.TimeoutExpired:
        status = "COMMAND_TIMEOUT"
    except (OSError, ValueError, subprocess.SubprocessError):
        status = "ENV_COMMAND_ERROR"
    finally:
        if process and not service:
            process.stop()
    quarantined, data = output.snapshot()
    if quarantined:
        if service:
            service.stop()
            service = None
        status = "QUARANTINED"
    elif status in FAILURE.values() and output.environment:
        status = "ENV_COMMAND_ERROR"
    return Result(
        status, code, int((time.monotonic() - started) * 1000), output.total > LIMIT, data, service
    )
