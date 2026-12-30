"""Text sampling and checked file operations on detached linked worktrees."""

import os
import re
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from ..ai.redaction import clean, contains_credentials
from ..api import lab
from .platform import child, indirect, relative, remove_tree

EXCLUDE = {
    "node_modules",
    "dist",
    "build",
    "target",
    "vendor",
    ".venv",
    "__pycache__",
    ".ssh",
    ".npmrc",
    ".netrc",
    ".pypirc",
    ".gitmodules",
    ".gitattributes",
    ".gitconfig",
    ".gitignore",
    ".gitlab-ci.yml",
    ".github",
    ".gitlab",
    ".orchestrail",
    ".aws",
}
SUFFIXES = {
    ".py",
    ".java",
    ".js",
    ".css",
    ".less",
    ".html",
    ".jsx",
    ".ts",
    ".tsx",
    ".vue",
    ".go",
    ".rs",
    ".kt",
    ".cs",
    ".cpp",
    ".h",
    ".c",
    ".scala",
    ".rb",
    ".php",
    ".swift",
    ".txt",
    ".md",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
    ".sql",
    ".properties",
    ".gradle",
    ".scss",
    ".mjs",
    ".svelte",
    ".dart",
    ".kts",
    ".conf",
}


def name(value):
    parts = relative(value)
    if (
        any(
            p.casefold() in EXCLUDE or p.casefold().startswith((".env", ".git", ".orchestrail"))
            for p in parts
        )
        or Path(value).suffix.lower() not in SUFFIXES
        or re.search("password|secret|credential|private[-_]?key|id_rsa", value, re.I)
        or contains_credentials(value)
    ):
        raise ValueError("unapproved file")
    return value


def text(value):
    if (
        not isinstance(value, str)
        or len(value.encode()) > 65536
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", value)
        or contains_credentials(value)
        or clean(value) != value
    ):
        raise ValueError("unsafe text")
    return value


def sample(path, limit=16384):
    """Only sample tracked, small text files. A proposal may never replace a partial file."""
    entries = []
    names = lab.git(path, "ls-files", "-z")
    for item in names.split("\0"):
        if not item or len(entries) >= 128 or limit < 128:
            break
        try:
            file = child(path, name(item))
            st = file.stat()
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 65536:
                continue
            data = text(file.read_bytes().decode())
            preview = data[: min(2048, limit - 64)]
            if len(item) + len(preview.encode()) + 64 > limit:
                continue
            entries.append(dict(path=item, content=preview, truncated=preview != data))
            limit -= len(preview.encode()) + len(item) + 64
        except (OSError, ValueError):
            continue
    return entries


def inspect_change(root, patch):
    path = child(root, name(patch["path"]))
    op = patch["operation"]
    value = patch.get("content")
    if op not in ("CREATE", "MODIFY", "DELETE") or (op == "DELETE") != (value is None):
        raise ValueError("invalid operation")
    if value is not None:
        text(value)
    if (op == "CREATE") == path.exists():
        raise ValueError("file precondition")
    if op == "CREATE":
        return path, True
    st = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 65536:
        raise ValueError("invalid file")
    old = text(path.read_bytes().decode())
    return path, old != value


def replace_file(root, path, data, guard):
    guard()
    if child(root, path.relative_to(root).as_posix()) != path:
        raise ValueError("unexpected file")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if indirect(path) or (path.exists() and path.stat().st_nlink != 1):
        raise ValueError("unsafe link")
    if data is None:
        guard()
        child(root, path.relative_to(root).as_posix()).unlink()
        return
    # Write a new inode, never truncate a name supplied by the checkout.
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            guard()
            handle.write(data)
        if path.exists() and path.stat().st_mode & 0o100:
            os.chmod(tmp, 0o700)
        guard()
        if child(root, path.relative_to(root).as_posix()) != path:
            raise ValueError("indirect parent")
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def rollback(run, keys, *, manual=False):
    """Roll back every affected ref and checkout. Never copy or reset the bare cache."""
    with tempfile.TemporaryDirectory(dir=lab.root()) as tmp:
        before = {}
        for key in keys:
            path = lab.tree(run, key)
            if not manual and lab.dirty(path):
                raise ValueError("dirty worktree")
            before[key] = lab.git(path, "rev-parse", "HEAD")
            if manual:
                shutil.copytree(path, Path(tmp) / key, symlinks=True)
        try:
            yield
        except BaseException:
            for key, sha in before.items():
                path = lab.tree(run, key)
                lab.git(path, "reset", "--hard", sha)
                lab.git(path, "clean", "-fdx")
                if manual:
                    remove_tree(path)
                    shutil.move(Path(tmp) / key, path)
            raise


def apply(run, keys, patches, guard, charge, *, manual=False):
    """Callers hold the task lock. Revalidate the whole grant intersection for every file."""
    if any(p["repo_key"] not in keys for p in patches):
        raise ValueError("out of scope")
    commits = {}
    seen = set()
    for patch in patches:
        key = patch["repo_key"]
        target = (key, patch["path"].casefold())
        if target in seen:
            raise ValueError("duplicate change")
        seen.add(target)
        guard(key)
        root = lab.tree(run, key)
        path, changed = inspect_change(root, patch)
        if not changed:
            continue
        data = patch.get("content")
        replace_file(root, path, data.encode() if data is not None else None, lambda: guard(key))
        charge(key)
        guard(key)
        lab.git(root, "--literal-pathspecs", "add", "-A", "--", patch["path"])
    for key in keys:
        guard(key)
        root = lab.tree(run, key)
        if manual:
            edited = lab.git(root, "diff", "--no-ext-diff", "--name-only", "-z", "HEAD").split("\0")
            edited += lab.git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
            for item in filter(None, edited):
                path = child(root, name(item))
                if path.exists():
                    if (
                        not path.is_file()
                        or path.stat().st_nlink != 1
                        or path.stat().st_size > 65536
                    ):
                        raise ValueError("invalid handover")
                    text(path.read_bytes().decode())
                guard(key)
                lab.git(root, "--literal-pathspecs", "add", "-A", "--", item)
        if lab.git(root, "diff", "--cached", "--name-only"):
            guard(key)
            lab.git(root, "commit", "-m", "Approved change")
        commits[key] = lab.git(root, "rev-parse", "HEAD")
    for key in keys:
        guard(key)
    if not lab.matches(run, commits):
        raise ValueError("workspace changed")
    return commits
