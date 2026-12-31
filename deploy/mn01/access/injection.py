"""Private 196 installation only. File names form the complete injection allowlist."""

import json
import os
import re
import ssl
import stat

PATH = "/usr/bin:/bin:/usr/local/bin"
GIT = "ORCHESTRAIL_GITLAB_"
BUCKET_KEYS = ("ACCESS_KEY", "SECRET_KEY")
ENDPOINTS = {
    "ORCHESTRAIL_TEMPORAL": "127.0.0.1:17233",
    "ORCHESTRAIL_TEMPORAL_NAMESPACE": "default",
    "ORCHESTRAIL_TEMPORAL_TASK_QUEUE": "orchestrail-196",
}
STORAGE = {"ORCHESTRAIL_MINIO": "127.0.0.1:19000", "ORCHESTRAIL_MINIO_TLS": "false"}


def require(ok):
    if not ok:
        raise ValueError("invalid private installation")


def clean_environment():
    require(
        not any(
            key.upper().startswith(
                (
                    "ORCHESTRAIL_",
                    "OT190_",
                    "PG",
                    "CLEAN_",
                    "QUARANTINE_",
                    "MINIO_",
                    "AWS_",
                    "S3_",
                    "DOCKER_",
                    "GIT_",
                    "GITLAB_",
                    "TEMPORAL_",
                    "ENGINEER_",
                    "SSL_CERT_",
                    "DYLD_",
                    "LD_PRELOAD",
                    "REQUESTS_CA_BUNDLE",
                    "CURL_CA_BUNDLE",
                )
            )
            or key.upper().endswith("_PROXY")
            for key in os.environ
        )
    )


def directory(path):
    info = path.lstat()
    require(
        path.resolve() == path
        and stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o700
    )
    return path


def private_bytes(path):
    directory(path.parent)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o600
            and 0 < info.st_size <= 65536
        )
        data = f.read(65537)
    require(len(data) == info.st_size)
    return data


def read(path, *, pem=False):
    data = private_bytes(path)
    value = data.decode().strip()
    require(value and "\x00" not in value and (pem or value.isprintable()))
    if pem:
        require("PRIVATE KEY" not in value)
        ssl.create_default_context(cadata=value)
        return str(path)
    return value


def names(path):
    return {item.name for item in directory(path).iterdir()}


def group(path, keys):
    from orchestrail_v2.diagnostics import PrivateDict

    require(names(path) == set(keys))
    return PrivateDict((key, read(path / key)) for key in keys)


def gitlab(path):
    from orchestrail_v2.ai.drivers.live import unique
    from orchestrail_v2.diagnostics import PrivateDict

    slots = names(path)
    ca = GIT + "CA_BUNDLE"
    observer = GIT + "OBSERVER"
    keys = [GIT + k for k in ("PROJECTS", "USERS", "TOKEN_ORDER_API", "TOKEN_SHOP_WEB")]
    keys += [observer] if observer in slots else [observer + s for s in ("_ORDER_API", "_SHOP_WEB")]
    require(slots == {*keys, ca})
    result = PrivateDict((key, read(path / key)) for key in keys)
    tokens = [result[key] for key in keys[2:]]
    require(
        len(set(tokens)) == len(tokens)
        and all(value.isascii() and not any(c.isspace() for c in value) for value in tokens)
    )
    users = json.loads(result[GIT + "USERS"], object_pairs_hook=unique)
    require(
        isinstance(users, dict)
        and set(users) == {"developer196"}
        and type(users["developer196"]) is int
        and users["developer196"] > 0
    )
    projects = json.loads(result[GIT + "PROJECTS"], object_pairs_hook=unique)
    require(
        isinstance(projects, dict)
        and set(projects) == {"order-api", "shop-web"}
        and all(p["path"] == "mall-core/" + k for k, p in projects.items())
    )
    result[ca] = read(path / ca, pem=True)
    return PrivateDict(
        result,
        ORCHESTRAIL_GITLAB_BASE_URL="https://127.0.0.1:19443",
        ORCHESTRAIL_MN01_ADMIN_CHECK="statistics-403",
    )


DB_ROLE = {"m2-api": "api", "control": "worker", "relay": "worker", "node": "worker"}
ISOLATED = frozenset(DB_ROLE)
PREVIEW = "http://127.0.0.1:28452"
NAMESPACE = "orchestrail-mn01-step2"
M2_RUNTIME = dict(
    ORCHESTRAIL_TEMPORAL=ENDPOINTS["ORCHESTRAIL_TEMPORAL"],
    ORCHESTRAIL_TEMPORAL_NAMESPACE=NAMESPACE,
    ORCHESTRAIL_DISPATCH_MODE="TEMPORAL",
    ORCHESTRAIL_NODE_DEPLOYMENT="LOCAL_ISOLATED",
    ORCHESTRAIL_NODE_CONTROL="http://127.0.0.1:28451",
    ORCHESTRAIL_NODE_SLOTS="1",
)


