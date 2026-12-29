"""Bounded Engineer 1.9.6 protocol. Never read an ambient login or share a session."""

import json
import os
from pathlib import Path
import pwd
import re
import selectors
import signal
import subprocess
import tempfile
import time

from . import engineer_trace as trace
from ..port import PLANNER, CODER, REVIEW, FENCE, INVALID, UNAVAILABLE

MODEL = "engineer/text-model"
ROLES = {PLANNER: "ot-plan", CODER: "ot-code", REVIEW: "ot-review"}
MAX_BYTES = 524288


def binary():
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".engineer/bin/engineer"


def invocation(payload, role):
    if payload["model"] != MODEL:
        raise ValueError
    return (
        (
            "run",
            "-m",
            MODEL,
            "--agent",
            ROLES[role],
            "--title",
            "ot196",
            "--no-chrome",
            "--format",
            "json",
        ),
        json.dumps(payload, ensure_ascii=False, allow_nan=False).encode() + b"\n",
    )


def process(root, args, data, deadline, valid, *, loopback=None):
    """Deny network by default. A synthetic provider owns its ephemeral listening socket."""
    allowed = {("--version",), ("run", "--help"), ("auth", "--help")}
    if loopback is not None:
        allowed.add(("debug", "config"))
        for role, name in ROLES.items():
            allowed.add(("debug", "agent", name))
            allowed.add(invocation({"model": MODEL}, role)[0])
    if (
        tuple(args) not in allowed
        or bool(data) != (args[0] == "run" and "--help" not in args)
        or Path("/private/tmp") not in root.parents
        or root.stat().st_uid != os.getuid()
    ):
        raise ValueError
    exe = binary()
    if (
        not exe.is_file()
        or exe.resolve() != exe
        or exe.stat().st_mode & 0o022
        or exe.stat().st_uid != os.getuid()
        or not os.access(exe, os.X_OK)
        or root.resolve() != root
        or root.stat().st_mode & 0o077
        or len(data) > MAX_BYTES
    ):
        raise ValueError
    policy = """(version 1)(allow default)(deny network*)
    (deny file-read* (subpath "/Users") (subpath "/private") (subpath "/Volumes")
      (subpath "/opt") (subpath "/Library") (subpath "/Applications")
      (subpath "/usr/local") (subpath "/Network"))
    (deny file-write*)(deny process-exec process-fork)
    (allow process-exec (literal (param "BIN")))
    (allow file-read* (literal (param "BIN")))
    (allow file-read* file-write* (subpath (param "DIR")))"""
    if loopback is not None:
        host, port = loopback.getsockname()
        if host != "127.0.0.1" or not 1024 <= port <= 65535:
            raise ValueError
        policy += f'(allow network-outbound (remote ip "localhost:{port}"))'
    env = dict(
        PATH="/usr/bin:/bin",
        HOME=str(root),
        TMPDIR=str(root),
        ENGINEER_DISABLE_AUTOUPDATE="1",
        GIT_ALLOW_PROTOCOL="",
    )
    for name in ("DATA", "CONFIG", "STATE", "CACHE"):
        env[f"XDG_{name}_HOME"] = str(root / name.lower())
    command = [
        "/usr/bin/sandbox-exec",
        "-D",
        f"BIN={exe}",
        "-D",
        f"DIR={root}",
        "-p",
        policy,
        str(exe),
        *args,
    ]
    return _exchange(command, root, env, data, deadline, valid)


def _exchange(command, root, env, data, deadline, valid, *, launched=None):
    """Shared private I/O for already validated fixed-argv invocations."""
    from .live import Failure

    if len(data) > MAX_BYTES or time.monotonic() >= deadline:
        raise Failure(UNAVAILABLE, reason="TIMEOUT")
    if not valid():
        raise Failure(FENCE)
    classifier = trace.stderr_classifier()
    with (
        selectors.DefaultSelector() as sel,
        subprocess.Popen(
            command,
            cwd=root,
            env=env,
            start_new_session=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if classifier is not None else subprocess.DEVNULL,
        ) as proc,
    ):
        trace.spawned(bool(data))
        result = bytearray()
        try:
            if launched is not None:
                launched(proc)
            sel.register(proc.stdout, selectors.EVENT_READ)
            if proc.stderr is not None:
                sel.register(proc.stderr, selectors.EVENT_READ)
            if data:
                sel.register(proc.stdin, selectors.EVENT_WRITE)
            else:
                proc.stdin.close()
            last = time.monotonic()
            while sel.get_map() or proc.poll() is None:
                now = time.monotonic()
                if now >= deadline:
                    raise Failure(UNAVAILABLE, reason="TIMEOUT")
                if now - last >= 0.2:
                    if not valid():
                        raise Failure(FENCE)
                    last = now
                for key, _ in sel.select(min(0.2, deadline - now)):
                    if key.fileobj is proc.stdin:
                        data = data[os.write(key.fd, data[:512]) :]
                        if not data:
                            sel.unregister(key.fileobj)
                            proc.stdin.close()
                    elif key.fileobj is proc.stderr:
                        # Always drain, including after the classification limit. No
                        # transcript is constructed, printed or attached to errors.
                        if not _drain_error(key.fd, classifier):
                            sel.unregister(key.fileobj)
                    else:
                        block = os.read(key.fd, 8192)
                        if not block:
                            sel.unregister(key.fileobj)
                        result.extend(block)
                        if len(result) > MAX_BYTES:
                            raise Failure(INVALID)
            if proc.returncode or data:
                raise Failure(UNAVAILABLE, reason="CLI_EXIT_ERROR")
            if not valid():
                raise Failure(FENCE)
            return bytes(result)
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            trace.exited(proc.wait(), not data)
            trace.finish_stderr(classifier)
            trace.count_events(result)


