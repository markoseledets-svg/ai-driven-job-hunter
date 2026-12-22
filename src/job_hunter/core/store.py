import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Any


class TTLStore:
    """Thread-safe in-memory key-value store with per-key TTL and LRU capacity eviction."""

    def __init__(
        self,
        maxsize: int = 10_000,
        *,
        sweep_interval: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        if sweep_interval <= 0:
            raise ValueError("sweep_interval must be positive")

        self._maxsize = maxsize
        self._sweep_interval = sweep_interval
        self._clock = clock
        self._last_sweep = clock()
        self._data: OrderedDict[str, tuple[Any, float]] = OrderedDict()
        self._lock = threading.RLock()

    @contextmanager
    def lock(self) -> Generator[None]:
        """Acquire the re-entrant store lock for multi-step atomic operations."""
        with self._lock:
            yield

    @staticmethod
    def _validate_ttl(ttl_seconds: float) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")

    @staticmethod
    def _is_expired(expires_at: float, now: float) -> bool:
        return expires_at <= now

    def _purge_expired(self, now: float) -> None:
        expired_keys = [
            key for key, (_, expires_at) in self._data.items() if self._is_expired(expires_at, now)
        ]
        for key in expired_keys:
            del self._data[key]
        self._last_sweep = now

    def _maintain_capacity(self, now: float) -> None:
        if now - self._last_sweep >= self._sweep_interval or len(self._data) > self._maxsize:
            self._purge_expired(now)
        while len(self._data) > self._maxsize:
            self._data.popitem(last=False)

    def _write_entry(self, key: str, value: Any, expires_at: float, now: float) -> None:
        self._data[key] = (value, expires_at)
        self._data.move_to_end(key)
        self._maintain_capacity(now)

    def get(self, key: str) -> Any | None:
        """Return cached value for `key` if present and not expired, refreshing LRU recency."""
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            value, expires_at = item
            now = self._clock()
            if self._is_expired(expires_at, now):
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        """Store `value` under `key` for `ttl_seconds`."""
        self._validate_ttl(ttl_seconds)
        with self._lock:
            now = self._clock()
            self._write_entry(key, value, now + ttl_seconds, now)

    def delete(self, key: str) -> None:
        """Remove `key` from the store if it exists."""
        with self._lock:
            self._data.pop(key, None)

    def incr(self, key: str, ttl_seconds: float) -> tuple[int, float]:
        """Increment a fixed-window integer counter and return `(count, retry_after_seconds)`."""
        self._validate_ttl(ttl_seconds)
        with self._lock:
            now = self._clock()
            item = self._data.get(key)
            if item is None or self._is_expired(item[1], now):
                self._write_entry(key, 1, now + ttl_seconds, now)
                return 1, float(ttl_seconds)

            count, expires_at = item
            if not isinstance(count, int) or isinstance(count, bool):
                raise TypeError(f"Key {key!r} does not hold an integer counter")

            new_count = count + 1
            self._data[key] = (new_count, expires_at)
            self._data.move_to_end(key)
            return new_count, max(0.0, expires_at - now)

    def clear(self) -> None:
        """Remove all entries and reset the sweep timestamp."""
        with self._lock:
            self._data.clear()
            self._last_sweep = self._clock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)