def isolated(root, role, *, org=None):
    from orchestrail_v2.ai.drivers.live import unique
    from orchestrail_v2.diagnostics import PrivateDict

    folder = directory(root / "private/infra/m2")
    trust = folder / "trust.json"
    names_expected = {*M2_RUNTIME, "ORCHESTRAIL_NODE", "ORCHESTRAIL_TEMPORAL_TASK_QUEUE",
                      "trust.json"}
    limit = "ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST"
    slots = names(folder)
    require(slots in (names_expected, names_expected | {limit}))
    settings = PrivateDict((k, read(folder / k)) for k in names_expected - {"trust.json"})
    require(all(settings[k] == v for k, v in M2_RUNTIME.items()))
    node = settings["ORCHESTRAIL_NODE"]
    require(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", node)
            and node not in ("CONTROL_ONLY", "mn01-196"))
    require(settings["ORCHESTRAIL_TEMPORAL_TASK_QUEUE"] == "orchestrail-node-" + node)
    table = json.loads(read(trust), object_pairs_hook=unique)
    require(set(table) == {node})
    spec = table[node]
    require(org is None or spec["org_id"] == org)
    if "renewal_public" in spec:
        require(re.fullmatch("[a-f0-9]{64}", spec["renewal_public"]))
    require(set(spec) - {"renewal_public"} == {"org_id", "key", "endpoint"}
            and isinstance(spec["key"], str) and len(spec["key"]) >= 32
            and spec["endpoint"] == PREVIEW
            and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", spec["org_id"])
            and spec["org_id"] != "demo-196")
    settings["ORCHESTRAIL_NODE_TRUST_FILE"] = str(trust)
    if role in ("m2-api", "relay"):
        from m2_registry import checked

        limits = []
        if limit in slots:
            from orchestrail_v2.workspace import registry

            settings[limit] = read(folder / limit)
            limits = [item.strip() for item in settings[limit].split(",")]
            require(all(registry.web_origin(item, registry.HTTP, True) for item in limits))
        configs = checked(root)
        for config in configs.values():
            require(config["org_id"] == spec["org_id"]
                    and {r["node_selector"] for r in config["repos"]} == {node})
            if limits and config["origin"].startswith("http://"):
                require(config["origin"] in limits)
        settings[GIT + "PROJECTS_DIR"] = str(folder.parent / "projects")
    return settings


def settings(root, role):
    require(role in ("api", "worker", "review", *ISOLATED))
    directory(root)
    private = directory(root / "private")
    run = directory(root / "run")
    infra = directory(private / "infra")
    if role in ("api", "worker"):
        require(not any(os.path.lexists(infra / k) for k in ("projects", "m2", "principals")))
    if role in ISOLATED:
        require(not any(os.path.lexists(run / flag) for flag in ("m1.frozen", "m2.stopped")))
        runtime = isolated(root, role)
        if role == "control":
            return runtime
    review = role == "review"
    prefix = "QUARANTINE_" if review else "CLEAN_"
    values = group(infra / ("review" if review else "clean"), [prefix + k for k in BUCKET_KEYS])
    storage = group(infra / "storage", STORAGE)
    require(storage == STORAGE)
    values.update(
        storage,
        ORCHESTRAIL_REVIEW_SOCKET=str(run / "review.sock"),
        ORCHESTRAIL_STORAGE_ROLE="review" if review else "normal",
    )
    if role in ISOLATED:
        values.update(runtime)
    elif not review:
        image = "ORCHESTRAIL_DOCKER_IMAGE"
        runtime = group(infra / "runtime", [*ENDPOINTS, image])
        require(all(runtime[k] == v for k, v in ENDPOINTS.items()))
        require(re.fullmatch("sha256:[0-9a-f]{64}", runtime[image]))
        values.update(runtime)
        if role == "api":
            values.update(gitlab(infra / "gitlab"))
    return values


def initialize(root):
    directory(root)
    for folder in ("private", "run", "tmp", "lab"):
        (root / folder).mkdir(mode=0o700, exist_ok=True)
        directory(root / folder)
    infra = root / "private/infra"
    infra.mkdir(mode=0o700, exist_ok=True)
    directory(infra)
    for group_name in ("runtime", "storage", "clean", "review", "gitlab", "identities"):
        path = infra / group_name
        path.mkdir(mode=0o700, exist_ok=True)
        directory(path)
    for folder, entries in (("storage", STORAGE), ("runtime", ENDPOINTS)):
        for name, value in entries.items():
            path = infra / folder / name
            if not path.exists():
                with os.fdopen(
                    os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w"
                ) as f:
                    f.write(value + "\n")


def projects(root):
    """An explicit API-only entry point, separate from the 196 demo settings."""
    from orchestrail_v2.infra.gitlab_transition import load_projects

    return load_projects(root / "private/infra/projects")
