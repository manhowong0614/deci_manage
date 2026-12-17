"""Config-backed private OSS transport. No local cache and no credentials in client URLs."""

import configparser
from hashlib import sha256
from pathlib import Path
import re

from flask import current_app
from config import oss_config_path


def oss_transport():
    if 'course_oss' not in current_app.extensions:
        config = current_app.config.get('DECI_COURSE_OSS_CONFIG')
        current_app.extensions['course_oss'] = CourseOSS(config)
    return current_app.extensions['course_oss']


def digest(data):
    return sha256(data).hexdigest()


class CourseOSS:
    def __init__(self, config_path=None):
        import alibabacloud_oss_v2 as oss

        settings = configparser.ConfigParser(interpolation=None)
        if not settings.read(Path(config_path) if config_path else oss_config_path(), encoding="utf-8-sig"):
            raise ValueError("OSS configuration unavailable")
        section = settings["OSS"]
        endpoint = section["endpoint"].strip().removeprefix("https://").rstrip("/")
        match = re.fullmatch(r"oss-([a-z0-9-]+?)(?:-internal)?\.aliyuncs\.com", endpoint)
        if not match:
            raise ValueError("Expected an Alibaba Cloud OSS endpoint")
        cfg = oss.config.load_default()
        cfg.endpoint, cfg.region = "https://" + endpoint, section.get("region", match[1])
        cfg.credentials_provider = oss.credentials.StaticCredentialsProvider(
            section["access_key_id"].strip(), section["access_key_secret"].strip(),
        )
        self.oss, self.client, self.bucket = oss, oss.Client(cfg), section["bucket"].strip()

    def read(self, key, size):
        result = self.client.get_object(self.oss.GetObjectRequest(bucket=self.bucket, key=key))
        if result.content_length != size:
            result.body.close()
            raise ValueError("Unexpected OSS object length")
        with result.body as body:
            data = body.read()
        if len(data) != size:
            raise ValueError("Unexpected OSS object length")
        return data

    def put_verified(self, key, data, mime):
        checksum = digest(data)
        head = self.oss.HeadObjectRequest(bucket=self.bucket, key=key)
        try:
            meta = self.client.head_object(head)
        except Exception as exc:
            cause = exc.unwrap() if hasattr(exc, "unwrap") else exc
            if getattr(cause, "status_code", None) != 404 and getattr(cause, "code", None) != "NoSuchKey":
                raise ValueError(f"OSS lookup failed ({getattr(cause, 'code', type(cause).__name__)})") from None
            try:
                self.client.put_object(self.oss.PutObjectRequest(
                    bucket=self.bucket, key=key, body=data, content_type=mime, content_disposition="inline",
                    cache_control="private, max-age=86400", forbid_overwrite=True, object_acl="private",
                    metadata={"sha256": checksum},
                ))
            except Exception as exc:
                cause = exc.unwrap() if hasattr(exc, "unwrap") else exc
                if getattr(cause, "code", None) != "FileAlreadyExists":
                    raise ValueError(f"OSS upload failed ({getattr(cause, 'code', type(cause).__name__)})") from None
            meta = self.client.head_object(head)
        if meta.content_type != mime or digest(self.read(key, len(data))) != checksum:
            raise ValueError("OSS object validation failed")
