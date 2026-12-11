"""Upload allowlisted DECI product artwork and emit an anonymously verified URL manifest."""

import argparse
import configparser
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
FORMATS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml",
           ".webp": "image/webp", ".gif": "image/gif", ".ico": "image/x-icon"}
PREFIX = "deci/images/"
DEAD = {"/deci/static/assets/forest.png"}


def inventory(mini):
    static = ROOT / "deci" / "static"
    client = mini.resolve() / "app"
    for scope, base, folders, prefix in (
        ("backend", static, ("assets", "admin"), "/deci/static/"),
        ("mini", client, ("assets", "gameplay/assets"), "/"),
    ):
        for folder in folders:
            for p in sorted((base / folder).rglob("*")):
                if p.suffix.lower() not in FORMATS or not p.is_file():
                    continue
                if not p.resolve().is_relative_to(base.resolve()) or p.is_symlink():
                    raise ValueError(f"Unsafe image path: {p.name}")
                path = prefix + p.relative_to(base).as_posix()
                if path not in DEAD:
                    yield scope, path, p


def candidate_art(sources):
    for source in sources:
        group, sep, value = source.partition("=")
        if not sep or group not in ("seven", "depth-audio") or not Path(value).is_dir():
            raise ValueError("Use --art-source seven=PATH or depth-audio=PATH")
        for image in sorted(Path(value).glob("*.png")):
            if image.is_symlink() or not re.fullmatch(r"[a-f0-9]{24}\.png", image.name):
                raise ValueError("Candidate artwork must use the content plan's 24-digit image identifiers")
            yield "backend", f"/deci/static/assets/{group}/{image.name}", image


def https_base(value):
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query
            or parts.fragment or not re.fullmatch(r"[A-Za-z0-9./_-]*", parts.path)):
        raise ValueError("OSS public image base must be an HTTPS URL without credentials or query parameters")
    return value.rstrip("/") + "/"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def verify(url, digest, size, mime):
    request = Request(url, headers={"Accept": mime, "User-Agent": "deci-image-verification/1"})
    with build_opener(NoRedirect).open(request, timeout=15) as response:
        if response.status != 200 or response.headers.get_content_type() != mime:
            raise ValueError("Public URL did not return the expected image MIME type")
        if sha256(response.read(size + 1)).hexdigest() != digest:
            raise ValueError("Bytes downloaded from the public address do not match")


def oss_target(config_path, public_base):
    import alibabacloud_oss_v2 as oss

    settings = configparser.ConfigParser(interpolation=None)
    if not settings.read(config_path, encoding="utf-8-sig"):
        raise ValueError("OSS configuration file is unavailable")
    section = settings["OSS"]
    endpoint = section["endpoint"].strip()
    region = section.get("region")
    if not region:
        match = re.fullmatch(r"(?:https://)?oss-([a-z0-9-]+?)(?:-internal)?\.aliyuncs\.com/?", endpoint)
        if not match:
            raise ValueError("Set the OSS region explicitly for a custom endpoint")
        region = match[1]
    cfg = oss.config.load_default()
    cfg.endpoint = endpoint
    cfg.region = region
    cfg.credentials_provider = oss.credentials.StaticCredentialsProvider(
        section["access_key_id"].strip(), section["access_key_secret"].strip(),
    )
    client = oss.Client(cfg)
    bucket = section["bucket"].strip()
    base = https_base(public_base or section["oss_url"].strip())

    def upload(key, payload, mime):
        try:
            client.put_object(oss.PutObjectRequest(
                bucket=bucket, key=key, body=payload, content_type=mime, content_disposition="inline",
                cache_control="public, max-age=31536000, immutable", forbid_overwrite=True, acl="public-read",
            ))
        except Exception as exc:
            cause = exc.unwrap() if hasattr(exc, "unwrap") else exc
            code = getattr(cause, "code", None)
            if code != "FileAlreadyExists":
                raise ValueError(f"OSS upload failed ({code or type(cause).__name__}) for {key[-20:]}") from None
    return base, upload


def safe_art(file, data):
    if file.suffix.lower() == ".svg" and re.search(rb"<!DOCTYPE|<\s*(?:script|foreignObject)\b|\bon\w+\s*=", data, re.I):
        raise ValueError(f"Active SVG is not eligible for public upload: {file.name}")


def publish(records, base, upload, workers):
    images, objects = {"backend": {}, "mini": {}}, {}
    for scope, path, p in records:
        data = p.read_bytes()
        safe_art(p, data)
        digest = sha256(data).hexdigest()
        ext = p.suffix.lower().replace(".jpeg", ".jpg")
        key = PREFIX + digest + ext
        objects.setdefault(key, (p, digest, len(data), FORMATS[ext]))
        images[scope][path] = base + key

    def put_and_check(item):
        key, (p, digest, size, mime) = item
        payload = p.read_bytes()
        if sha256(payload).hexdigest() != digest:
            raise ValueError(f"Image changed during upload: {p.name}")
        upload(key, payload, mime)
        try:
            verify(base + key, digest, size, mime)
        except HTTPError as exc:
            raise ValueError(f"Anonymous OSS read failed (HTTP {exc.code})") from None

    queue = iter(objects.items())
    # Verify one object before sending a batch to a new bucket or domain.
    first = next(queue, None)
    if first:
        put_and_check(first)
    print(f"Verified first OSS image; {len(objects)} unique objects in this run", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for n, _ in enumerate(pool.map(put_and_check, queue), start=2):
            if n % 100 == 0:
                print(f"Verified {n}/{len(objects)}", flush=True)
    return dict(version=1, images=images, objects=len(objects))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mini", type=Path, help="Mini program repository, needed for the initial migration")
    p.add_argument("--art-source", action="append", default=[], metavar="GROUP=FOLDER",
                   help="Add staged training artwork to an existing backend manifest")
    p.add_argument("--config", type=Path)
    p.add_argument("--public-base")
    p.add_argument("--manifest", type=Path)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--probe", action="store_true", help="Upload and validate the live DECI brand image only")
    args = p.parse_args()
    if args.art_source:
        if args.mini or args.probe or not args.manifest or not args.manifest.is_file():
            p.error("--art-source requires an existing manifest and is separate from the initial migration")
        rows = list(candidate_art(args.art_source))
    else:
        if not args.mini or not (args.mini / "app" / "app.json").is_file():
            p.error("Expected a valid --mini project")
        rows = list(inventory(args.mini))
    if not rows or not 1 <= args.workers <= 16:
        p.error("Expected at least one image and 1–16 workers")
    print(json.dumps({s: {"images": sum(r[0] == s for r in rows), "bytes": sum(r[2].stat().st_size for r in rows if r[0] == s)}
                      for s in ("backend", "mini")}))
    if not args.apply:
        return
    if not args.config or not args.manifest and not args.probe:
        p.error("--apply requires --config and --manifest, or --config and --probe")
    if args.probe:
        rows = [r for r in rows if r[1] == "/deci/static/assets/brand/kingfisher.png"]
    try:
        manifest = publish(rows, *oss_target(args.config, args.public_base), args.workers)
    except (KeyError, ValueError, OSError) as exc:
        p.exit(1, f"Image migration halted: {exc}\n")
    if args.manifest and not args.probe:
        if args.art_source:
            previous = json.loads(args.manifest.read_text(encoding="utf-8"))
            previous["images"]["backend"].update(manifest["images"]["backend"])
            manifest = previous
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        partial = args.manifest.with_suffix(".tmp")
        partial.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        os.replace(partial, args.manifest)


if __name__ == "__main__":
    main()
