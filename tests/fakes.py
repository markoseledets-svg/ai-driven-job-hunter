from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel
from uuid6 import uuid7

from job_hunter.db.models import CandidateProfile
from job_hunter.schemas.vacancy_schemas import RawVacancy
from job_hunter.sources.base import BaseJobSource


class FakeSession:
    def __init__(self) -> None:
        self.committed = False
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.committed = True
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakeProfileRepo:
    def __init__(self, profile: CandidateProfile | None) -> None:
        self.profile = profile
        self.calls = 0

    async def get_profile(self) -> CandidateProfile | None:
        self.calls += 1
        return self.profile


class FakeSource(BaseJobSource):
    def __init__(
        self,
        name: str,
        items: Sequence[RawVacancy] = (),
        error: Exception | None = None,
    ) -> None:
        self._name = name
        self._items = list(items)
        self._error = error

    @property
    def source_name(self) -> str:
        return self._name

    async def fetch(self) -> list[RawVacancy]:
        if self._error is not None:
            raise self._error
        return list(self._items)


@dataclass
class FakeUsage:
    total_token_count: int | None


@dataclass
class FakeGenaiResponse:
    parsed: BaseModel | None = None
    text: str | None = None
    usage_metadata: FakeUsage | None = None


class FakeGenaiModels:
    def __init__(self, handler: Callable[[int, str], FakeGenaiResponse]) -> None:
        self._handler = handler
        self.calls = 0
        self.recorded_configs: list[object] = []

    async def generate_content(
        self,
        *,
        model: str,
        contents: str,
        config: object,
    ) -> FakeGenaiResponse:
        self.calls += 1
        self.recorded_configs.append(config)
        return self._handler(self.calls, contents)


class FakeGenaiAio:
    def __init__(self, handler: Callable[[int, str], FakeGenaiResponse]) -> None:
        self.models = FakeGenaiModels(handler)


class FakeGenaiClient:
    def __init__(self, handler: Callable[[int, str], FakeGenaiResponse]) -> None:
        self.aio = FakeGenaiAio(handler)


def make_fake_bot_token(label: str = "demo") -> str:
    return f"test-{label}-{uuid7().hex[:8]}"
