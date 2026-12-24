from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.diff.parent_node_adder import DiffParentNodeAdder
from infrahub.core.diff.repository.deserializer import EnrichedDiffDeserializer
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.merge.cleared_value_resolver import ClearedValueResolver
from infrahub.core.merge.schema_analyzer import MergeSchemaAnalyzer
from infrahub.core.path import SchemaPath
from infrahub.core.rebase.combined_schema import CombinedSchemaRebaser
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.validators.constraint_merge import build_constraint_info_merger
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from tests.adapters.lock import LockTimeline, RecordingLockRegistry
from tests.unit.core.schema_change.replay.helpers import RecordingMigrationValidator

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "device-serials"
DEFAULT_BRANCH_NAME = "main"


def build_schema_rebaser(*, db: InfrahubDatabase) -> CombinedSchemaRebaser:
    """Build a schema rebaser for a test that makes it send no query to the database."""
    log = logging.getLogger("tests.rebase")
    branch = Branch(name=BRANCH_NAME)
    schema_manager = SchemaManager()
    diff_repository = DiffRepository(db=db, deserializer=EnrichedDiffDeserializer(parent_adder=DiffParentNodeAdder()))
    return CombinedSchemaRebaser(
        db=db,
        branch=branch,
        diff_repository=diff_repository,
        schema_analyzer=MergeSchemaAnalyzer(
            db=db,
            source_branch=branch,
            destination_branch=Branch(name=DEFAULT_BRANCH_NAME, is_default=True),
            diff_repository=diff_repository,
            schema_manager=schema_manager,
            cleared_value_resolver=ClearedValueResolver(),
        ),
        schema_manager=schema_manager,
        schema_update_coordinator=SchemaUpdateCoordinator(
            db=db,
            schema_manager=schema_manager,
            rollbacker=GraphRollbacker(db=db),
            migration_runner=SchemaUpdateMigrationRunner(
                executor=MigrationExecutor.DIRECT, record_store=build_schema_change_repository(db=db)
            ),
            logger=log,
        ),
        constraint_merger=build_constraint_info_merger(),
        migration_validator=RecordingMigrationValidator(),
        lock_registry=RecordingLockRegistry(timeline=LockTimeline()),
        log=log,
    )


def test_rebase_constraint_error_messages_name_the_constraint_of_each_error_without_its_text_and_the_node_of_each_violation(
    unconnected_db: InfrahubDatabase,
) -> None:
    schema_rebaser = build_schema_rebaser(db=unconnected_db)
    responses = [
        SchemaValidatorPathResponseData(
            constraint_name="attribute.regex.update",
            schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name"),
            error="The checker could not read the nodes",
        ),
        SchemaValidatorPathResponseData(
            constraint_name="attribute.optional.update",
            schema_path=SchemaPath(
                path_type=SchemaPathType.ATTRIBUTE,
                schema_kind="TestCar",
                field_name="color",
                property_name="optional",
            ),
            violations=[
                SchemaViolation(
                    node_id=node_id,
                    node_kind="TestCar",
                    display_label=node_id,
                    full_display_label=node_id,
                    message="The attribute color has no value",
                )
                for node_id in ("car-1", "car-2")
            ],
        ),
        SchemaValidatorPathResponseData(
            constraint_name="attribute.unique.update",
            schema_path=SchemaPath(
                path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="name", property_name="unique"
            ),
        ),
    ]

    assert schema_rebaser._rebase_constraint_error_messages(responses=responses) == [
        "Error validating attribute.regex.update on TestPerson",
        "The attribute color has no value for constraint attribute.optional.update color optional and node car-1 TestCar",
        "The attribute color has no value for constraint attribute.optional.update color optional and node car-2 TestCar",
    ]
