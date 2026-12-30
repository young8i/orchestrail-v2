"""No upstream GitLab. Synthetic exchanges stay inside the loopback fixture."""

import json
import secrets
from contextlib import contextmanager

import pytest
from fastapi import HTTPException

from orchestrail_v2.delivery.builtin_gitlab import TransportViolation, check_origin
from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.infra import preflight
from orchestrail_v2.infra.gitlab import GenericGitLabAdapter, ProjectGitLab, for_project
from orchestrail_v2.infra.gitlab_transition import load_projects
from orchestrail_v2.workspace import registry
from test_generic_gitlab_server import OWNER, PROJECT, REPO, TARGETS, private, server as loopback
from test_generic_repo_workspace import seed

server = loopback
VIO = "GITLAB_HTTP_POLICY_VIOLATION"
BRANCH = "projects/1/repository/branches/" + TARGETS[REPO]
RULES = "projects/1/protected_branches?per_page=100"
SELF = "personal_access_tokens/self"


@contextmanager
def adapter(config):
    git = GenericGitLabAdapter(config)
    with git.http:
        yield git


@contextmanager
def denied():
    with pytest.raises(TransportViolation) as exc:
        yield
    assert exc.value.status_code == 422
    detail = exc.value.detail
    assert detail["code"] == VIO and detail["retryable"] is False
    assert detail["details"]["counts_against_fix_limit"] is False


@pytest.mark.parametrize(
    "host",
    [
        "8.8.8.8:443",
        "169.254.1.2:8080",
        "[::ffff:127.0.0.1]:8080",
        "[::1]:8080",
        "*.invalid:8080",
        "127.*.0.1:8080",
        "127.0.0.1:*",
        "127.0.0.1",
        "127.0.0.1:0",
        "127.0.0.1:08080",
        "127.0.0.1:65536",
        "127.0.0.1:80/",
        "127.0.0.1:80?a",
        "127.0.0.1:80#b",
        "127.0.0.1@127.0.0.2:80",
        "localhost:80",
        "172.32.0.1:80",
        "192.0.2.1:80",
        "0.0.0.0:80",
        "100.64.1.1:80",
        "2130706433:80",
    ],
)
def test_forbidden_origin(host):
    origin = "http://" + host
    with denied():
        check_origin(origin, registry.HTTP, origin)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.20.30.40", "172.31.0.1", "192.168.1.1"])
def test_http_needs_exact_explicit_origin(ip):
    origin = "http://" + ip + ":8000"
    check_origin(origin, registry.HTTP, origin)
    for policy, pin in (
        (registry.HTTPS, None),
        (None, origin),
        (registry.HTTPS, origin),
        (registry.HTTP, None),
        (registry.HTTP, origin + "1"),
        (registry.HTTP, origin[:-4] + "8001"),
        (registry.HTTP, "http://127.0.0.2:8000"),
    ):
        with denied():
            check_origin(origin, policy, pin)


def test_mutating_constructed_origin_never_enables_http(server):
    config = server.setup()
    with adapter(config) as git:
        git.base = server.origin + "1"
        with denied():
            git.verify(REPO, OWNER)
        git.base = server.origin
        git.service._gitlab_base_url = server.origin + "1"
        with denied():
            git.verify(REPO, OWNER)
        with denied():
            git.service.fetch_branch(server.root, REPO, target=TARGETS[REPO])
    del config["transport_policy"]
    with denied():
        GenericGitLabAdapter(config)
    config["origin"] = server.origin.replace("http:", "https:")
    with adapter(config) as git:
        git.service._gitlab_base_url = git.base = server.origin
        with denied():
            git.verify(REPO, OWNER)
    assert not server.calls


