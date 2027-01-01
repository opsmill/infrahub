import asyncio

import pytest
from neo4j.exceptions import TransientError

from infrahub.exceptions import SchemaNotFoundError, ValidationError
from infrahub.graphql.loaders.shared import ErrorIsolatingDataLoader


class RecordingDataLoader(ErrorIsolatingDataLoader[str]):
    """Return each key in upper case, or raise the error that is set for it."""

    def __init__(self, errors: dict[str, Exception], exceptions_as_results: dict[str, Exception] | None = None) -> None:
        super().__init__()
        self.errors = errors
        self.exceptions_as_results = exceptions_as_results or {}
        self.reads: list[list[str]] = []

    async def read(self, keys: list[str]) -> list[str | Exception]:
        self.reads.append(keys)
        for key in keys:
            if key in self.errors:
                raise self.errors[key]
        return [self.exceptions_as_results.get(key, key.upper()) for key in keys]

    async def load_all(self, keys: list[str]) -> list[str | BaseException]:
        return await asyncio.gather(*(self.load(key) for key in keys), return_exceptions=True)


async def test_keys_without_an_error_are_read_together() -> None:
    loader = RecordingDataLoader(errors={})

    assert await loader.load_all(["a", "b", "c"]) == ["A", "B", "C"]
    assert loader.reads == [["a", "b", "c"]]


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(KeyError("peer"), id="peer_that_does_not_exist"),
        pytest.param(ValueError("At most, one relationship expected"), id="two_active_peers"),
        pytest.param(SchemaNotFoundError(branch_name="main", identifier="TestRemoved"), id="kind_without_a_schema"),
        pytest.param(ValidationError({"color": "pink must be one of ['red']"}), id="value_that_is_not_allowed"),
    ],
)
async def test_an_error_in_the_data_of_a_node_is_raised_for_its_key_only(error: Exception) -> None:
    loader = RecordingDataLoader(errors={"b": error})

    assert await loader.load_all(["a", "b", "c"]) == ["A", error, "C"]
    assert loader.reads == [["a", "b", "c"], ["a"], ["b", "c"], ["b"], ["c"]]


async def test_each_key_with_an_error_gets_its_own_error() -> None:
    errors: dict[str, Exception] = {key: KeyError(key) for key in ("a", "b", "d", "g")}
    loader = RecordingDataLoader(errors=errors)

    results = await loader.load_all(["a", "b", "c", "d", "e", "f", "g"])

    assert results == [errors["a"], errors["b"], "C", errors["d"], "E", "F", errors["g"]]


async def test_a_key_that_is_requested_alone_is_read_once() -> None:
    error = KeyError("peer")
    loader = RecordingDataLoader(errors={"a": error})

    assert await loader.load_all(["a"]) == [error]
    assert loader.reads == [["a"]]


async def test_an_error_of_the_database_fails_all_keys_and_a_retry_reads_them_again() -> None:
    error = TransientError("the leader changed")
    loader = RecordingDataLoader(errors={"b": error})

    assert await loader.load_all(["a", "b"]) == [error, error]
    loader.errors.clear()

    assert await loader.load_all(["a", "b"]) == ["A", "B"]
    assert loader.reads == [["a", "b"], ["a", "b"]]


async def test_an_error_of_the_database_after_an_error_in_the_data_fails_all_keys() -> None:
    error = TransientError("the leader changed")
    loader = RecordingDataLoader(errors={"a": KeyError("peer"), "d": error})

    assert await loader.load_all(["a", "b", "c", "d"]) == [error, error, error, error]
    assert loader.reads == [["a", "b", "c", "d"], ["a", "b"], ["a"], ["b"], ["c", "d"]]


@pytest.mark.parametrize("number_of_errors", [1, 10, 50, 500])
async def test_no_other_key_of_a_large_page_gets_an_error(number_of_errors: int) -> None:
    keys = [str(number) for number in range(500)]
    errors: dict[str, Exception] = {key: KeyError(key) for key in keys[:: 500 // number_of_errors]}
    loader = RecordingDataLoader(errors=errors)

    results = await loader.load_all(keys)

    assert len(errors) == number_of_errors
    assert results == [errors.get(key, key) for key in keys]
    assert len(loader.reads) <= 2 * len(keys) - 1


async def test_a_key_that_is_named_many_times_is_read_once() -> None:
    error = KeyError("lost")
    loader = RecordingDataLoader(errors={"lost": error})

    results = await loader.read_each(keys=["a", *["lost"] * 498, "b"])

    assert results == {"a": "A", "lost": error, "b": "B"}
    assert loader.reads == [["a", "lost", "b"], ["a"], ["lost", "b"], ["lost"], ["b"]]


async def test_no_read_is_made_without_a_key() -> None:
    loader = RecordingDataLoader(errors={})

    assert await loader.read_each(keys=[]) == {}
    assert loader.reads == []


async def test_an_exception_as_the_result_of_a_key_is_raised_without_another_read() -> None:
    error = KeyError("peer")
    loader = RecordingDataLoader(errors={}, exceptions_as_results={"b": error})

    assert await loader.load_all(["a", "b", "c"]) == ["A", error, "C"]
    assert loader.reads == [["a", "b", "c"]]


class IncompleteDataLoader(RecordingDataLoader):
    """Leave out the result of the last key, which a loader must not do."""

    async def read(self, keys: list[str]) -> list[str | Exception]:
        return (await super().read(keys=keys))[:-1]


async def test_a_read_that_returns_too_few_results_fails_all_keys_without_another_read() -> None:
    loader = IncompleteDataLoader(errors={})

    with pytest.raises(ValueError, match="shorter than argument 1"):
        await loader.read_each(keys=["a", "b", "c"])

    assert loader.reads == [["a", "b", "c"]]
