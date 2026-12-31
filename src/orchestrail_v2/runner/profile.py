"""Frozen, admin-controlled argv. Never read a command declaration from a checkout."""

import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..ai.redaction import SENSITIVE, contains_credentials
from ..api.errors import fail
from ..workspace import registry as reg
from ..workspace.platform import child, indirect, relative

type CommandSlot = Literal[
    "install", "build", "lint", "unit_test", "preview_start", "preview_healthcheck"
]
TOOLS = frozenset({
    "python", "python3", "python3.12", "node", "npm", "yarn", "pnpm", "make",
    "go", "cargo", "gradle", "mvn", "maven", "pytest", "ruby", "java",
})
MAXIMUM = dict(
    install=300, build=300, lint=120, unit_test=300, preview_start=60, preview_healthcheck=30
)
FAILURE = dict(
    build="BUILD_COMPILE_FAILURE", lint="LINT_FAILURE", unit_test="TEST_ASSERTION_FAILURE"
)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    repo_key: str
    slot: CommandSlot
    argv: list[str] = Field(min_length=1, max_length=64, repr=False)
    timeout_seconds: int | None = Field(default=None, ge=1)
    cwd: str = "."
    # Digests of every executable project input approved by the control plane.
    reviewed_files: dict[str, str] = Field(default_factory=dict, repr=False)
    required: Literal[True] = True

    @property
    def timeout(self):
        return self.timeout_seconds or MAXIMUM[self.slot]

    def validate_argv(self):
        if self.cwd != ".":
            relative(self.cwd)
        if self.timeout > MAXIMUM[self.slot]:
            raise ValueError()
        exe, *args = self.argv
        if not Path(exe).is_absolute() and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", exe):
            raise ValueError()
        if any(
            not a
            or len(a) > 1024
            or re.search(r"[\x00-\x1f;&|$<>#\x60]", a)
            or contains_credentials(a)
            for a in self.argv
        ):
            raise ValueError()
        name = Path(exe).name.casefold().removesuffix(".exe")
        if name in {
            "sh",
            "bash",
            "zsh",
            "fish",
            "dash",
            "csh",
            "ksh",
            "cmd",
            "powershell",
            "pwsh",
            "env",
            "sudo",
            "xargs",
            "busybox",
            "ssh",
            "git",
            "curl",
            "wget",
            "npx",
            "docker",
        } or name.endswith((".cmd", ".bat", ".ps1", ".sh")):
            raise ValueError()
        if any(
            a in ("-c", "-e", "--eval", "--exec", "-m", "/c", "--command")
            or Path(a).is_absolute()
            or ".." in a.replace("\\", "/").split("/")
            or a.startswith(("--eval=", "--exec="))
            for a in args
        ):
            raise ValueError()
        for path, digest in self.reviewed_files.items():
            relative(path)
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError()
        if any(
            a.endswith((".py", ".sh", ".js", ".mjs", ".ps1", ".bat", ".cmd"))
            and a not in self.reviewed_files
            for a in args
        ):
            raise ValueError()
        if name.startswith("python"):
            if len(args) < 2 or args[0] != "-I" or args[1] not in self.reviewed_files:
                raise ValueError()
        if name in ("npm", "yarn", "pnpm") and (
            "package.json" not in self.reviewed_files
            or not args
            or args[0] not in {"ci", "install", "run", "run-script", "test"}
            or args[0] in {"ci", "install"}
            and "--ignore-scripts" not in args
        ):
            raise ValueError()
        if name in ("mvn", "maven") and "pom.xml" not in self.reviewed_files:
            raise ValueError()
        if (
            name in {"node", "gradle", "make", "cargo", "pytest", "go", "ruby", "java"}
            and not self.reviewed_files
        ):
            raise ValueError()

    def authorize(self, root, argv):
        if self.argv != list(argv):
            reject()
        try:
            self.validate_argv()
            cwd = root if self.cwd == "." else child(root, self.cwd)
            if (
                indirect(root)
                or not cwd.is_dir()
                or not cwd.resolve().is_relative_to(root.resolve())
            ):
                raise ValueError()
            for arg in self.argv[1:]:
                if arg.startswith("-") or arg in self.reviewed_files:
                    continue
                # Interpreter inputs may have no file extension.
                if arg != "." and child(cwd, arg).is_file():
                    raise ValueError()
            for item, digest in self.reviewed_files.items():
                target = child(cwd, item)
                if (
                    not target.is_file()
                    or target.stat().st_nlink != 1
                    or hashlib.sha256(target.read_bytes()).hexdigest() != digest
                ):
                    raise ValueError()
            if os.name == "nt" and not Path(argv[0]).is_absolute():
                binary = next(
                    (
                        match
                        for folder in tool_path().split(os.pathsep)
                        if (match := shutil.which(str(Path(folder) / argv[0])))
                    ),
                    None,
                )
            else:
                binary = shutil.which(argv[0], path=tool_path())
            if binary and (
                Path(binary).resolve().is_relative_to(root.parent.resolve())
                or Path(binary).resolve().name.lower().removesuffix(".exe")
                in {
                    "sh",
                    "bash",
                    "zsh",
                    "fish",
                    "dash",
                    "cmd",
                    "pwsh",
                    "powershell",
                }
                or binary.lower().endswith((".cmd", ".bat"))
            ):
                raise ValueError()
        except (ValueError, OSError):
            reject()
        if not binary:
            fail(
                503,
                "ENV_COMMAND_ERROR",
                repo_key=self.repo_key,
                slot=self.slot,
                reason="TOOL_UNAVAILABLE",
            )
        return cwd, binary

    def summary(self):
        # Paths, literals and argument values never become diagnostic text.
        name = Path(self.argv[0]).name
        if not re.fullmatch("[a-zA-Z0-9_.-]{1,48}", name) or SENSITIVE.search(name):
            name = self.slot
        safe = {
            "test",
            "build",
            "compile",
            "run",
            "lint",
            "ci",
            "-B",
            "install",
            "--ignore-scripts",
            "-DskipTests",
            "--offline",
            "--no-cache",
        }
        display = " ".join([name, *(a if a in safe else "…" for a in self.argv[1:])])
        return dict(
            repo_key=self.repo_key,
            slot=self.slot,
            display_command=display,
            timeout_seconds=self.timeout,
            required=True,
        )