@pytest.mark.parametrize(
    "proxy", ["HTTP_PROXY", "https_proxy", "All_Proxy", "NO_PROXY", "ftp_proxy"]
)
def test_reject_proxy_before_rest_or_git(server, monkeypatch, proxy):
    config = server.setup()
    monkeypatch.setenv(proxy, server.origin)
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR", str(server.private))
    with adapter(config) as git:
        with denied():
            git.verify(REPO, OWNER)
        with denied():
            git.service.fetch_branch(server.root, REPO, target=TARGETS[REPO])
        assert preflight.check("gitlab").status != "READY"
    assert not server.calls


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_never_followed_by_git_or_rest(server, status):
    config = server.setup()
    server.redirect = status
    with adapter(config) as git:
        with denied():
            git.verify(REPO, OWNER)
        assert server.calls == [("GET", "REST")]
        mirror = server.root / "mirror.git"
        mirror.mkdir()
        seed(mirror, "init", "--bare")
        with denied():
            git.service.fetch_branch(mirror, REPO, target=TARGETS[REPO])
        assert server.calls == [("GET", "REST"), ("GET", "Git")]
    assert not server.writes


def test_tls_failure_never_falls_back_to_plain_http(server):
    config = server.setup()
    del config["transport_policy"]
    config["origin"] = server.origin.replace("http:", "https:")
    with adapter(config) as git:
        with pytest.raises(ValueError):
            git.verify(REPO, OWNER)
        mirror = server.root / "mirror.git"
        mirror.mkdir()
        seed(mirror, "init", "--bare")
        from orchestrail_v2.delivery.builtin_gitlab import DeliverySafetyError

        with pytest.raises(DeliverySafetyError):
            git.service.fetch_branch(mirror, REPO, target=TARGETS[REPO])
    assert not server.calls


def test_deny_credential_route_and_branch_mismatch(server):
    with adapter(server.setup(2)) as git:
        for path, observer in (
            ("projects/2", False),
            ("projects/2/members/all/7", True),
            ("projects/1/repository/branches/main", False),
        ):
            with denied():
                git.get(REPO, path, observer)
        with pytest.raises(HTTPException) as e:
            git.service.fetch_branch(server.root, REPO, target="main")
        assert e.value.detail["code"] == "REPO_TARGET_BRANCH_INVALID"
    assert not server.calls


@pytest.mark.parametrize(
    "alias",
    ["DEMO", "DEMO-fixture", "ＭＮ０１-pilot-fixture", "Demo_fixture", "WANG", "ops@invalid"],
)
def test_demo_denied_before_contact(server, alias):
    config = server.setup()
    config["users"] = {alias: 7}
    with pytest.raises(ValueError):
        GenericGitLabAdapter(config)
    assert not server.calls


@pytest.mark.parametrize(
    ("observer", "name", "changes"),
    [
        (False, SELF, dict(scopes=["api"])),
        (False, SELF, dict(scopes=["api", "write_repository", "sudo"])),
        (False, SELF, dict(granular_scopes=["read_repository"])),
        (False, SELF, dict(revoked=True)),
        (False, SELF, dict(expires_at="2000-01-01")),
        (True, SELF, dict(scopes=["read_api", "api"])),
        (True, SELF, dict(user_id=11)),
        (True, SELF, dict(active=False)),
        (True, "projects/1/access_tokens/21", dict(access_level=30)),
        (True, "projects/1/access_tokens/51", dict(access_level=40)),
        (True, "projects/1/access_tokens/21", dict(role="Developer")),
        (True, "projects/1/access_tokens/51", dict(member_role_id=5)),
        (True, "projects/1/access_tokens/51", dict(user_id=31)),
        (True, "projects/1/members/all/31", dict(access_level=50)),
        (True, "projects/1/members/all/11", dict(access_level=40)),
        (True, "projects/1/members/all/7", dict(access_level=20)),
        (True, "projects/1/members/all/7", dict(state="inactive")),
        (True, "users/7", dict(bot=True)),
        (True, "users/7", dict(username="DEMO")),
        (True, "user", dict(is_admin=True)),
        (False, "user", dict(is_admin=True)),
        (False, "projects/1", dict(path_with_namespace="another/project")),
    ],
)
def test_d2_denies_drift(server, observer, name, changes):
    with adapter(server.setup()) as git:
        server.routes[REPO][observer, name].update(changes)
        with pytest.raises(ValueError):
            git.verify(REPO, OWNER)
    assert not server.writes and not server.cookies


