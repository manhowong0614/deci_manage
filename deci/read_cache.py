"""Optional Redis cache for public source data. SQL stays authoritative."""

import hashlib
import json
from time import monotonic

from flask import current_app


def init_cache(app, database_url):
    url = app.config["DECI_REDIS_URL"]
    if not url:
        return
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    # An app pointed at a different database must never reuse these rows.
    db_id = (database_url.drivername, database_url.host, database_url.port, database_url.database)
    identity = json.dumps([db_id, app.config["DECI_CACHE_NAMESPACE"]]).encode()
    prefix = "deci:source:v1:" + hashlib.sha256(identity).hexdigest()[:24]
    client = Redis.from_url(
        url, socket_connect_timeout=0.2, socket_timeout=0.2,
        retry=Retry(NoBackoff(), 0),
    )
    app.extensions["deci_read_cache"] = SourceCache(client, prefix)


class SourceCache:
    def __init__(self, client, prefix):
        self.client = client
        self.prefix = prefix
        self.retry_at = 0.0

    def load(self, family, identity, ttl, loader):
        from redis.exceptions import RedisError

        if ttl <= 0 or monotonic() < self.retry_at:
            return loader()
        token = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
        key = f"{self.prefix}:{family}:{token}"
        try:
            encoded = self.client.get(key)
        except RedisError:
            self.retry_at = monotonic() + 5
            return loader()
        if encoded is not None:
            try:
                return json.loads(encoded)
            except (ValueError, UnicodeError):
                pass

        # Never store DB failures or unknown IDs.
        value = loader()
        if value is not None:
            try:
                payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
                if len(payload) <= 1024 * 1024:
                    # An overlapping miss may already have populated a valid response.
                    self.client.set(key, payload, ex=ttl, nx=encoded is None)
            except (TypeError, ValueError):
                pass
            except RedisError:
                self.retry_at = monotonic() + 5
        return value


def cached(family, identity, loader, *, ttl="DECI_CACHE_CATALOG_TTL"):
    cache = current_app.extensions.get("deci_read_cache")
    return cache.load(family, identity, current_app.config[ttl], loader) if cache else loader()
