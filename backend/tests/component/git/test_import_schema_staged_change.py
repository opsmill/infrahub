from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.core.branch import Branch
from infrahub.core.schema_change.factory import (
    build_schema_change_impact_repository,
    build_schema_change_repository,
)
from infrahub.core.schema_change.staging.impact_builder import ImpactCalculationFacts
from infrahub.core.timestamp import Timestamp
from tests.component.core.schema_change.helpers import build_built_impact
from tests.helpers.repository_sync import connect_repository_with_branch, run_sync_flow
from tests.helpers.schema_change import build_seeded_operations
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase

TRUNK = "main"
NBR_OPERATIONS = 3
STAGING_ACCOUNT_ID = "4f2c6a1e-3b7d-4c8e-9a1f-5d6e7f8a9b0c"
WIDGET_SCHEMA = (
    'version: "1.0"\n'
    "nodes:\n"
    "  - name: Widget\n"
    "    namespace: Testing\n"
    "    attributes:\n"
    "      - name: name\n"
    "        kind: Text\n"
)
OUT_OF_DATE_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) { edges { node { id impact { out_of_date } } } }
}
"""


async def read_out_of_date(*, client: InfrahubClient, branch_name: str) -> list[tuple[str, bool | None]]:
    """Return the ID of each staged schema change of a branch, with whether its impact is out of date."""
    result = await client.execute_graphql(query=OUT_OF_DATE_QUERY, branch_name=branch_name)
    return [
        (edge["node"]["id"], edge["node"]["impact"]["out_of_date"]) for edge in result["InfrahubSchemaChange"]["edges"]
    ]


class TestImportSchemaOnBranchWithStagedSchemaChange(TestInfrahubApp):
    @pytest.fixture(autouse=True)
    def no_import_sync_filter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Every remote branch is a candidate for import, whatever the environment configures."""
        monkeypatch.setattr(config.SETTINGS.git, "import_sync_branch_names", [])

    async def test_sync_loads_the_schema_files_the_change_stays_staged_and_its_impact_is_out_of_date(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        initialize_registry: None,
        tmp_path: Path,
        git_repos_dir: Path,
    ) -> None:
        name = "staged-change-repo"
        branch_name = "staged-change"
        remote, node = await connect_repository_with_branch(
            db=db, directory=tmp_path / name, name=name, trunk=TRUNK, branch_name=branch_name
        )
        schema_change_repository = build_schema_change_repository(db=db)
        operations = build_seeded_operations(nbr_operations=NBR_OPERATIONS)
        staged = await schema_change_repository.stage_schema_change(
            branch=branch_name, operations=operations, at=Timestamp(), user_id=STAGING_ACCOUNT_ID
        )
        assert staged is not None
        branch = await Branch.get_by_name(db=db, name=branch_name)
        assert await build_schema_change_impact_repository(db=db).complete_impact(
            impact_id=staged.impact_id,
            built=build_built_impact(
                schema_change_id=staged.schema_change_id, operations=operations, failing_node_ids=[]
            ),
            facts=ImpactCalculationFacts(
                calculated_at=Timestamp(),
                branched_from=Timestamp(branch.get_branched_from()),
                schema_hash=branch.active_schema_hash.main,
            ),
            invalid_operations=(),
            schema_error=None,
        )
        assert await read_out_of_date(client=client, branch_name=branch_name) == [(staged.schema_change_id, False)]
        remote.commit(
            branch_name=branch_name, files={".infrahub.yml": "schemas:\n  - schema.yml\n", "schema.yml": WIDGET_SCHEMA}
        )

        state = await run_sync_flow(client=client, repository_id=node.id, name=name, location=str(remote.directory))

        assert state.is_completed()
        widget = await client.schema.get(kind="TestingWidget", branch=branch_name, refresh=True)
        assert widget.get_attribute(name="name").kind == "Text"
        still_staged = await schema_change_repository.get_staged_schema_change(branch=branch_name)
        assert still_staged is not None
        assert str(still_staged.schema_change.uuid) == staged.schema_change_id
        assert await read_out_of_date(client=client, branch_name=branch_name) == [(staged.schema_change_id, True)]
