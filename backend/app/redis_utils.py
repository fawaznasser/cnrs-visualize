import os

import redis
import redis.asyncio as redis_async


DEFAULT_REDIS_URL = "redis://localhost:6379/0"


def _redis_url() -> str:
    return os.getenv("REDIS_URL", DEFAULT_REDIS_URL)


def get_redis():
    return redis.Redis.from_url(_redis_url(), decode_responses=True)


def get_async_redis():
    return redis_async.Redis.from_url(_redis_url(), decode_responses=True)


def updates_channel() -> str:
    return os.getenv("REDIS_UPDATES_CHANNEL", "updates")