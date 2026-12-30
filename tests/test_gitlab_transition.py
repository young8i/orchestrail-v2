"""Synthetic, per-request GitLab policy evidence. No external transport or real profiles."""

import json
import logging
import os
import stat
import subprocess
import sys
import warnings
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from orchestrail_v2.delivery.builtin_gitlab import (
    BuiltinGitLabDeliveryService,
    DeliverySafetyError,
)
from orchestrail_v2.infra import gitlab, preflight
from orchestrail_v2.infra import gitlab_transition as transition
from test_mn01_policy import facts
from test_secret_redaction import ACCESS, FAKES, KEYS, PERSON, safe
import test_mn01_delivery as delivery

wired = delivery.wired


@pytest.fixture
def binding():
    return transition.Binding(
        origin="http://10.67.76.72:8888",
        project="crb/hospital_case_management",
        project_id=1,
        actor=PERSON,
        human_id=7,
        bot=2,
        token_id=9,
        observer_bot=31,
        observer_id=21,
        token=FAKES[KEYS[0]],
        observer=FAKES[KEYS[1]],
    )


@pytest.fixture
def wire(binding, monkeypatch):
    p = dict(id=1, path=binding.project, bot=2, token_id=9)
    routes = facts(p)
    routes[True, "user"] = dict(id=31, bot=True, state="active", is_admin=False)
    routes[False, "projects/1/repository/branches/main"]["name"] = "main"
    for (_, path), data in routes.items():
        if "access_tokens" in path:
            data["expires_at"] = "2099-01-01"
    calls = []
    clients = []
    state = SimpleNamespace(routes=routes, calls=calls, clients=clients, fault=None)

    def reply(request):
        prefix = binding.origin + "/api/v4/"
        uri = str(request.url)
        path = uri.removeprefix(prefix).replace(
            "projects/crb%2Fhospital_case_management", "projects/1"
        )
        observed = request.headers.get("PRIVATE-TOKEN") == binding.observer
        valid = (
            request.method == "GET"
            and uri.startswith(prefix)
            and "/projects/1" not in uri
            and (observed or request.headers.get("PRIVATE-TOKEN") == binding.token)
            and not {"cookie", "authorization", "proxy-authorization"}.intersection(request.headers)
        )
        calls.append((valid, observed, path))
        logging.getLogger("httpcore.http11").debug("synthetic %s", FAKES["COOKIE"])
        if state.fault:
            return state.fault()
        return httpx.Response(
            200,
            json=routes[observed, path],
            headers={"set-cookie": "test=ignored; Path=/"},
        )

    original = httpx.Client

    def client(**kwargs):
        clients.append(kwargs.get("trust_env") is False and kwargs.get("follow_redirects") is False)
        return original(transport=httpx.MockTransport(reply), **kwargs)

    monkeypatch.setattr(httpx, "Client", client)
    return state


def test_off_by_default_even_with_environment(binding, wire, monkeypatch):
    for key, value in {
        "GITLAB_BASE_URL": binding.origin,
        "GITLAB_USERS": "{}",
        "GITLAB_PROJECTS": "{}",
        "GITLAB_ALLOW_HTTP": "true",
        "EXECUTION": "true",
    }.items():
        monkeypatch.setenv("ORCHESTRAIL_" + key, value)
    assert gitlab.configured(False) is None
    assert preflight.check("gitlab").status == "DEGRADED"
    with pytest.raises(DeliverySafetyError):
        BuiltinGitLabDeliveryService(gitlab_base_url=binding.origin, credential_provider=None)
    assert not transition.preflight(binding)
    for value in (1, "true", None, [], False):
        assert not transition.preflight(binding, allow_http=value)
    assert not wire.clients and not wire.calls


