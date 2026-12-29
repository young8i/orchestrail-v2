"""Private, read-only dependency check. This entry point never starts a worker or loads the old database."""

import json
import logging
import os
from pathlib import Path
import resource
import stat
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "src")]
import engineer197 as launcher  # noqa: E402
import service  # noqa: E402

PILOT = launcher.ACCOUNT / "orchestrail-v2-32d8b51-6845014c/pilot-9e8760afe0c2"
IMAGE = "sha256:413bab3bc2e1bc14f71d29c71d145ea22d68feec25963f766508908417faec71"


def inject(directory, name):
    """Match the approved mn01 service-injection mechanism. No exports to child processes."""
    path = directory / name
    info = path.lstat()
    launcher.require(
        path.resolve() == path
        and stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o600
    )
    value = path.read_text().strip()
    launcher.require(bool(value))
    os.environ[name] = value


def configure():
    # Use the app's private PG socket and OIDC registration. Never use pilot PG or queue.
    launcher.safe_dir(launcher.APP)
    launcher.require(
        Path.cwd() == launcher.APP
        and not any(
            k.startswith(("ORCHESTRAIL_", "PG", "CLEAN_", "QUARANTINE_", "OT190_"))
            for k in os.environ
        )
    )
    service.ROOT = launcher.APP
    service.PRIVATE = launcher.APP / "private"
    service.configure("api")
    os.environ.update(
        PATH="/usr/local/bin:/usr/bin:/bin",
        ORCHESTRAIL_DOCKER_IMAGE=IMAGE,
        ORCHESTRAIL_TEMPORAL="127.0.0.1:17233",
        ORCHESTRAIL_TEMPORAL_NAMESPACE="default",
        ORCHESTRAIL_TEMPORAL_TASK_QUEUE="orchestrail-197",
    )
    launcher.require(PILOT.resolve() == PILOT)
    try:
        # HEAD/check only, no ingest or retrieval of artifacts.
        for key in ("CLEAN_ACCESS_KEY", "CLEAN_SECRET_KEY"):
            inject(PILOT / "inject/clean", key)
        os.environ.update(
            ORCHESTRAIL_MINIO="127.0.0.1:19000",
            ORCHESTRAIL_MINIO_TLS="false",
            ORCHESTRAIL_REVIEW_SOCKET=str(PILOT / "owner-188/private/review.sock"),
        )
    except (OSError, ValueError):
        print("storage injection unavailable", file=sys.stderr)
    try:
        git = PILOT / "gitlab"
        for key in (
            "PROJECTS",
            "USERS",
            "TOKEN_ORDER_API",
            "TOKEN_SHOP_WEB",
            "OBSERVER",
        ):
            inject(git / "inject", "ORCHESTRAIL_GITLAB_" + key)
        projects = json.loads(os.environ["ORCHESTRAIL_GITLAB_PROJECTS"])
        launcher.require(
            set(projects) == {"order-api", "shop-web"}
            and all(p["path"] == "mall-core/" + k for k, p in projects.items())
        )
        users = json.loads(os.environ["ORCHESTRAIL_GITLAB_USERS"])
        # An existing service-level observer only checks D2 via GET. No fallback for the live delivery service.
        print("registered_device_actor", "developer196" in users, file=sys.stderr)
        os.environ.update(
            ORCHESTRAIL_GITLAB_BASE_URL="https://127.0.0.1:19443",
            ORCHESTRAIL_GITLAB_CA_BUNDLE=str(git / "config/ssl/127.0.0.1.crt"),
            ORCHESTRAIL_MN01_ADMIN_CHECK="statistics-403",
        )
    except (OSError, ValueError, TypeError):
        print("delivery injection unavailable", file=sys.stderr)


def main():
    launcher.require(sys.argv[1:] == ["--json"])
    configure()
    from orchestrail_v2.infra.preflight import main as preflight

    return preflight()


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("preflight refused", type(exc).__name__, file=sys.stderr)
        raise SystemExit(2)
