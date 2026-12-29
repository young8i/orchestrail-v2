"""Ego Lite v2.3.1. An enrolled OS account and single-use profile are both required."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
from tempfile import TemporaryDirectory

import httpx

from ..node.auth import private_json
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
            result = subprocess.run(
                [str(self.cli), action],
                input=script,
                timeout=45 if script else 3,
                text=True,
                capture_output=True,
                check=False,
                cwd=self.directory,
                env=dict(HOME=str(self.home), PATH="/usr/bin:/bin:/usr/local/bin"),
            )
        except FileNotFoundError:
            raise BrowserBlock(reason="CLI_NOT_FOUND") from None
        except subprocess.TimeoutExpired:
            raise BrowserBlock(reason="TIMEOUT") from None
        except (OSError, UnicodeError):
            raise BrowserBlock(reason="SANDBOX_BLOCKED") from None
        output = result.stdout + "\n" + result.stderr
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
        user = pwd.getpwuid(os.getuid())
        if not re.fullmatch(r"(?:orchestrail-ego|ot-ego)(?:-[a-z0-9]+)?", user.pw_name):
            raise ValueError()
        proof = private_json(path)
        cli, home = Path(proof["cli"]), Path(user.pw_dir)
        directory = path.parent
        if not (
            proof["account"] == user.pw_name
            and proof["purpose"] == "ISOLATED_EPHEMERAL"
            and proof["dedicated_instance"] is True
            and proof["fresh_profile"] is True
            and home.resolve() == home
            and directory.resolve() == directory
            and home in directory.parents
            and directory.stat().st_uid == os.getuid()
            and not directory.stat().st_mode & 0o077
            and cli.is_absolute()
            and cli.name == "ego-browser"
            and cli.resolve() == cli
            and cli.stat().st_uid in (0, os.getuid())
            and not cli.stat().st_mode & 0o022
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
    fd = os.open(journal(inst), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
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

    def _run(self, inst, step, reconnect):
        resume = step.resume or {}
        takeover = resume.get("code") == TAKEOVER or resume.get("handback") is True
        if takeover and (not reconnect or resume.get("task_space_name") != step.name):
            raise BrowserBlock(LOCKED, "PROFILE_IN_USE")
        with httpx.Client(
            base_url=step.url, follow_redirects=False, trust_env=False
        ) as http:
            html = http.get("/").raise_for_status().content
            raw = http.get("/api/order").raise_for_status().content
        # The sandbox only serves an inert, reviewed fixture. No script or
        # subresource navigation to other origins is allowed on the desktop.
        if not safe_page(html):
            raise BrowserBlock(reason="SANDBOX_BLOCKED")
        with TemporaryDirectory(dir=inst.directory) as tmp:
            shot = Path(tmp).resolve() / "sanitized.png"
            params = dict(
                name=step.name,
                profileId=inst.profile,
                identityPath=str(journal(inst).with_suffix(".space")),
                url=step.url + "/",
                path=str(shot),
                resume=takeover,
                reconnect=takeover and reconnect,
            )
            result = inst.invoke("nodejs", exercise(params))
            status = re.search(r"^OT:RESULT:(paid|mismatch)$", result, re.M)
            if not status:
                raise BrowserBlock()
            # A separate round is mandatory. An interrupted hand-off never
            # reaches this point and has no finally block that steals control.
            if "OT:FINISHED" not in inst.invoke("nodejs", finish(params)):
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
