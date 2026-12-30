"""Runner boundary. Browser output is never suitable for timeline or logs."""

from dataclasses import dataclass, field
import re
from typing import Protocol

from ..node.registry import EGO, PLAY, STUB


@dataclass(frozen=True)
class Step:
    url: str
    run_id: str
    round_no: int
    ac_id: str
    resume: dict | None = None
    managed: bool = False
    path: str = ""
    expected: str = field(default="", repr=False)

    def __post_init__(self):
        from ..runner.preview import valid

        if not valid(self.path):
            raise ValueError("invalid test path")
        if not (
            re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{2,4}", self.url)
            and re.fullmatch("[a-f0-9]{32}", self.run_id)
            and self.round_no > 0
        ):
            raise ValueError("non-local browser target")

    @property
    def name(self):
        return f"orchestrail-{self.run_id}-r{self.round_no}"


@dataclass(frozen=True)
class Observation:
    passed: bool
    excerpt: bytes = field(repr=False)
    screenshot: bytes | None = field(repr=False)
    version: str | None = None


class BrowserRunnerPort(Protocol):
    def run(self, step: Step) -> Observation: ...


class BrowserBlock(Exception):
    def __init__(self, code="EGO_LITE_UNAVAILABLE", reason="CONNECT_FAILED", *, retryable=None):
        super().__init__(code)
        self.retryable = retryable
        self.code, self.reason = code, reason


def runner(mode, *, offline=False) -> BrowserRunnerPort:
    if mode == PLAY:
        from .playwright_runner import PlaywrightRunner

        return PlaywrightRunner()
    if mode == EGO:
        from .ego_lite import EgoLiteRunner

        return EgoLiteRunner()
    if mode == STUB and offline:
        from .stub import DeterministicRunner

        return DeterministicRunner()
    raise BrowserBlock("BROWSER_RUNNER_NOT_ALLOWED", "POLICY")


def probe_available():
    from .ego_lite import available as ego
    from .playwright_runner import available as playwright

    return [mode for mode, probe in ((PLAY, playwright), (EGO, ego)) if probe()]
