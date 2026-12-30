"""One S3 identity per process. Restricted reads never cross the ingest API."""

import os
import stat
from io import BytesIO
from pathlib import Path

import httpx
import urllib3
from minio import Minio
from minio.error import S3Error

from ..diagnostics import PrivateDict, private_requests

CLEAN = "evidence-clean"
RESTRICTED = "evidence-quarantine"
_worker_keys = None


def isolate_worker():
    """Keep the S3 pair out of subprocess environments, including the Playwright driver."""
    global _worker_keys
    if restricted() or _worker_keys is not None:
        raise ValueError("invalid worker identity")
    identity()
    _worker_keys = PrivateDict((k, os.environ.pop(k)) for k in ("CLEAN_ACCESS_KEY", "CLEAN_SECRET_KEY"))


def restricted():
    role = os.getenv("ORCHESTRAIL_STORAGE_ROLE", "normal")
    if role not in ("normal", "review"):
        raise ValueError("invalid storage role")
    return role == "review"


def identity():
    prefix = "QUARANTINE_" if restricted() else "CLEAN_"
    keys = {prefix + name for name in ("ACCESS_KEY", "SECRET_KEY")}
    present = {k for k in os.environ if k.startswith(("CLEAN_", "QUARANTINE_", "MINIO_ROOT_"))}
    if _worker_keys is not None:
        if present or restricted():
            raise ValueError("mixed worker identity")
        return prefix
    if present != keys or not all(os.environ[k].strip() for k in keys):
        raise ValueError("invalid S3 identity")
    if os.getenv("ORCHESTRAIL_MINIO_TLS", "true") not in ("true", "false"):
        raise ValueError("invalid storage transport")
    return prefix


def client():
    prefix = identity()
    credentials = _worker_keys or os.environ
    return Minio(
        os.environ["ORCHESTRAIL_MINIO"],
        access_key=credentials[prefix + "ACCESS_KEY"],
        secret_key=credentials[prefix + "SECRET_KEY"],
        region="us-east-1",
        secure=os.getenv("ORCHESTRAIL_MINIO_TLS", "true") == "true",
        http_client=urllib3.PoolManager(timeout=urllib3.Timeout(connect=2, read=3), retries=False),
    )


def socket_path(*, binding=False):
    path = Path(os.environ["ORCHESTRAIL_REVIEW_SOCKET"])
    parent = path.parent.lstat()
    if (
        not path.is_absolute()
        or path.name != "review.sock"
        or path.parent.resolve() != path.parent
        or parent.st_uid != os.getuid()
        or stat.S_IMODE(parent.st_mode) != 0o700
    ):
        raise ValueError("invalid review directory")
    if not binding:
        info = path.lstat()
        if (
            not stat.S_ISSOCK(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise ValueError("invalid review socket")
    return path


@private_requests()
def bridge(method, path, data=None):
    if restricted():
        raise PermissionError()
    identity()
    with httpx.Client(
        transport=httpx.HTTPTransport(uds=str(socket_path())),
        timeout=5,
        trust_env=False,
    ) as session:
        return session.request(
            method, "http://review" + path, content=data
        ).raise_for_status()


@private_requests()
def check():
    s3 = client()
    own, other = (RESTRICTED, CLEAN) if restricted() else (CLEAN, RESTRICTED)
    if not s3.bucket_exists(own):
        return False
    s3.stat_object(own, "orchestrail-permission-check")
    try:
        s3.stat_object(other, "orchestrail-permission-check")
    except S3Error as exc:
        if exc.code != "AccessDenied":
            return False
    else:
        return False
    return restricted() or bridge("GET", "/check").status_code == 204


@private_requests()
def transfer(bucket, key, data, delete):
    try:
        identity()
        if bucket == RESTRICTED and not restricted():
            if data is not None and not delete:
                bridge("PUT", "/ingest/" + key, data)
            elif delete and data is None:
                bridge("DELETE", "/replaced/" + key)
            else:
                raise PermissionError()
            return
        if bucket != (RESTRICTED if restricted() else CLEAN):
            raise PermissionError()
        s3 = client()
        if delete:
            return s3.remove_object(bucket, key)
        if data is not None:
            s3.put_object(bucket, key, BytesIO(data), len(data))
            return
        stream = s3.get_object(bucket, key)
        try:
            return stream.read()
        finally:
            stream.close()
            stream.release_conn()
    except Exception:
        pass
    raise RuntimeError("evidence storage unavailable")
