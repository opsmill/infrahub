from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.factory import (
    build_before_merge_out_of_date_reader,
    build_before_merge_result_repository,
)
from infrahub.database.validation import verify_graph
from tests.component.core.merge.helpers import WIDGET_KIND, WIDGET_NAME, calculate_before_merge, components_of_a_merge
from tests.component.core.schema_change.helpers import STAGING_USER_ID, load_schema_file
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.schema_load import store_default_branch_schema, widget_file
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.out_of_date_reader import BeforeMergeOutOfDateReader
    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.database import InfrahubDatabase


class TestBeforeMergeOutOfDateReader:
    @pytest.fixture(scope="class")
    async def branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        main = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=main)
        await load_schema_file(db=db, branch=main, schema_file=widget_file([WIDGET_NAME]))
        return await create_branch(db=db, branch_name="widget-label")

    @pytest.fixture(scope="class")
    def reader(self, db: InfrahubDatabase, default_branch_scope_class: Branch) -> BeforeMergeOutOfDateReader:
        return build_before_merge_out_of_date_reader(db=db, default_branch_name=default_branch_scope_class.name)

    @pytest.fixture(scope="class")
    async def impact(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        default_branch_scope_class: Branch,
        dependency_provider_scope_class: Provider,
        reader: BeforeMergeOutOfDateReader,
    ) -> SchemaChangeImpact:
        async with components_of_a_merge(db=db, dependency_provider=dependency_provider_scope_class):
            _, stored = await calculate_before_merge(
                db=db,
                branch=await Branch.get_by_name(db=db, name=branch.name),
                default_branch=default_branch_scope_class,
                user_id=STAGING_USER_ID,
            )
        assert await reader.read(impact=stored) is False
        return stored

    async def test_data_change_keeps_the_result_current(
        self, db: InfrahubDatabase, branch: Branch, reader: BeforeMergeOutOfDateReader, impact: SchemaChangeImpact
    ) -> None:
        await create_and_save(db=db, branch=branch, schema=WIDGET_KIND, name="gear")
        assert await reader.read(impact=impact) is False

    async def test_rebase_leaves_the_same_completed_result(
        self, db: InfrahubDatabase, branch: Branch, reader: BeforeMergeOutOfDateReader, impact: SchemaChangeImpact
    ) -> None:
        current = await Branch.get_by_name(db=db, name=branch.name)
        await rebase_branch_graph(db=db, branch=current)
        assert await reader.read(impact=impact) is True
        assert await build_before_merge_result_repository(db=db).get(branch=branch.name) == impact
        await verify_graph(db=db)
