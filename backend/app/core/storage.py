"""S3-compatible object storage for database backups: Cloudflare R2 in production, SeaweedFS
locally. Media lives on Cloudinary (app.media), not here.

boto3 is imported inside the function so the API process only pays its memory cost
when storage is actually used (backups now, media in later phases).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.core.config import Settings, get_settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


def s3_client(settings: Settings | None = None) -> S3Client:
    import boto3
    from botocore.config import Config

    s = settings or get_settings()
    return boto3.client(
        "s3",
        endpoint_url=s.s3_endpoint_url or None,
        region_name=s.s3_region,
        aws_access_key_id=s.s3_access_key_id.get_secret_value(),
        aws_secret_access_key=s.s3_secret_access_key.get_secret_value(),
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )
