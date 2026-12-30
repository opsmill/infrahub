"""A staging request and the check for data changes read the stored schema when the registry holds an older one."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub import lock
from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.core.initialization import create_branch
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.impact.branch_schema_reader import BranchSchemaReader
from infrahub.core.schema_change.staging.candidate_reader import StoredBranchStagingCandidateReader
from infrahub.core.schema_change.staging.data_change_checker import StagedDataChangeChecker
from infrahub.core.timestamp import Timestamp
from infrahub.tasks.registry import WorkerBranchRegistryReloader
from tests.adapters.cache import MemoryCache
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import NO_FIELD_CLEARS, SCHEMA_FILE_VERSION, store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "widget-gadgets"
GADGET_KIND = "TestingGadget"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
FINISH: dict[str, Any] = {"name": "finish", "kind": "Text", "optional": True}
EDGE_LIMIT_ABOVE_THE_DATA_SET = 1_000


def widget_and_gadget_file() -> dict[str, Any]:
    """Return a schema file that gives the widget kind a finish and adds the gadget kind."""
    gadget = {"name": "Gadget", "namespace": "Testing", "include_in_menu": False, "attributes": [NAME]}
    return {"version": SCHEMA_FILE_VERSION, "nodes": [*widget_file([NAME, COLOR, FINISH])["nodes"], gadget]}


@dataclass(frozen=True)
class OlderRegistry:
    branch: Branch
    older_schema: SchemaBranch
    """The schema of the branch before the stored schema gave the widget a finish and added the gadget kind."""
    older_branch: Branch
    since: Timestamp
    """After the schema of the branch was stored, and before a gadget was created on the branch."""


def build_reader(db: InfrahubDatabase) -> BranchSchemaReader:
    return BranchSchemaReader(
        db=db,
        schema_manager=registry.schema,
        lock_registry=lock.registry,
        registry_reloader=WorkerBranchRegistryReloader(db=db),
    )


class TestReadersOfAnOlderRegistry:
    """Each test puts the older schema back in the registry, because the reader of the test before reloaded it."""

    @pytest.fixture(scope="class")
    async def older_registry(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> OlderRegistry:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_file(db=db, branch=default_branch_scope_class, schema_file=widget_file([NAME, COLOR]))
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)
        older_schema = registry.schema.get_schema_branch(name=branch.name).duplicate()
        older_branch = registry.branch[branch.name].model_copy(deep=True)
        await load_schema_file(db=db, branch=branch, schema_file=widget_and_gadget_file())
        since = Timestamp()
        gadget = await Node.init(db=db, schema=GADGET_KIND, branch=branch)
        await gadget.new(db=db, name="gadget")
        await gadget.save(db=db)
        return OlderRegistry(branch=branch, older_schema=older_schema, older_branch=older_branch, since=since)

    @pytest.fixture
    def registry_of_another_worker(self, older_registry: OlderRegistry) -> None:
        """Another worker loaded the schema of the branch, and this one did not refresh its registry."""
        registry.schema.set_schema_branch(name=BRANCH_NAME, schema=older_registry.older_schema.duplicate())
        registry.branch[BRANCH_NAME] = older_registry.older_branch.model_copy(deep=True)

    async def test_staging_builds_the_candidate_of_the_files_over_the_stored_schema(
        self, db: InfrahubDatabase, registry_of_another_worker: None
    ) -> None:
        reader = StoredBranchStagingCandidateReader(
            db=db,
            candidate_builder=build_schema_candidate_builder(),
            schema_reader=build_reader(db=db),
            branch_status_checker=BranchStatusChecker(
                db=db, merge_write_blocker=MergeWriteBlocker(cache=MemoryCache())
            ),
            default_branch_name=registry.default_branch,
        )

        reading = await reader.build_candidate(
            branch=await reader.read_branch(branch_name=BRANCH_NAME),
            schemas=[SchemaRoot(**widget_and_gadget_file())],
            clears=NO_FIELD_CLEARS,
            file_clears=[NO_FIELD_CLEARS],
        )

        assert reading.candidate.validation.diff.all == []
        assert reading.candidate.operations == []

    async def test_check_reads_the_changes_of_a_kind_that_only_the_stored_schema_holds(
        self, db: InfrahubDatabase, older_registry: OlderRegistry, registry_of_another_worker: None
    ) -> None:
        checker = StagedDataChangeChecker(
            db=db, schema_reader=build_reader(db=db), edge_limit=EDGE_LIMIT_ABOVE_THE_DATA_SET
        )

        assert await checker.has_changed(branch=BRANCH_NAME, kinds=[GADGET_KIND], since=older_registry.since) is True
