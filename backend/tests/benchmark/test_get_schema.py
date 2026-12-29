from collections.abc import Callable
from http import HTTPStatus
from typing import Any

from fastapi import Response

from infrahub.api.schema import get_schema
from infrahub.core.branch import Branch
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP


def test_get_schema(
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
) -> None:
    aio_benchmark(get_schema, response=Response(), branch=default_branch, namespaces=None)


def test_get_schema_not_modified(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
) -> None:
    first_response = Response()
    exec_async(get_schema, response=first_response, branch=default_branch, namespaces=None)
    kwargs = {
        "response": Response(),
        "branch": default_branch,
        "namespaces": None,
        "if_none_match": ['"old"', first_response.headers["ETag"]],
    }
    assert exec_async(get_schema, **kwargs).status_code == HTTPStatus.NOT_MODIFIED

    for _ in range(NBR_WARMUP):
        exec_async(get_schema, **kwargs)

    aio_benchmark(get_schema, **kwargs)