def _drain_error(fd, classifier):
    block = os.read(fd, 4096)
    if not block:
        return False
    classifier.feed(block)
    return True


def capabilities(deadline, valid):
    """Probe only public help in a fresh, network-denied HOME."""
    with tempfile.TemporaryDirectory(dir="/private/tmp") as tmp:

        def inspect(*args):
            return process(Path(tmp), args, b"", deadline, valid).decode()

        version = inspect("--version").strip()
        run = inspect("run", "--help")
        auth = inspect("auth", "--help")
        return (
            version,
            all(
                k in run
                for k in ("--model", "--agent", "--format", "--no-chrome", "--title")
            ),
            frozenset(re.findall(r"(?m)^\s*engineer auth ([a-z-]+)\s", auth)),
        )


_binding = None
_authorize = None


def bind_native(binding, authorize):
    """Explicit process-local deployment wiring. Never select an identity from caller input."""
    global _binding, _authorize
    if _binding is not None or not callable(binding) or not callable(authorize):
        raise ValueError
    _binding, _authorize = binding, authorize


def permitted(db, job, task, project, revision, execution):
    if _binding is None:
        return True
    return _authorize(db, job, task, project, revision, execution) is True


def provider(deadline, valid):
    """Only a reviewed read-only authentication binding may supply a production transport."""
    if _binding is not None:
        return _binding(deadline, valid)
    if not binary().is_file():
        raise KeyError
    version, run, auth = capabilities(deadline, valid)
    if version != "1.9.6" or not run or auth != {"info", "login", "logout", "set"}:
        raise ValueError("unreviewed Engineer interface")
    # No ambient login, implicit network or fallback.
    raise KeyError("read-only Engineer authorization unavailable")


def ready():
    return provider(time.monotonic() + 4.8, lambda: True) is not None


def request(driver, payload):
    from .live import Failure

    deadline = time.monotonic() + driver.timeout
    try:
        if _binding is not None and not getattr(driver, "job_authorized", False):
            raise ValueError
        transport = provider(deadline, driver.valid)
        with trace.stage("INPUT"):
            argv, data = invocation(payload, driver.profile.role)
    except Failure:
        raise
    except Exception:
        raise Failure(UNAVAILABLE, reason="ENGINEER_ISOLATION_UNVERIFIED") from None
    if _binding is None:
        driver.sent = True
        raw = transport(argv, data, deadline, driver.valid)
    else:
        raw = transport(argv, data, deadline, driver.valid, driver=driver)
    try:
        with trace.stage("PARSE"):
            return json.dumps(decode(raw, detailed=True, driver=driver), allow_nan=False).encode()
    except Exception:
        raise Failure(INVALID) from None


def decode(data: bytes, *, detailed=False, driver=None):
    from .live import unique

    def reject(_):
        raise ValueError

    def parse(raw):
        return json.loads(raw, object_pairs_hook=unique, parse_constant=reject)

    if len(data) > MAX_BYTES:
        raise ValueError
    events = [parse(line) for line in data.decode().split("\n") if line]
    if not 3 <= len(events) <= 128 or not all(
        isinstance(e, dict) and isinstance(e.get("part"), dict) for e in events
    ):
        raise ValueError
    sid = events[0].get("sessionID")
    mid = events[0]["part"].get("messageID")
    if not all(isinstance(x, str) and 0 < len(x) <= 128 for x in (sid, mid)):
        raise ValueError
    chunks = []
    for index, e in enumerate(events):
        expected = (
            "step_start"
            if not index
            else "step_finish"
            if index == len(events) - 1
            else "text"
        )
        part = e["part"]
        if detailed and expected == "text" and e.get("type") == "reasoning":
            # Never include reasoning in output, logs or diagnostics.
            expected = "reasoning"
        if (
            e.get("type") != expected
            or part.get("type") != expected.replace("_", "-")
            or sid != e.get("sessionID")
            or sid != part.get("sessionID")
            or mid != part.get("messageID")
        ):
            raise ValueError
        if expected == "text":
            if not isinstance(part.get("text"), str):
                raise ValueError
            chunks.append(part["text"])
    end = events[-1]["part"]
    tokens = end.get("tokens")
    if (
        end.get("reason") != "stop"
        or not isinstance(tokens, dict)
        or set(tokens) != {"input", "output", "cache", "reasoning"}
    ):
        raise ValueError
    cache = tokens["cache"]
    if not isinstance(cache, dict) or set(cache) != {"read", "write"}:
        raise ValueError
    i, o = tokens["input"], tokens["output"]
    if (
        any(
            type(n) is not int or not 0 <= n <= 100000000
            for n in (i, o, tokens["reasoning"], *cache.values())
        )
        or not i
        or not 0 < o <= 4096
        or i + sum(cache.values()) > 100000000
        or (not detailed and (tokens["reasoning"] or any(cache.values())))
    ):
        raise ValueError
    # Preserve the raw counters. Price all observed units at the conservative
    # uncached rates even if a particular backend includes overlapping counters.
    prompt = i + sum(cache.values())
    completion = o + tokens["reasoning"]
    usage = dict(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=prompt + completion,
        prompt_tokens_details=dict(cached_tokens=cache["read"]),
    )
    if driver is not None:
        driver.usage = usage
    if completion > 4096:
        raise ValueError
    output = parse("".join(chunks))
    if not isinstance(output, dict):
        raise ValueError
    return dict(output=output, usage=usage)
