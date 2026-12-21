"""Redis client factory."""

from fastapi import Request
from redis import Redis


def make_redis(redis_url: str, timeout_s: float = 2.0) -> "Redis":
    return Redis.from_url(
        redis_url,
        socket_connect_timeout=timeout_s,
        socket_timeout=timeout_s,
    )


def get_redis(request: Request) -> "Redis":
    client: Redis = request.app.state.redis
    return client
