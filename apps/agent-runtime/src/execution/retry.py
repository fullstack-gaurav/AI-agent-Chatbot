from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TypeVar

import httpx
import openai

logger = logging.getLogger(__name__)

T = TypeVar("T")

_run_deadline: ContextVar[float | None] = ContextVar("run_deadline", default=None)


@dataclass
class RetryStats:
    """Mutable so retries inside a copied context (anyio.run) stay visible."""

    count: int = 0


_retry_stats: ContextVar[RetryStats | None] = ContextVar("retry_stats", default=None)


def begin_retry_count() -> RetryStats:
    stats = RetryStats()
    _retry_stats.set(stats)
    return stats


class RunTimeoutError(TimeoutError):
    """The run exceeded its total time limit."""


@contextmanager
def run_deadline(seconds: float) -> Iterator[None]:
    token = _run_deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _run_deadline.reset(token)


def remaining_time() -> float | None:
    deadline = _run_deadline.get()
    return None if deadline is None else deadline - time.monotonic()


def check_deadline() -> None:
    remaining = remaining_time()
    if remaining is not None and remaining <= 0:
        raise RunTimeoutError("Run exceeded its time limit")


def bounded_timeout(timeout: float) -> float:
    """Shrink a per-call timeout so it never outlives the run deadline."""
    check_deadline()
    remaining = remaining_time()
    return timeout if remaining is None else min(timeout, remaining)


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: float = 0.5
    max_delay: float = 8.0

    def backoff(self, attempt: int) -> float:
        ceiling = min(self.max_delay, self.base_delay * 2 ** (attempt - 1))
        return random.uniform(0, ceiling)

       
def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, RunTimeoutError):
        return False
    if isinstance(exc, BaseExceptionGroup):
        return any(is_retryable(inner) for inner in exc.exceptions)
    if isinstance(
        exc,
        (
            openai.APIConnectionError,
            httpx.TransportError,
            TimeoutError,
            ConnectionError,
        ),
    ):
        return True

    status = _status_code(exc)
    if status is not None:
        return status in (408, 429) or status >= 500

    return exc.__cause__ is not None and is_retryable(exc.__cause__)


def _status_code(exc: BaseException) -> int | None:
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    return None


def _retry_after(exc: BaseException) -> float | None:
    response = getattr(exc, "response", None)
    value = response.headers.get("retry-after") if response is not None else None
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _next_delay(
    policy: RetryPolicy,
    attempt: int,
    exc: Exception,
    operation: str,
) -> float:
    delay = _retry_after(exc) or policy.backoff(attempt)
    remaining = remaining_time()
    if remaining is not None and delay >= remaining:
        raise RunTimeoutError(
            f"{operation} cannot be retried before the run deadline"
        ) from exc

    stats = _retry_stats.get()
    if stats is not None:
        stats.count += 1
    logger.warning(
        "%s failed on attempt %d/%d (%s); retrying in %.2fs",
        operation,
        attempt,
        policy.max_attempts,
        type(exc).__name__,
        delay,
    )
    return delay


def retry_sync(
    fn: Callable[[], T],
    policy: RetryPolicy,
    operation: str,
) -> T:
    attempt = 1
    while True:
        check_deadline()
        try:
            return fn()
        except Exception as exc:
            if attempt >= policy.max_attempts or not is_retryable(exc):
                raise
            time.sleep(_next_delay(policy, attempt, exc, operation))
            attempt += 1


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    operation: str,
) -> T:
    attempt = 1
    while True:
        check_deadline()
        try:
            return await fn()
        except Exception as exc:
            if attempt >= policy.max_attempts or not is_retryable(exc):
                raise
            await asyncio.sleep(_next_delay(policy, attempt, exc, operation))
            attempt += 1
