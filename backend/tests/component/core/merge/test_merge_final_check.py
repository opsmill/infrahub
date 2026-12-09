"""The final check of a merge, which validates the schema of the default branch after the last step on every node."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from fast_depends import dependency_provider as provider

from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import (
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.exceptions import MergeFailedError
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import kind_definition, schema_file, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import (
    FinalValidation,
    MergeMigrationCount,
    merge_with_the_components_of_a_merge,
    read_final_validations,
    read_merge_migration_counts,
)

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

USER_ID = "merge-user"
DEVICE = "TestingDevice"
MODULE = "TestingModule"
RENAME_BRANCH = "serial-unique-renamed"
MODULES_BRANCH = "modules-created"

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
SERIAL: dict[str, Any] = {"name": "serial", "kind": "Text", "optional": True}
ASSET_TAG: dict[str, Any] = {"name": "asset_tag", "kind": "Text", "optional": True, "default_value": "unassigned"}


@dataclass(frozen=True)
class FailedFinalChecks:
    errors: dict[str, str]
    """The message of the error that the merge of each branch raised, by the name of the branch."""

    node_ids: dict[str, str]
    """The ID of each node that a scenario created, by its name."""


async def _failed_merge_message(
    db: InfrahubDatabase, branch: Branch, default_branch: Branch, dependency_provider: Provider
) -> str:
    with pytest.raises(MergeFailedError) as raised:
        await merge_with_the_components_of_a_merge(
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )
    return raised.value.message


async def _fail_a_unique_attribute_that_the_branch_renamed(
    db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider
) -> tuple[str, dict[str, str]]:
    """The branch makes `serial` unique, then renames it to `serial_number`, and each branch creates a node with the same value."""
    branch = await create_branch(branch_name=RENAME_BRANCH, db=db)
    unique_serial = {**SERIAL, "unique": True}
    await load_schema_file(
        db=db, branch=branch, schema_file=schema_file(kind_definition("Device", attributes=[NAME, unique_serial]))
    )
    serial_id = (
        registry.schema.get_schema_branch(name=branch.name)
        .get(name=DEVICE, duplicate=False)
        .get_attribute(name="serial")
        .get_id()
    )
    serial_number = {**unique_serial, "id": serial_id, "name": "serial_number"}
    await load_schema_file(
        db=db, branch=branch, schema_file=schema_file(kind_definition("Device", attributes=[NAME, serial_number]))
    )
    on_branch = await create_and_save(db=db, branch=branch, schema=DEVICE, name="b1", serial_number="SN-9")
    on_default_branch = await create_and_save(db=db, branch=default_branch, schema=DEVICE, name="d5", serial="SN-9")
    message = await _failed_merge_message(
        db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider
    )
    return message, {"b1": on_branch.id, "d5": on_default_branch.id}


async def _fail_a_unique_default_value_that_the_default_branch_added(
    db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider
) -> tuple[str, dict[str, str]]:
    """The branch creates two modules, then the default branch adds `asset_tag` with a default value and makes it unique."""
    branch = await create_branch(branch_name=MODULES_BRANCH, db=db)
    modules = {
        name: (await create_and_save(db=db, branch=branch, schema=MODULE, name=name)).id for name in ("m1", "m2")
    }
    await load_schema_file(
        db=db, branch=default_branch, schema_file=schema_file(kind_definition("Module", attributes=[NAME, ASSET_TAG]))
    )
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=schema_file(kind_definition("Module", attributes=[NAME, {**ASSET_TAG, "unique": True}])),
    )
    message = await _failed_merge_message(
        db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider
    )
    return message, modules


class TestMergeWhoseFinalCheckFails:
    """Each scenario creates a branch of its own from the default branch, and its merge is rolled back.

    The device `d1` exists on the default branch before the first branch.
    """

    @pytest.fixture(scope="class")
    def dependency_provider(self) -> Provider:
        return provider

    @pytest.fixture(scope="class")
    async def failed_final_checks(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider: Provider,
    ) -> FailedFinalChecks:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(
                kind_definition("Device", attributes=[NAME, SERIAL]), kind_definition("Module", attributes=[NAME])
            ),
        )
        await create_and_save(db=db, branch=default_branch, schema=DEVICE, name="d1", serial="SN-1")

        rename_error, device_ids = await _fail_a_unique_attribute_that_the_branch_renamed(
            db=db, default_branch=default_branch, dependency_provider=dependency_provider
        )
        modules_error, module_ids = await _fail_a_unique_default_value_that_the_default_branch_added(
            db=db, default_branch=default_branch, dependency_provider=dependency_provider
        )
        return FailedFinalChecks(
            errors={RENAME_BRANCH: rename_error, MODULES_BRANCH: modules_error},
            node_ids={**device_ids, **module_ids},
        )

    async def test_unique_attribute_that_the_branch_renamed_passes_each_step_and_fails_the_final_check(
        self, db: InfrahubDatabase, failed_final_checks: FailedFinalChecks
    ) -> None:
        application = await build_merge_application_repository(db=db).get_latest_merge_application(
            source_branch=RENAME_BRANCH
        )
        assert application is not None

        assert failed_final_checks.errors[RENAME_BRANCH] == (
            "Failed to merge branch 'serial-unique-renamed': the final check failed. The validation "
            "attribute.unique.update of the attribute 'serial_number' of 'TestingDevice' failed for 2 nodes. The "
            "validation node.uniqueness_constraints.update of the kind 'TestingDevice' failed for 2 nodes. The merge "
            "was rolled back and the default branch is unchanged. Fix the cause and merge again."
        )
        assert [(step.direction, step.status) for step in application.steps] == [
            (SchemaChangeStepDirection.BRANCH_ON_DEFAULT, SchemaChangeStepStatus.ROLLED_BACK),
            (SchemaChangeStepDirection.BRANCH_ON_DEFAULT, SchemaChangeStepStatus.ROLLED_BACK),
        ]

    async def test_final_check_validates_the_unique_attribute_under_its_new_name_on_a_node_of_each_branch(
        self, db: InfrahubDatabase, failed_final_checks: FailedFinalChecks
    ) -> None:
        node_ids = failed_final_checks.node_ids
        failing_node_ids = tuple(sorted((node_ids["b1"], node_ids["d5"])))

        assert await read_final_validations(db=db, branch_name=RENAME_BRANCH) == [
            FinalValidation(
                constraint_name="attribute.name.update",
                path="schema/TestingDevice/serial_number/name",
                result=SchemaChangeValidationResult.PASSED,
            ),
            FinalValidation(
                constraint_name="attribute.unique.update",
                path="schema/TestingDevice/serial_number/unique",
                result=SchemaChangeValidationResult.FAILED,
                failing_node_ids=failing_node_ids,
            ),
            FinalValidation(
                constraint_name="node.uniqueness_constraints.update",
                path="schema/TestingDevice/uniqueness_constraints",
                result=SchemaChangeValidationResult.FAILED,
                failing_node_ids=failing_node_ids,
            ),
        ]

    async def test_step_of_the_default_branch_gives_the_default_value_to_the_two_modules_that_the_branch_created(
        self, db: InfrahubDatabase, failed_final_checks: FailedFinalChecks
    ) -> None:
        assert failed_final_checks.errors[MODULES_BRANCH] == (
            "Failed to merge branch 'modules-created': the final check failed. The validation "
            "node.uniqueness_constraints.update of the kind 'TestingModule' failed for 2 nodes. The merge was rolled "
            "back and the default branch is unchanged. Fix the cause and merge again."
        )
        assert await read_merge_migration_counts(db=db, branch_name=MODULES_BRANCH) == [
            MergeMigrationCount(
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH, "node.attribute.add", "schema/TestingModule/asset_tag", 2
            ),
            MergeMigrationCount(
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                "attribute.unique.update",
                "schema/TestingModule/asset_tag/unique",
                0,
            ),
            MergeMigrationCount(
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                "node.uniqueness_constraints.update",
                "schema/TestingModule/uniqueness_constraints",
                0,
            ),
        ]

    async def test_final_check_fails_on_the_two_modules_that_the_branch_created(
        self, db: InfrahubDatabase, failed_final_checks: FailedFinalChecks
    ) -> None:
        node_ids = failed_final_checks.node_ids

        assert await read_final_validations(db=db, branch_name=MODULES_BRANCH) == [
            FinalValidation(
                constraint_name="node.attribute.add",
                path="schema/TestingModule/asset_tag",
                result=SchemaChangeValidationResult.PASSED,
            ),
            FinalValidation(
                constraint_name="node.uniqueness_constraints.update",
                path="schema/TestingModule/uniqueness_constraints",
                result=SchemaChangeValidationResult.FAILED,
                failing_node_ids=tuple(sorted((node_ids["m1"], node_ids["m2"]))),
            ),
        ]
