"""Console-only GitLab staging. No changes to the running 196 installation."""

import getpass
import json
import logging
import os
import pwd
import resource
import sys
import warnings
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "src")]
import injection  # noqa: E402
from injection import require  # noqa: E402

FILE = "binding.json"


def console():
    injection.clean_environment()
    require(sys.flags.isolated and Path.cwd() == ROOT)
    require(not {"SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"}.intersection(os.environ))
    require(all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)))
    require(os.stat("/dev/console").st_uid == os.getuid() != 0)
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    require(home.is_absolute() and home.resolve() == home and home.stat().st_uid == os.getuid())
    return home / ".orchestrail-gitlab-214"


def collect():
    from orchestrail_v2.infra.gitlab_transition import ORIGIN, PROJECT, Binding

    ask = getpass.getpass

    def number(prompt):
        value = ask(prompt)
        require(value.isascii() and value.isdecimal())
        return int(value)

    require(ask(f"已核实本人账号及 {PROJECT} 授权，输入 YES 继续（全程隐藏） ") == "YES")
    return Binding(
        origin=ORIGIN,
        project=PROJECT,
        project_id=number("GitLab 项目数字 ID "),
        actor=ask("本人平台用户 ID "),
        human_id=number("本人 GitLab 用户数字 ID "),
        bot=number("交付机器人数字 ID "),
        token_id=number("交付令牌记录数字 ID "),
        observer_bot=number("观察机器人数字 ID "),
        observer_id=number("观察令牌记录数字 ID "),
        token=ask("项目交付令牌 "),
        observer=ask("项目只读观察令牌 "),
    )


def load(folder):
    from orchestrail_v2.ai.drivers.live import unique
    from orchestrail_v2.infra.gitlab_transition import Binding

    require(injection.names(folder) == {FILE})
    data = injection.private_bytes(folder / FILE)
    try:
        return Binding(**json.loads(data, object_pairs_hook=unique))
    except (ValueError, TypeError, RecursionError):
        pass
    raise ValueError("invalid private binding")


def stage(folder):
    # One exclusive directory per binding. No overwrite, backups or intermediate files.
    require(not folder.exists() and not folder.is_symlink())
    binding = collect()
    folder.mkdir(mode=0o700)
    created = False
    try:
        path = injection.directory(folder) / FILE
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
        created = True
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(asdict(binding), stream)
            stream.flush()
            os.fsync(stream.fileno())
        require(load(folder) == binding)
    except BaseException:
        if created:
            path.unlink()
        folder.rmdir()
        raise


def run(args):
    require(args in (["stage"], ["check"], ["preflight-http"]))
    folder = console()
    if args == ["stage"]:
        stage(folder)
        return True
    binding = load(folder)
    if args == ["check"]:
        return True
    from orchestrail_v2.infra.gitlab_transition import ORIGIN, PROJECT, preflight

    require(
        getpass.getpass(f"将向 {ORIGIN}/{PROJECT} 明文传输凭据，已另获授权才输入 HTTP-GET ")
        == "HTTP-GET"
    )
    return preflight(binding, allow_http=True)


def main(args):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            ok = run(args) is True
    except (Exception, KeyboardInterrupt):
        ok = False
    print("ok=true" if ok else "ok=false")
    return int(not ok)


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    raise SystemExit(main(sys.argv[1:]))
