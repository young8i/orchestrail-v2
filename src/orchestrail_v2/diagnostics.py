"""Small boundaries for values that must stay on the private side of a call."""

import argparse
import logging
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar


class PrivateDict(dict):
    """Keep normal lookup and wire serialization, never render configuration in repr."""

    def __repr__(self):
        return "[REDACTED]"


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error("invalid arguments")


def child_call(call, *args, **kwargs):
    """Preserve the failure category without carrying argv, streams or chained errors."""
    try:
        return call(*args, **kwargs)
    except subprocess.TimeoutExpired as exc:
        error = subprocess.TimeoutExpired("child process", exc.timeout)
    except subprocess.CalledProcessError as exc:
        error = subprocess.CalledProcessError(exc.returncode, "child process")
    except (OSError, UnicodeError, subprocess.SubprocessError):
        error = OSError("child process unavailable")
    raise error


def run_child(*args, **kwargs):
    return child_call(subprocess.run, *args, **kwargs)


_private = ContextVar("private_request", default=False)


def _public_request(record):
    return not _private.get()


@contextmanager
def private_requests():
    """Keep identity paths, response cookies and exception args out of transport logs.

    A single stable filter per transport avoids races between concurrent probes.
    Unrelated requests in other threads/tasks continue logging normally.
    """
    for name in (
        "httpx",
        "httpcore.connection",
        "httpcore.http11",
        "httpcore.http2",
        "httpcore.proxy",
        "urllib3.connectionpool",
    ):
        logging.getLogger(name).addFilter(_public_request)
    token = _private.set(True)
    try:
        yield
    finally:
        _private.reset(token)
