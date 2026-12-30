"""Ego Lite v2.3.1. An enrolled OS account and single-use profile are both required."""

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
if os.name != "nt":
    import pwd
import re
import stat
import subprocess
from tempfile import TemporaryDirectory

import httpx

from ..node.auth import private_json
from ..workspace.platform import check_private, exclusive
from ..diagnostics import PrivateDict, run_child
from .port import BrowserBlock, Step, Observation
from .scripts import exercise, finish

TAKEOVER = "EGO_LITE_USER_TAKEOVER"
LOCKED = "EGO_LITE_PROFILE_LOCKED"


@dataclass(frozen=True, repr=False)
class Installation:
    cli: Path
    directory: Path
    home: Path
    profile: str | int

    def invoke(self, action, script=None):
        try:
            result = run_child(
                [str(self.cli), action],
                input=script,
                timeout=45 if script else 3,
                text=True,
                capture_output=True,
                check=False,
                cwd=self.directory,
                env=PrivateDict(HOME=str(self.home), PATH=os.defpath if os.name == "nt" else "/usr/bin:/bin:/usr/local/bin"),
            )
        except FileNotFoundError:
            raise BrowserBlock(reason="CLI_NOT_FOUND") from None
        except subprocess.TimeoutExpired:
            raise BrowserBlock(reason="TIMEOUT") from None
        except (OSError, UnicodeError):
            raise BrowserBlock(reason="SANDBOX_BLOCKED") from None
        output = result.stdout + "\n" + result.stderr
        if "OT:LOST" in output:
            raise BrowserBlock(TAKEOVER, "HANDLE_LOST", retryable=False)
        if (
            "user_control" in output
            or "agentDelegatedToUser" in output
            or "OT:HANDOFF" in output
        ):
            raise BrowserBlock(TAKEOVER, "MANUAL_STEP")
        if re.search(
            "profile.*(lock|in use)|EGO_TASK_SPACE_NAME_IN_USE|OT:LOCKED", output, re.I
        ):
            raise BrowserBlock(LOCKED, "PROFILE_IN_USE")
        if re.search("permission denied|sandbox|OT:UNSAFE", output, re.I):
            raise BrowserBlock(reason="SANDBOX_BLOCKED")
        if result.returncode or re.search(
            "Failed to (start ego lite|connect)", output, re.I
        ):
            raise BrowserBlock()
        return result.stdout


def installation():
    """The operator provisions an ephemeral profile in a separate test login.

    No probing of an ambient CLI, daily profile list, or running desktop is used
    to discover settings. Missing or ambiguous isolation is a hard stop.
    """
    try:
        path = Path(os.environ["ORCHESTRAIL_EGO_TEST_PROFILE_FILE"])
        if os.name == "nt":
            from types import SimpleNamespace
            user = SimpleNamespace(pw_name=os.getlogin(), pw_dir=Path.home())
        else:
            user = pwd.getpwuid(os.getuid())
        if not re.fullmatch(r"(?:orchestrail-ego|ot-ego)(?:-[a-z0-9]+)?", user.pw_name):
            raise ValueError()
        proof = private_json(path)
        cli, home = Path(proof["cli"]), Path(user.pw_dir)
        directory = path.parent
        check_private(directory, directory=True)
        if os.name == "nt":
            check_private(cli)
        if not (
            proof["account"] == user.pw_name
            and proof["purpose"] == "ISOLATED_EPHEMERAL"
            and proof["dedicated_instance"] is True
            and proof["fresh_profile"] is True
            and home.resolve() == home
            and directory.resolve() == directory
            and home in directory.parents
            and cli.is_absolute()
            and cli.name == ("ego-browser.exe" if os.name == "nt" else "ego-browser")
            and cli.resolve() == cli
            and (os.name == "nt" or (cli.stat().st_uid in (0, os.getuid()) and not cli.stat().st_mode & 0o022))
            and stat.S_ISREG(cli.stat().st_mode)
            and os.access(cli, os.X_OK)
        ):
            raise ValueError()
        profile = proof["profile_id"]
        if not (
            type(profile) in (int, str)
            and re.fullmatch("[A-Za-z0-9_-]{1,80}", str(profile))
            and str(profile).lower() not in ("0", "default", "main", "user", "personal")
            and (type(profile) is not int or profile > 0)
        ):
            raise ValueError()
        return Installation(cli, directory, home, profile)
    except (ValueError, LookupError, TypeError, OSError):
        raise BrowserBlock(reason="SANDBOX_BLOCKED") from None


def journal(inst):
    return inst.directory / (
        "used-" + hashlib.sha256(str(inst.profile).encode()).hexdigest()
    )


def verified():
    inst = installation()
    if not re.search(r"(?<![\d.])2\.3\.1(?![\d.])", inst.invoke("--version")):
        raise BrowserBlock()
    return inst


def available():
    try:
        return not journal(verified()).exists()
    except (BrowserBlock, OSError):
        return False