def tool_path():
    if os.name == "nt":
        system = Path(os.environ["SystemRoot"])
        return os.pathsep.join([str(system / "System32"), str(system)])
    return os.defpath


def reject():
    fail(422, "COMMAND_NOT_ALLOWED", reason="ALLOWLIST")


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    profile_version: str
    config_source: Literal["CONTROL_PLANE_ALLOWLIST"] = "CONTROL_PLANE_ALLOWLIST"
    steps: list[Command] = Field(min_length=1)
    # Optional AC-specific same-origin path and visible assertion.
    cases: dict[str, dict[str, str]] = Field(default_factory=dict, repr=False)


def profile(project, *, required=True):
    data = (project.admission or {}).get("command_profile")
    if not data:
        if not required or not reg.real(project):
            return None
        fail(
            422, "COMMAND_PROFILE_MISSING", project_id=project.id, missing_items=["command_profile"]
        )
    repos = reg.registry(project)
    managed = reg.preview_mode(project) == reg.MANAGED
    try:
        p = Profile.model_validate(data)
        reg.identifier(p.profile_version)
        seen = set()
        for step in p.steps:
            key = (step.repo_key, step.slot)
            if key in seen or step.repo_key not in repos or not repos[step.repo_key].modifiable:
                raise ValueError()
            seen.add(key)
            step.validate_argv()
        for case in p.cases.values():
            if not set(case) <= {"path", "expected"} or contains_credentials(case):
                raise ValueError()
            if case.get("path"):
                relative(case["path"])
        for slot in ("preview_start", "preview_healthcheck"):
            if sum(s.slot == slot for s in p.steps) != int(managed):
                raise ValueError()
        if any(
            (r.repo_key, slot) not in seen
            for r in repos.values()
            if r.modifiable
            for slot in ("build", "unit_test")
        ):
            fail(
                422,
                "COMMAND_PROFILE_MISSING",
                project_id=project.id,
                missing_items=["command_profile"],
            )
        return p.model_copy(
            update={"steps": sorted(p.steps, key=lambda s: list(MAXIMUM).index(s.slot))}
        )
    except (ValidationError, TypeError, ValueError):
        reject()


def summary(project):
    value = profile(project, required=False)
    if value:
        return dict(
            config_source=value.config_source,
            preview_mode=reg.preview_mode(project),
            profile_version=value.profile_version,
            steps=[s.summary() for s in value.steps],
        )