@pytest.mark.parametrize(
    "changes",
    [
        dict(origin="http://10.67.76.71:8888"),
        dict(origin="http://10.67.76.72"),
        dict(origin="http://10.67.76.72:8889"),
        dict(origin="http://10.67.76.72:08888"),
        dict(origin="http://10.67.76.72:8888/"),
        dict(origin="http://10.67.76.72:8888?"),
        dict(origin="http://10.67.76.72:8888#"),
        dict(origin="http://user@10.67.76.72:8888"),
        dict(origin="http://10.67.76.72:8888@other.invalid"),
        dict(origin="ftp://10.67.76.72:8888"),
        dict(project="crb/hospital_case_management.git"),
        dict(project="crb/other"),
        dict(project="crb%2Fhospital_case_management"),
        dict(project="crb/hospital_case_management/../other"),
        dict(project_id=True),
        dict(human_id=2),
        dict(observer_bot=2),
        dict(observer_id=9),
        dict(actor="developer196"),
        dict(actor="WANG"),
        dict(actor=""),
        dict(actor=" alias"),
        dict(bot=-1),
        dict(token=""),
    ],
)
def test_bad_destination_or_binding_never_connects(binding, wire, changes):
    with pytest.raises(ValueError):
        replace(binding, **changes)
    assert not wire.clients


def test_project_policy_is_get_only_and_not_a_delivery_adapter(binding, wire, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid")
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_OBSERVER", "ignored")
    monkeypatch.setenv("ORCHESTRAIL_MN01_ADMIN_CHECK", "statistics-403")
    assert transition.preflight(binding, allow_http=True)
    assert wire.clients == [True]
    assert all(valid for valid, _, _ in wire.calls)
    assert {(obs, path) for _, obs, path in wire.calls} == set(wire.routes) - {(True, "users/2")}
    count = len(wire.calls)
    check = transition._ProjectCheck(binding, allow_http=True)
    with check.http:
        assert not hasattr(check, "perform") and not hasattr(check, "service")
        project = SimpleNamespace(id="mall-core", admission={"real_delivery_allowed": True})
        assert not gitlab.allowed(project, binding.actor, check, [binding.project])
        for path in (
            "projects/1",
            "application/statistics",
            "users/8",
            "//other.invalid",
            transition.ROOT + "/access_tokens/1",
            transition.ROOT + "/merge_requests",
        ):
            with pytest.raises(ValueError):
                check.get(binding.project, path, True)
        with pytest.raises(ValueError):
            check.get("other", "user")
        safe(repr(binding), repr(vars(check)), caplog.text)
    assert len(wire.calls) == count


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_never_follows_location(binding, wire, status):
    for location in (
        "/users/sign_in",
        "http://other.invalid",
        "https://10.67.76.72:8888",
    ):
        wire.fault = lambda: httpx.Response(status, headers={"location": location})
        wire.calls.clear()
        assert not transition.preflight(binding, allow_http=True)
        assert len(wire.calls) == 1


@pytest.mark.parametrize(
    ("observed", "path", "change"),
    [
        (True, "user", dict(is_admin=True)),
        (True, "user", dict(id=7)),
        (True, "personal_access_tokens/self", dict(scopes=["api"])),
        (True, "personal_access_tokens/self", dict(id="../other")),
        (True, "personal_access_tokens/self", dict(user_id=2)),
        (True, "projects/1/access_tokens/21", dict(access_level=30)),
        (True, "projects/1/access_tokens/21", dict(access_level=40.0)),
        (True, "projects/1/access_tokens/21", dict(revoked=True)),
        (True, "projects/1/access_tokens/21", dict(expires_at="2000-01-01")),
        (True, "projects/1/access_tokens/21", dict(scopes=["read_api", "api"])),
        (False, "personal_access_tokens/self", dict(active=False)),
        (False, "personal_access_tokens/self", dict(expires_at=None)),
        (False, "personal_access_tokens/self", dict(scopes=["api"])),
        (
            True,
            "projects/1/access_tokens/9",
            dict(scopes=["write_repository", "api", "read_api"]),
        ),
        (True, "projects/1/access_tokens/9", dict(member_role_id=5)),
        (True, "projects/1/access_tokens/9", dict(access_level=40)),
        (True, "projects/1/access_tokens/9", dict(user_id=31)),
        (False, "user", dict(is_admin=True)),
        (False, "projects/1", dict(path_with_namespace="crb/other")),
        (False, "projects/1", dict(id=2)),
        (False, "projects/1", dict(default_branch="other")),
        (True, "projects/1/members/all/2", dict(access_level=40)),
        (True, "projects/1/members/all/7", dict(access_level=20)),
        (True, "users/7", dict(bot=True)),
        (False, "projects/1/repository/branches/main", dict(protected=False)),
        (False, "projects/1/repository/branches/main", dict(can_push=True)),
        (
            True,
            "projects/1/protected_branches?per_page=100",
            dict(allow_force_push=True),
        ),
        (
            True,
            "projects/1/protected_branches?per_page=100",
            dict(merge_access_levels=[dict(access_level=30)]),
        ),
    ],
)
def test_policy_drift_blocks(binding, wire, observed, path, change):
    row = wire.routes[observed, path]
    (row[0] if isinstance(row, list) else row).update(change)
    assert not transition.preflight(binding, allow_http=True)
    assert all(valid and (obs, path) in wire.routes for valid, obs, path in wire.calls)


def test_no_admin_fallback_or_ambiguous_evidence(binding, wire):
    del wire.routes[False, "user"]["is_admin"]
    assert transition.preflight(binding, allow_http=True)
    del wire.routes[True, "users/2"]["is_admin"]
    assert not transition.preflight(binding, allow_http=True)
    for headers in (
        {"x-next-page": "2"},
        {"link": '<https://other.invalid>; rel="next"'},
    ):
        wire.fault = lambda: httpx.Response(200, json=wire.routes[True, "user"], headers=headers)
        wire.calls.clear()
        assert not transition.preflight(binding, allow_http=True) and len(wire.calls) == 1


@pytest.fixture
def console(binding, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ACCESS))
    import gitlab214

    folder = tmp_path.resolve() / "staged"
    monkeypatch.setattr(gitlab214, "console", lambda: folder)
    answers = iter(
        [
            "YES",
            "1",
            binding.actor,
            "7",
            "2",
            "9",
            "31",
            "21",
            binding.token,
            binding.observer,
        ]
    )
    monkeypatch.setattr(gitlab214.getpass, "getpass", lambda prompt: next(answers))
    return gitlab214, folder


