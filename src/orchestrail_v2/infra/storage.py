"""One S3 identity per process. Restricted reads never cross the ingest API."""

import os
from io import BytesIO
import httpx
from minio import Minio
from minio.error import S3Error
import urllib3

CLEAN = "evidence-clean"
RESTRICTED = "evidence-quarantine"


def restricted():
    return os.getenv("ORCHESTRAIL_STORAGE_ROLE") == "review"


def client():
    prefix = "QUARANTINE_" if restricted() else "CLEAN_"
    other = "CLEAN_" if restricted() else "QUARANTINE_"
    if any(os.getenv(other + k) for k in ("ACCESS_KEY", "SECRET_KEY")):
        raise ValueError("mixed S3 identities")
    return Minio(
        os.environ["ORCHESTRAIL_MINIO"],
        access_key=os.environ[prefix + "ACCESS_KEY"],
        secret_key=os.environ[prefix + "SECRET_KEY"],
        region="us-east-1",
        secure=os.getenv("ORCHESTRAIL_MINIO_TLS", "true") == "true",
        http_client=urllib3.PoolManager(
            timeout=urllib3.Timeout(connect=2, read=3), retries=False
        ),
    )


def bridge(method, path, data=None):
    with httpx.Client(
        transport=httpx.HTTPTransport(uds=os.environ["ORCHESTRAIL_REVIEW_SOCKET"]),
        timeout=5,
        trust_env=False,
    ) as session:
        return session.request(
            method, "http://review" + path, content=data
        ).raise_for_status()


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


def transfer(bucket, key, data, delete):
    try:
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
