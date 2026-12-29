from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaOperationSection
from infrahub.exceptions import MergeRefusedError
from tests.unit.core.rebase.upgrade_change_cases import (
    ADD_SIZE,
    RENAME_FINISH_TO_COATING,
    change_element,
    state_element,
)
from tests.unit.core.rebase.upgrade_changes import (
    BASE_SCHEMA_FILE,
    BRANCHED_FROM,
    DEVICE,
    FEATURE,
    MAIN,
    REBASED_AT,
    RECORDS_GRAPH_VERSION,
    TEXT,
    UPGRADED_AT,
    WITHOUT_PROFILE,
    branch_state,
    build_base_schema,
    build_changes_reader,
    feature_branch,
    plan_rebase,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.merge.schema_plan_builder import SchemaChangesOfBothBranches
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
    from infrahub.core.timestamp import Timestamp
    from tests.unit.core.rebase.upgrade_changes import BranchState, Load

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
OLDER_GRAPH_VERSION = RECORDS_GRAPH_VERSION - 1
FIRST_LOAD_AT = BRANCHED_FROM.add(hours=1)
SECOND_LOAD_AT = BRANCHED_FROM.add(hours=2)
FIRST_STORED_LOAD_AT = UPGRADED_AT.add(hours=1)

(RENAME_FINISH,) = RENAME_FINISH_TO_COATING.loads
(ADD_SIZE_LOAD,) = ADD_SIZE.loads
ADD_EXTRA = state_element(ATTRIBUTES, "extra", TEXT)
LABEL_EXTRA = change_element(ATTRIBUTES, "extra", label="Extra note")
LABEL_STATUS = change_element(ATTRIBUTES, "status", label="State")
MAKE_COLOR_BRANCH_AGNOSTIC = change_element(ATTRIBUTES, "color", branch="agnostic")

RENAMED_FINISH = "element_property TestingDevice.finish.name"
ADDED_SIZE = "element_add TestingDevice.size"
ADDED_EXTRA = "element_add TestingDevice.extra"
LABELLED_EXTRA = "element_property TestingDevice.extra.label"
LABELLED_STATUS = "element_property TestingDevice.status.label"
COLOR_BRANCH_SUPPORT = "element_property TestingDevice.color.branch"


@dataclass(frozen=True)
class ReadSchemaChange:
    """What a test compares of a schema change that the reader returns."""

    source: SchemaChangeSource
    version: int | None
    applied_at: Timestamp
    operations: list[str]


@pytest.fixture(scope="module")
def base_schema() -> SchemaBranch:
    return build_base_schema()


def _describe(operations: Sequence[SchemaOperation]) -> list[str]:
    return [
        ".".join(
            part
            for part in (
                f"{operation.operation_type.value} {operation.kind}",
                operation.element_name,
                operation.property_name,
            )
            if part
        )
        for operation in operations
    ]


def _summarize(schema_changes: Sequence[StoredSchemaChange]) -> list[ReadSchemaChange]:
    return [
        ReadSchemaChange(
            source=schema_change.source,
            version=schema_change.version,
            applied_at=schema_change.applied_at,
            operations=_describe(schema_change.operations),
        )
        for schema_change in schema_changes
    ]


async def _read(
    *,
    default_branch: BranchState,
    branch: BranchState,
    stored_from: Timestamp = UPGRADED_AT,
    graph_version: int | None = OLDER_GRAPH_VERSION,
    branched_from: Timestamp = BRANCHED_FROM,
) -> SchemaChangesOfBothBranches:
    reader = build_changes_reader(states={MAIN: default_branch, FEATURE: branch}, stored_from=stored_from)
    return await reader.read(
        branch=feature_branch(graph_version=graph_version, branched_from=branched_from),
        default_branch=Branch(name=MAIN),
        at=REBASED_AT,
    )


async def test_changes_from_before_the_upgrade_are_built_for_both_branches_and_come_before_the_stored_ones(
    base_schema: SchemaBranch,
) -> None:
    default_branch = (
        branch_state(name=MAIN, schema=base_schema)
        .load(ADD_SIZE_LOAD, at=FIRST_LOAD_AT)
        .load(RENAME_FINISH, at=SECOND_LOAD_AT)
        .load(MAKE_COLOR_BRANCH_AGNOSTIC, at=UPGRADED_AT, source=SchemaChangeSource.CORE_SCHEMA_UPDATE)
    )
    branch = (
        branch_state(name=FEATURE, schema=base_schema)
        .load(ADD_EXTRA, at=FIRST_LOAD_AT)
        .load(LABEL_EXTRA, at=FIRST_STORED_LOAD_AT)
    )

    read = await _read(default_branch=default_branch, branch=branch)

    just_before_the_upgrade = UPGRADED_AT.subtract(microseconds=1)
    assert _summarize(read.default_branch.schema_changes) == [
        ReadSchemaChange(SchemaChangeSource.UPGRADE, None, just_before_the_upgrade, [RENAMED_FINISH]),
        ReadSchemaChange(SchemaChangeSource.UPGRADE, None, just_before_the_upgrade, [ADDED_SIZE]),
        ReadSchemaChange(SchemaChangeSource.CORE_SCHEMA_UPDATE, 3, UPGRADED_AT, [COLOR_BRANCH_SUPPORT]),
    ]
    assert _summarize(read.branch.schema_changes) == [
        ReadSchemaChange(
            SchemaChangeSource.UPGRADE, None, FIRST_STORED_LOAD_AT.subtract(microseconds=1), [ADDED_EXTRA]
        ),
        ReadSchemaChange(SchemaChangeSource.USER, 2, FIRST_STORED_LOAD_AT, [LABELLED_EXTRA]),
    ]
    assert read.default_branch.highest_version == 3
    assert read.branch.highest_version == 2
    assert read.ancestor_schema is default_branch.schema_at(BRANCHED_FROM)


@pytest.mark.parametrize("graph_version", [OLDER_GRAPH_VERSION, None])
async def test_changes_of_a_branch_without_a_stored_one_are_built_up_to_the_time_of_the_rebase(
    base_schema: SchemaBranch, graph_version: int | None
) -> None:
    branch = (
        branch_state(name=FEATURE, schema=base_schema)
        .load(ADD_EXTRA, at=FIRST_LOAD_AT)
        .load(LABEL_STATUS, at=SECOND_LOAD_AT)
    )

    read = await _read(
        default_branch=branch_state(name=MAIN, schema=base_schema), branch=branch, graph_version=graph_version
    )

    assert _summarize(read.branch.schema_changes) == [
        ReadSchemaChange(SchemaChangeSource.UPGRADE, None, REBASED_AT, [LABELLED_STATUS, ADDED_EXTRA])
    ]
    assert read.default_branch.schema_changes == ()


@dataclass(frozen=True)
class NothingBuiltCase:
    name: str
    graph_version: int
    branched_from: Timestamp


NOTHING_BUILT_CASES = [
    NothingBuiltCase(
        name="branch_with_the_graph_version_of_the_records",
        graph_version=RECORDS_GRAPH_VERSION,
        branched_from=BRANCHED_FROM,
    ),
    NothingBuiltCase(
        name="branch_whose_first_stored_change_was_applied_when_it_was_last_rebased",
        graph_version=OLDER_GRAPH_VERSION,
        branched_from=FIRST_LOAD_AT,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in NOTHING_BUILT_CASES])
async def test_only_the_stored_changes_are_returned_for_a_branch_that_stored_each_one(
    base_schema: SchemaBranch, test_case: NothingBuiltCase
) -> None:
    default_branch = branch_state(name=MAIN, schema=base_schema).load(ADD_SIZE_LOAD, at=BRANCHED_FROM.add(minutes=30))
    branch = (
        branch_state(name=FEATURE, schema=base_schema)
        .load(ADD_EXTRA, at=FIRST_LOAD_AT)
        .load(LABEL_EXTRA, at=FIRST_STORED_LOAD_AT)
    )

    read = await _read(
        default_branch=default_branch,
        branch=branch,
        stored_from=BRANCHED_FROM,
        graph_version=test_case.graph_version,
        branched_from=test_case.branched_from,
    )

    assert read.branch.schema_changes == branch.schema_changes
    assert read.default_branch.schema_changes == tuple(
        schema_change
        for schema_change in default_branch.schema_changes
        if schema_change.applied_at > test_case.branched_from
    )


@dataclass(frozen=True)
class UnacceptedSchemaCase:
    name: str
    branch_name: str
    at: Timestamp
    reason: str


NEW_BRANCH_ADVICE = "again on a new branch, which starts with the current schema of the default branch."
UNACCEPTED_SCHEMA_CASES = [
    UnacceptedSchemaCase(
        name="schema_that_both_branches_started_from",
        branch_name=MAIN,
        at=BRANCHED_FROM,
        reason="This version of Infrahub does not accept the schema that the branch 'main' had",
    ),
    UnacceptedSchemaCase(
        name="schema_of_the_default_branch_before_the_core_schema_update",
        branch_name=MAIN,
        at=UPGRADED_AT.subtract(microseconds=1),
        reason="Infrahub did not store the schema changes that the branch 'main' made before the upgrade",
    ),
    UnacceptedSchemaCase(
        name="schema_of_the_branch_before_its_first_stored_load",
        branch_name=FEATURE,
        at=FIRST_STORED_LOAD_AT.subtract(microseconds=1),
        reason=f"Infrahub did not store the schema changes that the branch '{FEATURE}' made before the upgrade",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in UNACCEPTED_SCHEMA_CASES])
async def test_schema_that_this_version_does_not_accept_refuses_the_rebase_with_the_error_and_an_advice(
    base_schema: SchemaBranch, test_case: UnacceptedSchemaCase
) -> None:
    states = {
        MAIN: branch_state(name=MAIN, schema=base_schema).load(
            MAKE_COLOR_BRANCH_AGNOSTIC, at=UPGRADED_AT, source=SchemaChangeSource.CORE_SCHEMA_UPDATE
        ),
        FEATURE: branch_state(name=FEATURE, schema=base_schema)
        .load(ADD_EXTRA, at=FIRST_LOAD_AT)
        .load(LABEL_EXTRA, at=FIRST_STORED_LOAD_AT),
    }
    error = ValueError("TestingDevice.order_by: 'missing' is not a valid path")
    reader = build_changes_reader(
        states=states, stored_from=UPGRADED_AT, unaccepted={(test_case.branch_name, test_case.at): error}
    )

    with pytest.raises(MergeRefusedError) as raised:
        await reader.read(
            branch=feature_branch(graph_version=OLDER_GRAPH_VERSION), default_branch=Branch(name=MAIN), at=REBASED_AT
        )

    assert raised.value.message.startswith(test_case.reason)
    assert str(error) in raised.value.message
    assert raised.value.message.endswith(NEW_BRANCH_ADVICE)


SUMMARY: dict[str, Any] = {"name": "summary", "kind": "Text", "read_only": True, "optional": False}


def _computed_from(template: str) -> dict[str, Any]:
    return {**SUMMARY, "computed_attribute": {"kind": "Jinja2", "jinja2_template": template}}


def _base_file_with_device(*, attributes: Sequence[dict[str, Any]] = (), **fields: Any) -> dict[str, Any]:
    """Return the base schema file with these attributes and fields added to the device."""
    schema_file = deepcopy(BASE_SCHEMA_FILE)
    [device] = [node for node in schema_file["nodes"] if node["name"] == "Device"]
    device["attributes"].extend(attributes)
    device.update(fields)
    return schema_file


def _rename_finish_to_coating(*, summary_template: str | None = None, **fields: Any) -> Load:
    """Return a load that renames `finish`, and states these fields of the device and this template of `summary`."""

    def load(schema: SchemaBranch) -> dict[str, Any]:
        device = schema.get(name=DEVICE, duplicate=False)
        attributes: list[dict[str, Any]] = [{"id": device.get_attribute("finish").id, "name": "coating", **TEXT}]
        if summary_template is not None:
            attributes.append({"id": device.get_attribute("summary").id, **_computed_from(summary_template)})
        definition = {"id": device.id, "name": "Device", "namespace": "Testing", **WITHOUT_PROFILE, **fields}
        return {"nodes": [{**definition, "inherit_from": ["TestingAsset"], "attributes": attributes}]}

    return load


@dataclass(frozen=True)
class RenameNamedByTemplateCase:
    name: str
    base_file: dict[str, Any]
    load: Load
    """One load that renames `finish` to `coating` and states the template with the new name."""

    error: str
    """What processing raises for the schema that holds the rename and the template of the start schema."""


RENAME_NAMED_BY_TEMPLATE_CASES = [
    RenameNamedByTemplateCase(
        name="template_of_a_computed_attribute",
        base_file=_base_file_with_device(attributes=[_computed_from("{{ finish__value }}")]),
        load=_rename_finish_to_coating(summary_template="{{ coating__value }}"),
        error="TestingDevice: Attribute 'summary' the 'finish__value' variable is not found within the schema path",
    ),
    RenameNamedByTemplateCase(
        name="template_of_the_display_label",
        base_file=_base_file_with_device(display_label="{{ name__value }} {{ finish__value }}"),
        load=_rename_finish_to_coating(display_label="{{ name__value }} {{ coating__value }}"),
        error="TestingDevice.display_label: finish__value is invalid on schema TestingDevice",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in RENAME_NAMED_BY_TEMPLATE_CASES])
async def test_rename_of_an_attribute_that_a_template_names_refuses_the_rebase_with_an_advice(
    test_case: RenameNamedByTemplateCase,
) -> None:
    base_schema = build_base_schema(schema_file=test_case.base_file)
    branch = branch_state(name=FEATURE, schema=base_schema).load(test_case.load, at=FIRST_LOAD_AT)
    message = (
        f"Infrahub did not store the schema changes that the branch '{FEATURE}' made before the upgrade of Infrahub, "
        f"and cannot calculate them from the schema of the branch. {test_case.error}. Make the branch's changes "
        "again on a new branch, which starts with the current schema of the default branch."
    )

    with pytest.raises(MergeRefusedError, match=f"^{re.escape(message)}$"):
        await _read(default_branch=branch_state(name=MAIN, schema=base_schema), branch=branch)


def _describe_steps(steps: Sequence[PlannedStep]) -> list[tuple[SchemaChangeSource, list[str]]]:
    return [(step.schema_change.source, _describe(step.operations)) for step in steps]


async def test_steps_apply_the_changes_from_before_the_upgrade_then_the_core_schema_update_then_the_stored_ones(
    base_schema: SchemaBranch,
) -> None:
    default_branch = (
        branch_state(name=MAIN, schema=base_schema)
        .load(RENAME_FINISH, at=FIRST_LOAD_AT)
        .load(MAKE_COLOR_BRANCH_AGNOSTIC, at=UPGRADED_AT, source=SchemaChangeSource.CORE_SCHEMA_UPDATE)
        .load(ADD_SIZE_LOAD, at=FIRST_STORED_LOAD_AT)
    )
    branch = (
        branch_state(name=FEATURE, schema=base_schema)
        .load(ADD_EXTRA, at=FIRST_LOAD_AT)
        .load(LABEL_EXTRA, at=FIRST_STORED_LOAD_AT)
    )

    merge_plan = await plan_rebase(
        default_branch=default_branch, branch=branch, stored_from=UPGRADED_AT, graph_version=OLDER_GRAPH_VERSION
    )

    plan = merge_plan.plan
    assert plan.refusals == []
    assert _describe_steps(plan.default_on_branch) == [
        (SchemaChangeSource.UPGRADE, [RENAMED_FINISH]),
        (SchemaChangeSource.CORE_SCHEMA_UPDATE, [COLOR_BRANCH_SUPPORT]),
        (SchemaChangeSource.USER, [ADDED_SIZE]),
    ]
    assert _describe_steps(plan.branch_on_default) == [
        (SchemaChangeSource.UPGRADE, [ADDED_EXTRA]),
        (SchemaChangeSource.USER, [LABELLED_EXTRA]),
    ]
    assert {attribute.name for attribute in plan.final_schema.get_node(name=DEVICE).attributes} == {
        "name",
        "color",
        "coating",
        "status",
        "serial",
        "size",
        "extra",
    }


@dataclass(frozen=True)
class RefusedStepCase:
    name: str
    default_branch_source: SchemaChangeSource
    branch_source: SchemaChangeSource
    """The list of steps that holds the rename of each branch: `upgrade` for a load made before the upgrade."""


REFUSED_STEP_CASES = [
    RefusedStepCase(
        name="change_of_the_default_branch_from_before_the_upgrade",
        default_branch_source=SchemaChangeSource.UPGRADE,
        branch_source=SchemaChangeSource.USER,
    ),
    RefusedStepCase(
        name="core_schema_update",
        default_branch_source=SchemaChangeSource.CORE_SCHEMA_UPDATE,
        branch_source=SchemaChangeSource.USER,
    ),
    RefusedStepCase(
        name="stored_change_of_the_default_branch",
        default_branch_source=SchemaChangeSource.USER,
        branch_source=SchemaChangeSource.USER,
    ),
    RefusedStepCase(
        name="change_of_the_branch_from_before_the_upgrade",
        default_branch_source=SchemaChangeSource.USER,
        branch_source=SchemaChangeSource.UPGRADE,
    ),
]
RENAME_STATUS_REFUSAL = (
    "Both branches renamed the attribute 'status' of 'TestingDevice': the branch to 'phase', the default branch to "
    "'state'. Make the branch's changes again on a new branch without the rename."
)


def _load_each_source(state: BranchState, *, loads: dict[SchemaChangeSource, Load]) -> BranchState:
    """Load a file before the upgrade, one for the core schema update and one after it, as far as they are given."""
    times = {
        SchemaChangeSource.UPGRADE: FIRST_LOAD_AT,
        SchemaChangeSource.CORE_SCHEMA_UPDATE: UPGRADED_AT,
        SchemaChangeSource.USER: FIRST_STORED_LOAD_AT,
    }
    for source, at in times.items():
        if source in loads:
            state = state.load(loads[source], at=at, source=source)
    return state


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_STEP_CASES])
async def test_step_that_cannot_be_applied_is_refused_in_the_list_that_holds_it(
    base_schema: SchemaBranch, test_case: RefusedStepCase
) -> None:
    """Every list of steps holds a change, and one step of each branch renames the same attribute to another name."""
    default_branch = _load_each_source(
        branch_state(name=MAIN, schema=base_schema),
        loads={
            SchemaChangeSource.UPGRADE: RENAME_FINISH,
            SchemaChangeSource.CORE_SCHEMA_UPDATE: MAKE_COLOR_BRANCH_AGNOSTIC,
            SchemaChangeSource.USER: ADD_SIZE_LOAD,
            test_case.default_branch_source: change_element(ATTRIBUTES, "status", name="state"),
        },
    )
    branch = _load_each_source(
        branch_state(name=FEATURE, schema=base_schema),
        loads={
            SchemaChangeSource.UPGRADE: ADD_EXTRA,
            SchemaChangeSource.USER: state_element(ATTRIBUTES, "late", TEXT),
            test_case.branch_source: change_element(ATTRIBUTES, "status", name="phase"),
        },
    )

    merge_plan = await plan_rebase(
        default_branch=default_branch, branch=branch, stored_from=UPGRADED_AT, graph_version=OLDER_GRAPH_VERSION
    )

    plan = merge_plan.plan
    assert [(step.schema_change.source, step.refusal) for step in plan.default_on_branch if step.refusal] == [
        (test_case.default_branch_source, RENAME_STATUS_REFUSAL)
    ]
    assert [(step.schema_change.source, step.refusal) for step in plan.branch_on_default if step.refusal] == [
        (test_case.branch_source, RENAME_STATUS_REFUSAL)
    ]
    assert len(plan.default_on_branch) == 3
    assert len(plan.branch_on_default) == 2