@pytest.mark.parametrize(
    ("route", "changes"),
    [
        (BRANCH, dict(protected=False)),
        (BRANCH, dict(can_push=True)),
        (BRANCH, dict(name="main")),
        (RULES, dict(name="*")),
        (RULES, dict(allow_force_push=True)),
        (RULES, dict(push_access_levels=[dict(access_level=30)])),
        (RULES, dict(merge_access_levels=[dict(access_level=40, user_id=7)])),
        ("projects/1", dict(archived=True)),
    ],
)
def test_protected_target_failure(server, route, changes):
    with adapter(server.setup()) as git:
        record = server.routes[REPO][route == RULES, route]
        (record[0] if route == RULES else record).update(changes)
        with pytest.raises(HTTPException) as e:
            git.verify(REPO, OWNER)
        assert e.value.status_code == 422 and e.value.detail["code"] == "REPO_TARGET_BRANCH_INVALID"
    assert not server.writes


@pytest.mark.parametrize(
    "fault",
    ["folder", "private", "file", "symlink", "hardlink", "different_project", "extra", "bad_json"],
)
def test_private_project_installation(server, fault):
    server.setup()
    slot = server.folder / ("delivery." + REPO)
    if fault == "folder":
        server.folder.chmod(0o755)
    elif fault == "private":
        server.private.parent.chmod(0o755)
    elif fault == "file":
        slot.chmod(0o640)
    elif fault in ("symlink", "hardlink"):
        target = server.root / "another"
        slot.rename(target)
        if fault == "symlink":
            slot.symlink_to(target)
        else:
            slot.hardlink_to(target)
    elif fault == "different_project":
        server.folder.rename(server.private / "other")
    elif fault == "bad_json":
        (server.folder / "project.json").write_text("{")
    else:
        private(server.folder / "extra", "")
    with pytest.raises(ValueError) as exc:
        load_projects(server.private)
    assert exc.value.__context__ is None and not server.calls


def test_same_key_never_routes_across_projects(server):
    from types import SimpleNamespace

    server.setup()
    source = json.loads((server.folder / "project.json").read_text())
    other = server.private / "another"
    other.mkdir(mode=0o700)
    second = dict(
        source,
        project_id="another",
        repos=[dict(source["repos"][0], gitlab_project_id=2, project_path="another/" + REPO)],
    )
    private(other / "project.json", json.dumps(second))
    for role in ("delivery", "observer"):
        private(other / (role + "." + REPO), secrets.token_urlsafe())
    configs = load_projects(server.private)
    assert isinstance(configs, PrivateDict)
    backend = ProjectGitLab(configs)

    def project(config):
        repo = config["repos"][0]
        return SimpleNamespace(
            id=config["project_id"],
            org_id=config["org_id"],
            admission=dict(transport_policy=registry.HTTP, controlled_http_origin=server.origin),
            repos_json=json.dumps(
                [
                    dict(
                        repo_key=REPO,
                        remote_origin=server.origin,
                        node_selector=repo["node_selector"],
                        project_path=repo["project_path"],
                        gitlab_project_id=repo["gitlab_project_id"],
                        target_branch=repo["target_branch"],
                    )
                ]
            ),
        )

    try:
        a, b = project(source), project(second)
        first, other_git = for_project(a, backend), for_project(b, backend)
        assert (
            first is not other_git
            and first.service.projects[REPO] != other_git.service.projects[REPO]
        )
        independent = first.secret(REPO) != other_git.secret(REPO)
        assert independent
        assert for_project(b, first) is None
        a.repos_json = b.repos_json
        with denied():
            for_project(a, backend)
        with denied():
            first.get(REPO, "projects/2")
        assert not server.calls
        assert first.verify(REPO, OWNER)
        with pytest.raises(ValueError):
            other_git.verify(REPO, OWNER)
    finally:
        backend.close()
    assert not server.writes and not server.cookies


