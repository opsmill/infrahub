from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.api.internal import InstanceIdentityAPI, InstanceIdentityResolver, SearchDocs, get_config
from infrahub.core.preferences.repository import PreferenceRepository
from infrahub.exceptions import DatabaseError
from infrahub.instance_identity import InstanceColor
from tests.helpers.fixtures import get_fixtures_dir

if TYPE_CHECKING:
    from infrahub.core.preferences.models import Preference


class FailingPreferenceRepository(PreferenceRepository):
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def get_for_owner(self, owner_id: str) -> Preference | None:
        raise self.error


@dataclass
class ReadFailureCase:
    name: str
    error: Exception


READ_FAILURE_CASES: list[ReadFailureCase] = [
    ReadFailureCase(name="database_error", error=DatabaseError(message="Unable to connect to the database")),
    ReadFailureCase(name="unexpected_error", error=RuntimeError("read() called while another coroutine is waiting")),
]


@pytest.mark.parametrize("case", READ_FAILURE_CASES, ids=lambda case: case.name)
async def test_a_failed_read_serves_no_identity_and_still_serves_the_deployment_defaults(case: ReadFailureCase) -> None:
    resolver = InstanceIdentityResolver(
        repository=FailingPreferenceRepository(error=case.error),
        defaults=InstanceIdentityAPI(label="staging", color=InstanceColor.AMBER),
    )

    response = await get_config(instance_resolver=resolver)

    assert (response.instance, response.instance_defaults) == (
        InstanceIdentityAPI(label=None, color=None),
        InstanceIdentityAPI(label="staging", color=InstanceColor.AMBER),
    )


def test_the_docs_heading_index_is_read_from_disk_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.SETTINGS.main, "docs_index_path", get_fixtures_dir() / "docs" / "search-index.json")
    search_docs = SearchDocs()

    first_index = search_docs.heading_index
    monkeypatch.setattr(config.SETTINGS.main, "docs_index_path", get_fixtures_dir() / "docs" / "no-index.json")
    second_index = search_docs.heading_index

    assert second_index is first_index