def test_staged_simulation_never_uses_http(wired, console, binding, monkeypatch, capsys):
    cli, folder = console
    requests = []
    monkeypatch.setattr(transition, "preflight", lambda *a, **k: requests.append(True))
    assert cli.main(["stage"]) == 0
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / cli.FILE).stat().st_mode) == 0o600
    assert cli.load(folder) == binding
    assert cli.main(["check"]) == 0
    assert cli.main(["stage"]) == 1 and cli.load(folder) == binding
    assert cli.main(["preflight-http"]) == 1 and not requests
    assert capsys.readouterr().out.splitlines() == [
        "ok=true",
        "ok=true",
        "ok=false",
        "ok=false",
    ]
    w = wired
    plan = delivery.ready(w, None)
    result = delivery.step(w, "deliveries/simulate", **plan)
    assert result["mode"] == "SIMULATION" and result["real_remote_writes"] == 0
    assert not requests and not w.git.effects and not w.git.verified


@pytest.mark.parametrize(
    "fault",
    [
        "dir",
        "file",
        "dirlink",
        "link",
        "hardlink",
        "extra",
        "duplicate",
        "reused",
        "foreign",
    ],
)
def test_private_file_fail_closed(console, fault, capsys):
    cli, folder = console
    assert cli.main(["stage"]) == 0
    path = folder / cli.FILE
    if fault == "dir":
        folder.chmod(0o750)
    elif fault == "file":
        path.chmod(0o640)
    elif fault == "dirlink":
        folder.symlink_to(folder.rename(folder.parent / "other"), target_is_directory=True)
    elif fault == "link":
        path.symlink_to(path.rename(folder.parent / "other"))
    elif fault == "hardlink":
        (folder.parent / "other").hardlink_to(path)
    elif fault == "extra":
        (folder / "other").touch()
    elif fault == "duplicate":
        path.write_text('{"actor":"duplicate",' + path.read_text()[1:])
    else:
        data = json.loads(path.read_bytes())
        data.update(
            dict(observer=data["token"]) if fault == "reused" else dict(project="crb/other")
        )
        path.write_text(json.dumps(data))
    with pytest.raises((ValueError, OSError)) as caught:
        cli.load(folder)
    safe(repr(caught.value), repr(vars(caught.value)))
    assert caught.value.__context__ is None
    assert cli.main(["check"]) == 1
    assert capsys.readouterr().out == "ok=true\nok=false\n"