@pytest.mark.parametrize("server", ["https"], indirect=True)
def test_strict_https_and_private_ca(server):
    config = server.setup()
    mirror = server.root / "secure.git"
    mirror.mkdir()
    seed(mirror, "init", "--bare")
    with adapter(config) as git:
        with pytest.raises(ValueError):
            git.verify(REPO, OWNER)
        assert not server.calls
    with adapter(load_projects(server.private)[PROJECT]) as git:
        assert git.policy == registry.HTTPS
        assert git.verify(REPO, OWNER)
        git.service.fetch_branch(mirror, REPO, target=TARGETS[REPO])
        assert seed(mirror, "rev-parse", TARGETS[REPO]) == server.initial[REPO]
        assert server.authenticated == {REPO}
        assert not server.cookies and not server.writes


def test_boundary_refs_survive_git_pg_approval_and_real_delivery(server, monkeypatch, cluster):
    from sqlalchemy import select
    from orchestrail_v2.persistence import models as m
    from test_generic_gitlab_flow import flow

    server.targets = {
        k: "release/" + "r" * (size - len("release/"))
        for k, size in ((REPO, 64), ("web", 65), ("reports", 240))
    }
    with flow(server, monkeypatch, 3, pg=cluster) as w:
        w.start(True)
        assert not server.writes
        w.approve()
        with w.factory() as db:
            rows = db.scalars(select(m.DeliveryRepoRow).filter_by(delivery_id=w.delivery))
            assert {row.repo_key: row.target_branch for row in rows} == server.targets
        receipt = w.execute()
        assert receipt["real_remote_writes"] == 6 and receipt["can_enter_acceptance"]
        assert {
            key: items[0]["target_branch"] for key, items in server.mrs.items()
        } == server.targets
        work = w.get("/acceptance-workspace")
        assert {r["repo_key"]: r["target_branch"] for r in work["repositories"]} == server.targets
        w.decision(work["acceptance_decision_id"], "ACCEPT_PASS")


def test_same_key_two_private_origins_use_their_own_credentials_and_mirrors(server):
    from uuid import uuid4
    from orchestrail_v2.api import lab
    from orchestrail_v2.persistence.models import ProjectRow
    from orchestrail_v2.workspace import git as mirrors
    from test_generic_gitlab_server import listening

    server.setup()
    other_root = server.root / "second"
    other_root.mkdir(mode=0o700)
    with listening(other_root) as other:
        other.targets[REPO] = "second/release"
        other.setup()
        path = other.folder / "project.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), project_id="second")))
        other.folder.rename(server.private / "second")
        configs = load_projects(server.private)
        bindings = ProjectGitLab(configs)
        try:
            for key, host in ((PROJECT, server), ("second", other)):
                row = configs[key]["repos"][0]
                project = ProjectRow(
                    org_id="org-1",
                    id=key,
                    repos_json="[]",
                    admission=dict(
                        transport_policy=registry.HTTP, controlled_http_origin=host.origin
                    ),
                )
                project.register_repositories(
                    [
                        dict(
                            repo_key=REPO,
                            remote_origin=host.origin,
                            project_path=row["project_path"],
                            gitlab_project_id=row["gitlab_project_id"],
                            target_branch=host.targets[REPO],
                            node_selector=row["node_selector"],
                        )
                    ]
                )
                git = for_project(project, bindings)
                assert git.verify(REPO, OWNER)
                run = uuid4().hex
                path = mirrors.prepare(
                    lab.root(), project, run, REPO, fetch_branch=git.service.fetch_branch
                )
                assert path == mirrors.linked(lab.root(), run, REPO, key)
                with pytest.raises(ValueError):
                    mirrors.linked(lab.root(), run, REPO, "second" if key == PROJECT else PROJECT)
                assert lab.git(path, "rev-parse", "HEAD") == host.initial[REPO]
                assert host.authenticated == {REPO} and not host.writes
                if key == PROJECT:
                    assert not other.calls
        finally:
            bindings.close()
    assert not server.cookies and not other.cookies