@contextmanager
def reserve(inst, step):
    # Keep the reservation across processes and owner hand-offs. Even a crash
    # cannot make a dirty profile available to a second run.
    from contextlib import ExitStack
    from fastapi import HTTPException

    with ExitStack() as stack:
        try:
            handle = stack.enter_context(exclusive(journal(inst), timeout=0))
        except (HTTPException, OSError):
            raise BrowserBlock(LOCKED, "PROFILE_IN_USE") from None
        owner = handle.read()
        if owner and (owner != step.name or not step.resume):
            raise BrowserBlock(LOCKED, "PROFILE_IN_USE")
        if not owner:
            handle.write(step.name)
            handle.flush()
            os.fsync(handle.fileno())
        yield bool(owner)
        handle.write("\nfinished")
        handle.flush()
        os.fsync(handle.fileno())


class EgoLiteRunner:
    def run(self, step: Step) -> Observation:
        try:
            inst = verified()
            with reserve(inst, step) as reconnect:
                return self._run(inst, step, reconnect)
        except BrowserBlock:
            raise
        except Exception:
            raise BrowserBlock() from None

    def managed_results(self, steps):
        """Reserve one single-use profile for the round, including all managed assertions."""
        outcomes = {}
        first = step = steps[0]
        try:
            inst = verified()
            with reserve(inst, first) as reconnect:
                for index, step in enumerate(steps):
                    if not step.managed or step.name != first.name or step.url != first.url:
                        raise BrowserBlock(reason="SANDBOX_BLOCKED")
                    outcomes[step.ac_id] = self._run(
                        inst, step, reconnect, continuation=index > 0, last=index + 1 == len(steps)
                    )
        except BrowserBlock as block:
            if first.resume and first.resume.get("handback") and block.code == LOCKED:
                block = BrowserBlock(TAKEOVER, "HANDLE_LOST", retryable=False)
            outcomes[step.ac_id] = block
        except Exception:
            outcomes[step.ac_id] = BrowserBlock()
        return outcomes

    def _run(self, inst, step, reconnect, *, continuation=False, last=True):
        resume = {} if continuation else step.resume or {}
        takeover = resume.get("code") == TAKEOVER or resume.get("handback") is True
        if takeover and (not reconnect or resume.get("task_space_name") != step.name):
            raise BrowserBlock(TAKEOVER, "HANDLE_LOST", retryable=False)
        if not step.managed:
            with httpx.Client(base_url=step.url, follow_redirects=False, trust_env=False) as http:
                html = http.get("/").raise_for_status().content
                raw = http.get("/api/order").raise_for_status().content
            if not safe_page(html):
                raise BrowserBlock(reason="SANDBOX_BLOCKED")
        with TemporaryDirectory(dir=inst.directory) as tmp:
            shot = Path(tmp).resolve() / "sanitized.png"
            params = dict(
                name=step.name,
                profileId=inst.profile,
                identityPath=str(journal(inst).with_suffix(".space")),
                url=step.url + "/" + step.path,
                managed=step.managed,
                expected=step.expected,
                path=str(shot),
                resume=takeover,
                reconnect=continuation or (takeover and reconnect),
                continuation=continuation,
            )
            result = inst.invoke("nodejs", exercise(params))
            pattern = r"^OT:RESULT:(pass|mismatch)$" if step.managed else r"^OT:RESULT:(paid|mismatch)$"
            status = re.search(pattern, result, re.M)
            if not status:
                raise BrowserBlock()
            # A separate round is mandatory. An interrupted hand-off never
            # reaches this point and has no finally block that steals control.
            if last and "OT:FINISHED" not in inst.invoke("nodejs", finish(params)):
                raise BrowserBlock()
            if (
                shot.is_symlink()
                or not shot.is_file()
                or shot.stat().st_size > 8_000_000
            ):
                raise BrowserBlock()
            from .evidence import PNG

            png = shot.read_bytes()
            if not png.startswith(PNG):
                raise BrowserBlock()
            if step.managed:
                return Observation(status[1] == "pass", status[1].encode(), png, "2.3.1")
            ok = status[1] == "paid" and json.loads(raw) == {"status": "paid"}
            return Observation(ok, raw + b"\n" + html, png, "2.3.1")


def safe_page(html):
    from html.parser import HTMLParser

    class Inert(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag not in {
                "html",
                "body",
                "head",
                "meta",
                "title",
                "h1",
                "output",
                "section",
                "form",
                "label",
                "input",
                "button",
                "p",
                "div",
                "span",
            }:
                raise ValueError()
            if any(
                name
                not in {
                    "charset",
                    "type",
                    "id",
                    "name",
                    "placeholder",
                    "data-page",
                    "autocomplete",
                    "data-manual-step",
                    "class",
                }
                for name, _ in attrs
            ):
                raise ValueError()

    try:
        page = Inert()
        page.feed(html.decode("utf-8"))
        page.close()
        return True
    except ValueError:
        return False
