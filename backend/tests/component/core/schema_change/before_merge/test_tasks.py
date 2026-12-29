from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.factory import build_before_merge_result_repository, build_schema_change_history_reader
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.workflows.catalogue import SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE
from tests.component.core.merge.helpers import WIDGET_COLOR, WIDGET_KIND, WIDGET_NAME, components_of_a_merge
from tests.component.core.schema_change.helpers import load_schema_file
from tests.constants import TestKind
from tests.helpers.schema import CAR_SCHEMA
from tests.helpers.schema_load import build_schema_file, store_default_branch_schema, widget_file
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


async def test_calculation_requested_an_hour_ago_completes_with_a_failing_validation(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([WIDGET_NAME, WIDGET_COLOR]))
    branch = await create_branch(db=db, branch_name="require-widget-color")
    schema_file = build_schema_file(CAR_SCHEMA.duplicate())
    schema_file["nodes"].extend(widget_file([WIDGET_NAME, {**WIDGET_COLOR, "optional": False}])["nodes"])
    await load_schema_file(db=db, branch=branch, schema_file=schema_file)
    owner = await create_and_save(db=db, branch=branch, schema=TestKind.PERSON, name="John")
    manufacturer = await create_and_save(db=db, branch=branch, schema=TestKind.MANUFACTURER, name="First")
    car = await create_and_save(
        db=db, branch=branch, schema=TestKind.CAR, name="Coupe", color="Red", owner=owner, manufacturer=manufacturer
    )
    widget = await create_and_save(db=db, branch=default_branch, schema=WIDGET_KIND, name="unpainted")

    # Simulate a worker which missed both schema broadcasts.
    source = registry.schema.get_schema_branch(name=branch.name).duplicate()
    main = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    assert source.get_hash() != main.get_hash()
    registry.schema.set_schema_branch(name=branch.name, schema=main.duplicate())
    registry.schema.set_schema_branch(name=default_branch.name, schema=source.duplicate())
    repository = build_before_merge_result_repository(db=db)
    context = InfrahubContext.init(
        branch=branch, account=AccountSession(account_id="requester", auth_type=AuthType.NONE)
    )
    async with components_of_a_merge(db=db, dependency_provider=dependency_provider):
        impact_id = await repository.start(
            branch=branch.name,
            at=Timestamp().subtract(hours=1),
            user_id=context.account.account_id,
            expected_impact_id=None,
        )
        assert impact_id is not None
        calculate = SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE.load_function()
        await calculate(branch_name=branch.name, impact_id=impact_id, context=context)
        diff = await get_component_registry().get_component(DiffRepository, db=db, branch=branch)
        root = await diff.get_one(diff_branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name))
        (stored_car,) = [node for node in root.nodes if node.identifier.uuid == car.id]
        assert {rel.name for rel in stored_car.relationships} == {"owner", "manufacturer"}

    record = await repository.get(branch=branch.name)
    assert record is not None
    assert (record.uuid, record.status, record.error, record.stage) == (
        impact_id,
        SchemaChangeImpactStatus.DONE,
        None,
        None,
    )
    assert (record.schema_hash, record.default_branch_schema_hash) == (source.get_hash(), main.get_hash())
    history = build_schema_change_history_reader(db=db)
    steps = await history.list_impact_steps(impact_ids=[impact_id], limit=2, offset=0)
    (step,) = steps[impact_id].steps
    assert step.status is SchemaChangeStepStatus.WOULD_FAIL
    pages = await history.list_validations(step_ids=[step.uuid], limit=2, offset=0)
    (item,) = pages[step.uuid].validations
    validation = item.validation
    assert (validation.schema_kind, validation.field_name, validation.result) == (
        WIDGET_KIND,
        "color",
        SchemaChangeValidationResult.FAILED,
    )
    nodes = await history.get_failing_nodes(validation_ids=[validation.uuid])
    assert (nodes[validation.uuid].total, nodes[validation.uuid].node_ids) == (1, (widget.id,))
