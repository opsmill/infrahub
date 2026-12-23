from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel

from infrahub.workers.read_cache import ModelReadCache


class Definition(BaseModel):
    name: str
    version: str = "2.0"
    tags: list[str] = []


def keep_every_definition(_definition: Definition) -> bool:
    return True


def keep_version_two(definition: Definition) -> bool:
    return definition.version == "2.0"


class RecordingSource:
    """Source that serves its current definitions, raises its current errors and records every key it is asked for."""

    def __init__(self, definitions: dict[UUID, Definition]) -> None:
        self.definitions = definitions
        self.errors: dict[UUID, Exception] = {}
        self.calls: list[UUID] = []

    async def read(self, key: UUID) -> Definition:
        self.calls.append(key)
        if key in self.errors:
            raise self.errors[key]
        return self.definitions[key]


class GatedSource(RecordingSource):
    """Source whose reads all block until released, so that concurrent callers overlap."""

    def __init__(self, definitions: dict[UUID, Definition]) -> None:
        super().__init__(definitions=definitions)
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def read(self, key: UUID) -> Definition:
        self.started.set()
        await self.release.wait()
        return await super().read(key=key)


async def test_each_key_is_read_from_the_source_on_its_own() -> None:
    first_key, second_key = uuid4(), uuid4()
    source = RecordingSource(definitions={first_key: Definition(name="first"), second_key: Definition(name="second")})
    cache = ModelReadCache(read=source.read, keep=keep_every_definition)

    names = [(await cache.read(key=key)).name for key in (first_key, second_key, first_key, second_key)]

    assert names == ["first", "second", "first", "second"]
    assert source.calls == [first_key, second_key]


async def test_a_failed_read_reaches_the_caller_and_the_next_read_retries() -> None:
    key = uuid4()
    source = RecordingSource(definitions={key: Definition(name="first")})
    source.errors[key] = ConnectionError("source unreachable")
    cache = ModelReadCache(read=source.read, keep=keep_every_definition)

    with pytest.raises(ConnectionError, match=r"^source unreachable$"):
        await cache.read(key=key)
    del source.errors[key]

    assert (await cache.read(key=key)).name == "first"
    assert source.calls == [key, key]


async def test_concurrent_reads_of_a_missing_key_share_one_source_read() -> None:
    key = uuid4()
    source = GatedSource(definitions={key: Definition(name="first")})
    cache = ModelReadCache(read=source.read, keep=keep_every_definition)

    async with asyncio.timeout(5):
        readers = [asyncio.create_task(cache.read(key=key)) for _ in range(3)]
        await source.started.wait()
        source.release.set()
        definitions = await asyncio.gather(*readers)

    assert [definition.name for definition in definitions] == ["first", "first", "first"]
    assert source.calls == [key]


async def test_concurrent_reads_of_a_failing_key_share_one_failed_read() -> None:
    key = uuid4()
    source = GatedSource(definitions={key: Definition(name="first")})
    source.errors[key] = ConnectionError("source unreachable")
    cache = ModelReadCache(read=source.read, keep=keep_every_definition)

    async with asyncio.timeout(5):
        readers = [asyncio.create_task(cache.read(key=key)) for _ in range(3)]
        await source.started.wait()
        source.release.set()
        results = await asyncio.gather(*readers, return_exceptions=True)

    assert [repr(result) for result in results] == ["ConnectionError('source unreachable')"] * 3
    assert source.calls == [key]


async def test_changing_a_returned_model_leaves_later_reads_untouched() -> None:
    key = uuid4()
    source = RecordingSource(definitions={key: Definition(name="first", tags=["core"])})
    cache = ModelReadCache(read=source.read, keep=keep_every_definition)

    returned = await cache.read(key=key)
    returned.name = "changed"
    returned.tags.append("changed")

    assert await cache.read(key=key) == Definition(name="first", tags=["core"])


async def test_a_refused_model_is_read_from_the_source_again_until_one_is_kept() -> None:
    key = uuid4()
    source = RecordingSource(definitions={key: Definition(name="first", version="1.0")})
    cache = ModelReadCache(read=source.read, keep=keep_version_two)

    names = [(await cache.read(key=key)).name]
    source.definitions[key] = Definition(name="second", version="2.0")
    names += [(await cache.read(key=key)).name for _ in range(2)]

    assert names == ["first", "second", "second"]
    assert source.calls == [key, key]


async def test_concurrent_reads_of_a_refused_model_share_one_source_read() -> None:
    key = uuid4()
    source = GatedSource(definitions={key: Definition(name="first", version="1.0")})
    cache = ModelReadCache(read=source.read, keep=keep_version_two)

    async with asyncio.timeout(5):
        readers = [asyncio.create_task(cache.read(key=key)) for _ in range(3)]
        await source.started.wait()
        source.release.set()
        definitions = await asyncio.gather(*readers)
        definitions.append(await cache.read(key=key))

    assert [definition.name for definition in definitions] == ["first", "first", "first", "first"]
    assert source.calls == [key, key]


async def test_concurrent_readers_of_a_refused_model_share_the_next_source_read() -> None:
    key = uuid4()
    source = RecordingSource(definitions={key: Definition(name="first", version="1.0")})
    cache = ModelReadCache(read=source.read, keep=keep_version_two)

    async def read_twice() -> list[str]:
        first = await cache.read(key=key)
        source.definitions[key] = Definition(name="second", version="2.0")
        second = await cache.read(key=key)
        return [first.name, second.name]

    async with asyncio.timeout(5):
        names = await asyncio.gather(*[read_twice() for _ in range(3)])

    assert names == [["first", "second"]] * 3
    assert source.calls == [key, key]
