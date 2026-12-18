import httpx
import pytest
from fastapi import FastAPI

from job_hunter.core.store import TTLStore
from job_hunter.web.dependencies import StoreDep


class _FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_set_get_and_delete() -> None:
    clock = _FakeClock()
    store = TTLStore(clock=clock)

    assert store.get("missing") is None

    store.set("k1", {"ok": True}, ttl_seconds=30)
    assert store.get("k1") == {"ok": True}

    store.set("k1", "updated", ttl_seconds=30)
    assert store.get("k1") == "updated"

    store.delete("k1")
    store.delete("missing")
    assert store.get("k1") is None
    assert len(store) == 0


def test_lazy_expiration_at_and_after_deadline() -> None:
    clock = _FakeClock(initial=10.0)
    store = TTLStore(clock=clock)

    store.set("short", "val", ttl_seconds=5)
    clock.advance(4.99)
    assert store.get("short") == "val"

    clock.advance(0.01)
    assert store.get("short") is None
    assert len(store) == 0


def test_incr_preserves_fixed_window_and_returns_retry_after() -> None:
    clock = _FakeClock(initial=1000.0)
    store = TTLStore(clock=clock)

    assert store.incr("rl:ip:1.2.3.4", ttl_seconds=60) == (1, 60.0)

    clock.advance(15.0)
    assert store.incr("rl:ip:1.2.3.4", ttl_seconds=60) == (2, 45.0)

    clock.advance(45.0)
    assert store.incr("rl:ip:1.2.3.4", ttl_seconds=60) == (1, 60.0)


def test_incr_rejects_non_int_and_bool_values() -> None:
    clock = _FakeClock()
    store = TTLStore(clock=clock)

    store.set("str_key", "not-an-int", ttl_seconds=60)
    with pytest.raises(TypeError):
        store.incr("str_key", ttl_seconds=60)

    store.set("bool_key", True, ttl_seconds=60)
    with pytest.raises(TypeError):
        store.incr("bool_key", ttl_seconds=60)


def test_overflow_purges_expired_before_evicting_live_entries() -> None:
    clock = _FakeClock(initial=0.0)
    store = TTLStore(maxsize=2, sweep_interval=1000.0, clock=clock)

    store.set("dead", "v1", ttl_seconds=10)
    store.set("live", "v2", ttl_seconds=100)

    clock.advance(15.0)
    store.set("new", "v3", ttl_seconds=100)

    assert store.get("dead") is None
    assert store.get("live") == "v2"
    assert store.get("new") == "v3"
    assert len(store) == 2


def test_lru_eviction_when_all_entries_live() -> None:
    clock = _FakeClock()
    store = TTLStore(maxsize=2, clock=clock)

    store.set("a", 1, ttl_seconds=60)
    store.set("b", 2, ttl_seconds=60)
    assert store.get("a") == 1

    store.set("c", 3, ttl_seconds=60)
    assert store.get("a") == 1
    assert store.get("b") is None
    assert store.get("c") == 3
    assert len(store) == 2


def test_periodic_sweep_purges_expired_keys_on_write() -> None:
    clock = _FakeClock(initial=0.0)
    store = TTLStore(maxsize=100, sweep_interval=30.0, clock=clock)

    store.set("dead_1", 1, ttl_seconds=5)
    store.set("dead_2", 2, ttl_seconds=10)
    assert len(store) == 2

    clock.advance(30.0)
    store.set("fresh", 3, ttl_seconds=60)

    assert len(store) == 1
    assert store.get("fresh") == 3


def test_validation_and_clear() -> None:
    with pytest.raises(ValueError, match="maxsize"):
        TTLStore(maxsize=0)
    with pytest.raises(ValueError, match="sweep_interval"):
        TTLStore(sweep_interval=0)

    store = TTLStore()
    with pytest.raises(ValueError, match="ttl_seconds"):
        store.set("k", "v", ttl_seconds=0)
    with pytest.raises(ValueError, match="ttl_seconds"):
        store.incr("k", ttl_seconds=-1)

    store.set("k", "v", ttl_seconds=10)
    assert len(store) == 1
    store.clear()
    assert len(store) == 0
    assert store.get("k") is None


async def test_store_wired_on_app_and_dependency(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    assert isinstance(api_app.state.store, TTLStore)

    @api_app.get("/_test-store")
    def _counter(store: StoreDep) -> dict[str, int]:
        count, _ = store.incr("probe", ttl_seconds=60)
        return {"count": count}

    first = await client.get("/_test-store")
    second = await client.get("/_test-store")

    assert first.status_code == 200
    assert first.json() == {"count": 1}
    assert second.status_code == 200
    assert second.json() == {"count": 2}
    assert api_app.state.store.get("probe") == 2