def test_stage_failure_does_not_leave_private_material(console, monkeypatch, capsys):
    cli, folder = console

    def fail(_):
        raise OSError(FAKES["PASSWORD"])

    monkeypatch.setattr(os, "fsync", fail)
    assert cli.main(["stage"]) == 1 and not folder.exists()
    monkeypatch.setattr(
        cli.getpass,
        "getpass",
        lambda _: warnings.warn("stop", cli.getpass.GetPassWarning),
    )
    assert cli.main(["stage"]) == 1 and not folder.exists()
    out = capsys.readouterr()
    assert out.out == "ok=false\nok=false\n" and not out.err


def test_console_requires_explicit_one_time_choice(console, wire, monkeypatch, capsys, caplog):
    cli, folder = console
    assert cli.main(["stage"]) == 0
    answers = iter(["no", "HTTP-GET", "HTTP-GET", "no"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(answers))
    assert cli.main(["preflight-http"]) == 1 and not wire.calls
    assert cli.main(["preflight-http"]) == 0 and wire.calls
    wire.calls.clear()

    def fault():
        raise RuntimeError(repr(FAKES) + PERSON)

    wire.fault = fault
    assert cli.main(["preflight-http"]) == 1 and len(wire.calls) == 1
    assert cli.main(["preflight-http"]) == 1 and len(wire.calls) == 1
    out = capsys.readouterr()
    safe(caplog.text, out.out, out.err)
    assert out.out.splitlines() == [
        "ok=true",
        "ok=false",
        "ok=true",
        "ok=false",
        "ok=false",
    ]
    assert not out.err


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"SSH_CLIENT": "fixture"},
        {"HTTPS_PROXY": "fixture"},
        {"ORCHESTRAIL_EXECUTION": "true"},
    ],
)
def test_cli_refuses_non_console_and_external_settings(env):
    result = subprocess.run(
        [sys.executable, "-IB", "deploy/mn01/access/gitlab214.py", "stage"],
        env=env,
        input=b"",
        capture_output=True,
        timeout=5,
    )
    assert (result.returncode, result.stdout, result.stderr) == (1, b"ok=false\n", b"")


def test_console_binds_to_local_account_not_environment(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ACCESS))
    import gitlab214 as cli

    owner = tmp_path.resolve().stat().st_uid
    account = SimpleNamespace(pw_dir=str(tmp_path.resolve()))
    tty = SimpleNamespace(isatty=lambda: True)
    monkeypatch.setattr(
        cli,
        "sys",
        SimpleNamespace(flags=SimpleNamespace(isolated=True), stdin=tty, stdout=tty, stderr=tty),
    )
    env = {"HOME": "/untrusted"}
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(
        cli,
        "os",
        SimpleNamespace(
            environ=env, stat=lambda _: SimpleNamespace(st_uid=owner), getuid=lambda: owner
        ),
    )
    monkeypatch.setattr(cli.pwd, "getpwuid", lambda _: account)
    assert cli.console() == tmp_path.resolve() / ".orchestrail-gitlab-214"
    for key in (
        "SSH_CONNECTION",
        "SSH_TTY",
        "HTTP_PROXY",
        "GIT_CONFIG",
        "ORCHESTRAIL_GITLAB_OBSERVER",
    ):
        env[key] = "untrusted"
        with pytest.raises(ValueError):
            cli.console()
        del env[key]
    monkeypatch.setattr(cli.os, "getuid", lambda: owner + 1)
    with pytest.raises(ValueError):
        cli.console()


def test_reject_wrong_file_owner(console, monkeypatch, capsys):
    cli, folder = console
    assert cli.main(["stage"]) == 0
    actual = os.fstat

    def foreign(fd):
        info = actual(fd)
        return SimpleNamespace(st_uid=info.st_uid + 1, st_mode=info.st_mode)

    monkeypatch.setattr(cli.injection, "os", SimpleNamespace(**dict(vars(os), fstat=foreign)))
    with pytest.raises(ValueError):
        cli.load(folder)
    assert cli.main(["check"]) == 1
    assert capsys.readouterr().out == "ok=true\nok=false\n"
