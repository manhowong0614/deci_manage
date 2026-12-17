"""Resolve verified product images without making the app depend on OSS credentials."""

from functools import lru_cache
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from flask import Response, current_app, has_app_context

from . import deci

DEFAULT_MANIFEST = Path(__file__).with_name("data") / "oss-images.json"
PREFIX = "/deci/static/"
IMAGE = re.compile(r"/(?:deci/static/)?(?:assets|gameplay/assets|admin)/[A-Za-z0-9_.\/-]+\.(?:png|jpe?g|svg|webp|gif|ico)\Z", re.I)
OBJECT = re.compile(r"/(?:[A-Za-z0-9_-]+/)*deci/images/([a-f0-9]{64})\.(?:png|jpg|svg|webp|gif|ico)\Z")
ADMIN_ART = ("admin/mark.svg", "admin/orbit.svg")


def image_key(value):
    return isinstance(value, str) and IMAGE.fullmatch(value) and not any(
        part in ("", ".", "..") for part in value[1:].split("/")
    )


def verified_image(url):
    if not isinstance(url, str) or not url.isascii() or any(c.isspace() for c in url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if (parts.scheme != "https" or not re.fullmatch(r"[a-zA-Z0-9.-]+", parts.netloc)
            or parts.query or parts.fragment):
        return None
    match = OBJECT.fullmatch(parts.path)
    return match[1] if match else None


@lru_cache(maxsize=4)
def read_manifest(path, signature, cdn=""):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(images := data.get("images", {}).get("backend"), dict):
        raise ValueError("Invalid OSS image manifest")
    if not all(image_key(key) and key.startswith(PREFIX) and verified_image(value) for key, value in images.items()):
        raise ValueError("Unsafe entry in OSS image manifest")
    if cdn and re.fullmatch(r"https://[a-zA-Z0-9.-]+", cdn):
        return {key: cdn + urlsplit(url).path for key, url in images.items()}
    return images


def published_images():
    configured = current_app.config.get("DECI_IMAGE_MANIFEST") if has_app_context() else None
    path = Path(configured) if configured else DEFAULT_MANIFEST
    try:
        state = path.stat()
        cdn = current_app.config.get("DECI_CDN_ORIGIN", "") if has_app_context() else ""
        return read_manifest(path, (state.st_mtime_ns, state.st_size), cdn)
    except FileNotFoundError:
        if not configured:
            return {}
        raise


def image_url(filename):
    path = PREFIX + filename
    return published_images().get(path, path)


def atlas_images():
    prefix = PREFIX + "assets/atlas/"
    return {path.removeprefix(prefix): url for path, url in published_images().items() if path.startswith(prefix)}


def image_digest(legacy):
    if image_key(legacy) and legacy.startswith(PREFIX):
        return verified_image(published_images().get(legacy))
    return None


def resolve_payload(value):
    """Convert paths on the wire only, leaving old rounds and idempotency records intact."""
    images = published_images()
    if not images:
        return value

    def visit(obj):
        if isinstance(obj, str):
            return images.get(obj, obj) if obj.startswith(PREFIX) else obj
        if isinstance(obj, list):
            return [visit(child) for child in obj]
        if isinstance(obj, dict):
            return {k: visit(child) for k, child in obj.items()}
        return obj

    return visit(value)


def admin_sources():
    return sorted({f"https://{urlsplit(url).netloc}" for file in ADMIN_ART
                   if (url := image_url(file)).startswith("https://")})


@deci.get("/admin-art.css")
def admin_art():
    orbit = json.dumps(image_url("admin/orbit.svg"))
    return Response(f":root {{--admin-orbit: url({orbit});}}\n", mimetype="text/css")
