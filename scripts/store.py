"""Key-value store for the answer cache and the daily counters.

On Vercel nothing in the process survives between requests, so the hosted site
keeps these in a Redis database. Two kinds are accepted, whichever the
environment describes (Vercel sets the variables when a database is connected
to the project): any Redis reached by address (REDIS_URL), or Upstash over
its REST API (KV_REST_API_URL / UPSTASH_REDIS_REST_URL and the matching
token). With neither, plain process memory is used, which is right for the
local server and wrong for the hosted site.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request


class MemoryStore:
    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}

    def get(self, key: str) -> str | None:
        value, expires = self._data.get(key, (None, 0.0))
        return value if expires > time.time() else None

    def set(self, key: str, value: str, ttl: int) -> None:
        self._data[key] = (value, time.time() + ttl)

    def incr(self, key: str, ttl: int) -> int:
        count = int(self.get(key) or 0) + 1
        self.set(key, str(count), ttl)
        return count


class UpstashStore:
    def __init__(self, url: str, token: str) -> None:
        self._url, self._token = url.rstrip("/"), token

    def _call(self, path: str, body: list):
        request = urllib.request.Request(
            self._url + path,
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read())

    def get(self, key: str) -> str | None:
        return self._call("", ["GET", key])["result"]

    def set(self, key: str, value: str, ttl: int) -> None:
        self._call("", ["SET", key, value, "EX", ttl])

    def incr(self, key: str, ttl: int) -> int:
        return int(self._call("/pipeline", [["INCR", key], ["EXPIRE", key, ttl]])[0]["result"])


class RedisStore:
    def __init__(self, url: str) -> None:
        import redis

        self._redis = redis.Redis.from_url(url, decode_responses=True, socket_timeout=5, socket_connect_timeout=5)

    def get(self, key: str) -> str | None:
        return self._redis.get(key)

    def set(self, key: str, value: str, ttl: int) -> None:
        self._redis.set(key, value, ex=ttl)

    def incr(self, key: str, ttl: int) -> int:
        return int(self._redis.pipeline().incr(key).expire(key, ttl).execute()[0])


_shared: RedisStore | None = None  # one connection per process, reused between requests


def open_store(require_remote: bool = False):
    global _shared
    if os.environ.get("REDIS_URL"):
        _shared = _shared or RedisStore(os.environ["REDIS_URL"])
        return _shared
    url = os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL")
    token = os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        return UpstashStore(url, token)
    if require_remote:
        raise RuntimeError("no Redis database is connected (REDIS_URL, or KV_REST_API_URL and KV_REST_API_TOKEN)")
    return MemoryStore()
