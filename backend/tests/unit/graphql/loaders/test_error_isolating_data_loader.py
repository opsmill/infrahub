import asyncio

import pytest
from neo4j.exceptions import TransientError

from infrahub.exceptions import SchemaNotFoundError, ValidationError
from infrahub.graphql.loaders.shared import MAX_READS_OF_ONE_PASS, ErrorIsolatingDataLoader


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
    assert loader.reads == [["a", "b", "c", "d"], ["a", "b"], ["c", "d"]]


async def test_one_error_on_a_large_page_is_raised_for_its_key_only() -> None:
    keys = [str(number) for number in range(10_000)]
    error = KeyError("peer")
    loader = RecordingDataLoader(errors={"7001": error})

    assert await loader.load_all(keys) == [error if key == "7001" else key for key in keys]


async def test_the_number_of_reads_is_limited_when_no_key_can_be_read() -> None:
    keys = [str(number) for number in range(1_000)]
    errors: dict[str, Exception] = {key: KeyError(key) for key in keys}
    loader = RecordingDataLoader(errors=errors)

    results = await loader.load_all(keys)

    assert len(loader.reads) == MAX_READS_OF_ONE_PASS
    assert all(isinstance(result, KeyError) for result in results)


async def test_keys_that_are_not_separated_within_the_limit_get_the_error_of_their_group() -> None:
    keys = [str(number) for number in range(1_000)]
    errors: dict[str, Exception] = {key: KeyError(key) for key in keys[500:]}
    loader = RecordingDataLoader(errors=errors | {"0": KeyError("0")})

    results = await loader.load_all(keys)

    assert len(loader.reads) == MAX_READS_OF_ONE_PASS
    assert results[250:500] == keys[250:500]
    assert all(isinstance(result, KeyError) for result in [results[0], *results[500:]])
    assert isinstance(results[1], KeyError)


async def test_an_exception_as_the_result_of_a_key_is_raised_without_another_read() -> None:
    error = KeyError("peer")
    loader = RecordingDataLoader(errors={}, exceptions_as_results={"b": error})

    assert await loader.load_all(["a", "b", "c"]) == ["A", error, "C"]
    assert loader.reads == [["a", "b", "c"]]
