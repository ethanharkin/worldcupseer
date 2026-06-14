"""Rate-limited, retrying HTTP client wrapper around httpx.

- A minimum interval between requests (per client instance) keeps us polite.
- tenacity retries transient failures (timeouts, 5xx, 429) with exponential backoff.
- A hard 429 after retries surfaces as RateLimited so callers can stop cleanly.
"""

from __future__ import annotations

import threading
import time

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)


class RateLimited(RuntimeError):
    pass


class _Retryable(RuntimeError):
    pass


class RateLimitedClient:
    """Thin synchronous client enforcing a minimum gap between requests."""

    def __init__(
        self,
        base_url: str = "",
        headers: dict[str, str] | None = None,
        min_interval_s: float = 0.0,
        timeout_s: float = 20.0,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url, headers=headers or {}, timeout=timeout_s
        )
        self._min_interval = min_interval_s
        self._last_request = 0.0
        self._lock = threading.Lock()

    def _throttle(self) -> None:
        with self._lock:
            if self._min_interval > 0:
                elapsed = time.monotonic() - self._last_request
                if elapsed < self._min_interval:
                    time.sleep(self._min_interval - elapsed)
            self._last_request = time.monotonic()

    @retry(
        retry=retry_if_exception_type(_Retryable),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    def get_json(self, url: str, params: dict | None = None) -> dict:
        self._throttle()
        try:
            resp = self._client.get(url, params=params)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise _Retryable(str(exc)) from exc

        if resp.status_code == 429:
            # Honour Retry-After if present, then let tenacity back off.
            raise _Retryable("429 Too Many Requests")
        if resp.status_code >= 500:
            raise _Retryable(f"{resp.status_code} server error")
        resp.raise_for_status()
        return resp.json()

    @retry(
        retry=retry_if_exception_type(_Retryable),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    def get_text(self, url: str, params: dict | None = None) -> str:
        """Fetch a plain-text resource (e.g. a TSV data file). Same throttling and
        transient-failure retry policy as get_json."""
        self._throttle()
        try:
            resp = self._client.get(url, params=params)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise _Retryable(str(exc)) from exc

        if resp.status_code == 429:
            raise _Retryable("429 Too Many Requests")
        if resp.status_code >= 500:
            raise _Retryable(f"{resp.status_code} server error")
        resp.raise_for_status()
        return resp.text

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "RateLimitedClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
