"""Only the ephemeral bootstrap job receives both S3 identities."""

from io import BytesIO
import os
import time

from minio import Minio
from minio.credentials import StaticProvider
from minio.minioadmin import MinioAdmin


def bootstrap():
    env = os.environ
    root = StaticProvider(env["MINIO_ROOT_USER"], env["MINIO_ROOT_PASSWORD"])
    endpoint = "minio:9000"
    admin = MinioAdmin(endpoint=endpoint, credentials=root, secure=False)
    s3 = Minio(endpoint, credentials=root, secure=False)
    if (
        len(
            {
                env["MINIO_ROOT_USER"],
                env["CLEAN_ACCESS_KEY"],
                env["QUARANTINE_ACCESS_KEY"],
            }
        )
        != 3
        or len(
            {
                env["MINIO_ROOT_PASSWORD"],
                env["CLEAN_SECRET_KEY"],
                env["QUARANTINE_SECRET_KEY"],
            }
        )
        != 3
    ):
        raise ValueError()
    for role in ("clean", "quarantine"):
        bucket = "evidence-" + role
        arn = "arn:aws:s3:::" + bucket
        name = env[role.upper() + "_ACCESS_KEY"]
        if not s3.bucket_exists(bucket):
            s3.make_bucket(bucket)
        s3.put_object(bucket, "orchestrail-permission-check", BytesIO(b"ok"), 2)
        admin.user_add(name, env[role.upper() + "_SECRET_KEY"])
        admin.policy_add(
            bucket,
            policy={
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
                        "Resource": [arn],
                    },
                    {
                        "Effect": "Allow",
                        "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
                        "Resource": [arn + "/*"],
                    },
                ],
            },
        )
        admin.policy_set(bucket, user=name)


if __name__ == "__main__":
    for _ in range(12):
        try:
            bootstrap()
            break
        except Exception:
            time.sleep(3)
    else:
        raise SystemExit("storage bootstrap failed")
