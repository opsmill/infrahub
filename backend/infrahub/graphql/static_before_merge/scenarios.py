"""Example before-merge results, picked by a keyword in the name of the branch of the request."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID, uuid5

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.models import SchemaItemCause
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeLeftOutReason,
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.failing_node_filter import FailingNodeOfViewer, FailingNodesOfViewer
from infrahub.core.schema_change.models import (
    SchemaChange,
    SchemaChangeApplication,
    SchemaChangeImpact,
    SchemaChangeMigration,
    SchemaChangeStep,
    SchemaChangeValidationSummary,
    StoredLeftOutOperation,
)
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from infrahub.graphql.static_before_merge.records import StaticSchemaChangeRecords

STATIC_BEFORE_MERGE_TASK_ID = "6f1c2b0e-3714-4a5e-9c1d-0b7e5a2f4c10"

_ID_NAMESPACE = UUID("8d5f0b61-4c3a-4f0e-b7a9-2e6d1c9a3714")
_AUTHOR = "static-example"
_CALCULATED_AT = Timestamp("2026-12-15T09:00:00Z").to_string()
_BRANCHED_FROM = Timestamp("2026-12-14T08:00:00Z").to_string()
_MERGE_AT = Timestamp("2026-12-15T09:30:00Z").to_string()
_DEVICE = "InfraDevice"
_LEGACY_CIRCUIT = "InfraCircuitLegacy"


@dataclass(frozen=True)
class BeforeMergeScenario:
    """One example before-merge result, with the records its fields read."""

    impact: SchemaChangeImpact
    out_of_date: bool
    merge_application: SchemaChangeApplication | None
    records: StaticSchemaChangeRecords
    calculation_running: bool


@dataclass
class _RecordsBuilder:
    branch: str
    steps: dict[str, list[SchemaChangeStep]] = field(default_factory=dict)
    schema_changes: dict[str, SchemaChange] = field(default_factory=dict)
    target_versions: dict[str, int] = field(default_factory=dict)
    migrations: dict[str, list[SchemaChangeMigration]] = field(default_factory=dict)
    validations: dict[str, list[SchemaChangeValidationSummary]] = field(default_factory=dict)
    failing_nodes: dict[str, FailingNodesOfViewer] = field(default_factory=dict)
    migration_causes: dict[str, tuple[SchemaItemCause, ...]] = field(default_factory=dict)
    validation_causes: dict[str, tuple[SchemaItemCause, ...]] = field(default_factory=dict)

    def make_id(self, label: str) -> str:
        return str(uuid5(_ID_NAMESPACE, f"{self.branch}/{label}"))

    def add_step(
        self,
        *,
        parent_id: str,
        label: str,
        status: SchemaChangeStepStatus,
        summary: str,
        version: int,
        target_version: int | None = None,
        left_out: tuple[StoredLeftOutOperation, ...] = (),
        at: str | None = None,
        error: str | None = None,
    ) -> str:
        step_id = self.make_id(label)
        schema_change_id = self.make_id(f"schema-change/{version}")
        siblings = self.steps.setdefault(parent_id, [])
        siblings.append(
            SchemaChangeStep(
                uuid=step_id,
                position=len(siblings),
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                status=status,
                summary=summary,
                source_schema_change_id=schema_change_id,
                left_out_operations=left_out,
                created_at=_CALCULATED_AT,
                updated_at=_CALCULATED_AT,
                at=at,
                error=error,
            )
        )
        self.schema_changes[step_id] = SchemaChange(
            uuid=schema_change_id,
            branch=self.branch,
            status=SchemaChangeStatus.APPLIED,
            source=SchemaChangeSource.USER,
            summary=summary,
            format_version=1,
            created_at=_BRANCHED_FROM,
            created_by=_AUTHOR,
            updated_at=_BRANCHED_FROM,
            updated_by=_AUTHOR,
            version=version,
            applied_at=_BRANCHED_FROM,
        )
        if target_version is not None:
            self.target_versions[step_id] = target_version
        return step_id

    def add_migration(
        self,
        *,
        step_id: str,
        label: str,
        migration_name: str,
        path_type: SchemaPathType,
        schema_kind: str,
        status: SchemaChangeMigrationStatus,
        field_name: str | None = None,
        kind_counts: tuple[MigrationKindCount, ...] = (),
        unknown_reason: SchemaChangeMigrationCountUnknownReason | None = None,
        causes: tuple[SchemaItemCause, ...] = (),
    ) -> None:
        migration_id = self.make_id(label)
        siblings = self.migrations.setdefault(step_id, [])
        siblings.append(
            SchemaChangeMigration(
                uuid=migration_id,
                position=len(siblings),
                migration_name=migration_name,
                path_type=path_type,
                schema_kind=schema_kind,
                status=status,
                created_at=_CALCULATED_AT,
                updated_at=_CALCULATED_AT,
                field_name=field_name,
                kind_counts=kind_counts,
                kind_counts_unknown_reason=unknown_reason,
            )
        )
        self.migration_causes[migration_id] = causes

    def add_validation(
        self,
        *,
        parent_id: str,
        label: str,
        constraint_name: str,
        path_type: SchemaPathType,
        schema_kind: str,
        field_name: str,
        property_name: str,
        result: SchemaChangeValidationResult,
        failing_nodes: FailingNodesOfViewer | None = None,
        error: str | None = None,
        causes: tuple[SchemaItemCause, ...] = (),
    ) -> None:
        validation_id = self.make_id(label)
        siblings = self.validations.setdefault(parent_id, [])
        siblings.append(
            SchemaChangeValidationSummary(
                uuid=validation_id,
                position=len(siblings),
                constraint_name=constraint_name,
                path_type=path_type,
                schema_kind=schema_kind,
                result=result,
                failing_nodes_total=failing_nodes.total if failing_nodes is not None else 0,
                created_at=_CALCULATED_AT,
                field_name=field_name,
                property_name=property_name,
                error=error,
            )
        )
        if failing_nodes is not None:
            self.failing_nodes[validation_id] = failing_nodes
        self.validation_causes[validation_id] = causes

    def build(self) -> StaticSchemaChangeRecords:
        return StaticSchemaChangeRecords(
            steps=self.steps,
            schema_changes=self.schema_changes,
            target_versions=self.target_versions,
            migrations=self.migrations,
            validations=self.validations,
            failing_nodes=self.failing_nodes,
            migration_causes=self.migration_causes,
            validation_causes=self.validation_causes,
        )


def _stated(position: int) -> SchemaItemCause:
    return SchemaItemCause(operation_position=position, cause=SchemaOperationCause.STATED)


def _derived(position: int) -> SchemaItemCause:
    return SchemaItemCause(operation_position=position, cause=SchemaOperationCause.DERIVED)


def _failing_devices(builder: _RecordsBuilder) -> FailingNodesOfViewer:
    nodes = tuple(
        FailingNodeOfViewer(
            id=builder.make_id(f"device/{number}"),
            kind=_DEVICE,
            display_label=None if number == 7 else f"device-{number:02d}",
            detail=None,
        )
        for number in range(1, 13)
    )
    return FailingNodesOfViewer(total=37, nodes=nodes, hidden_count=2)


def _attribute_added(position: int, name: str) -> StoredLeftOutOperation:
    return StoredLeftOutOperation(
        position=position,
        operation=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_ADD,
            kind=_DEVICE,
            section=SchemaOperationSection.ATTRIBUTES,
            element_name=name,
            value={"name": name, "kind": "Text", "optional": True},
        ),
        reason=SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH,
    )


def _element_removed(position: int, section: SchemaOperationSection, name: str) -> StoredLeftOutOperation:
    return StoredLeftOutOperation(
        position=position,
        operation=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_REMOVE,
            kind=_DEVICE,
            section=section,
            element_name=name,
        ),
        reason=SchemaChangeLeftOutReason.REMOVED_ON_DEFAULT_BRANCH,
    )


def _add_serial_step(builder: _RecordsBuilder, parent_id: str, passes: bool) -> None:
    step_id = builder.add_step(
        parent_id=parent_id,
        label="impact/serial",
        status=SchemaChangeStepStatus.PASSES if passes else SchemaChangeStepStatus.WOULD_FAIL,
        summary="Make serial mandatory on InfraDevice",
        version=3,
        target_version=14,
    )
    builder.add_validation(
        parent_id=step_id,
        label="impact/serial/optional",
        constraint_name="attribute.optional.update",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind=_DEVICE,
        field_name="serial",
        property_name="optional",
        result=SchemaChangeValidationResult.PASSED if passes else SchemaChangeValidationResult.FAILED,
        failing_nodes=None if passes else _failing_devices(builder=builder),
        causes=(_stated(0),),
    )


def _add_role_step(builder: _RecordsBuilder, parent_id: str, version: int, target_version: int | None) -> None:
    step_id = builder.add_step(
        parent_id=parent_id,
        label="impact/role",
        status=SchemaChangeStepStatus.PASSES,
        summary="Add role and rename description",
        version=version,
        target_version=target_version,
        left_out=(_attribute_added(position=2, name="asset_tag"),),
    )
    builder.add_migration(
        step_id=step_id,
        label="impact/role/add",
        migration_name="node.attribute.add",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind=_DEVICE,
        field_name="role",
        status=SchemaChangeMigrationStatus.PLANNED,
        kind_counts=(MigrationKindCount(kind=_DEVICE, node_count=120, deleted_count=0),),
        causes=(_stated(0),),
    )
    builder.add_migration(
        step_id=step_id,
        label="impact/role/rename",
        migration_name="attribute.name.update",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind=_DEVICE,
        field_name="notes",
        status=SchemaChangeMigrationStatus.PLANNED,
        unknown_reason=SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED,
        causes=(_derived(1),),
    )
    builder.add_validation(
        parent_id=step_id,
        label="impact/role/optional",
        constraint_name="attribute.optional.update",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind=_DEVICE,
        field_name="role",
        property_name="optional",
        result=SchemaChangeValidationResult.PASSED,
        causes=(_stated(0),),
    )


def _add_legacy_circuit_step(builder: _RecordsBuilder, parent_id: str, passes: bool) -> None:
    step_id = builder.add_step(
        parent_id=parent_id,
        label="impact/legacy-circuit",
        status=SchemaChangeStepStatus.PASSES if passes else SchemaChangeStepStatus.WOULD_FAIL,
        summary="Remove InfraCircuitLegacy",
        version=5,
        target_version=16,
    )
    builder.add_migration(
        step_id=step_id,
        label="impact/legacy-circuit/remove",
        migration_name="node.remove",
        path_type=SchemaPathType.NODE,
        schema_kind=_LEGACY_CIRCUIT,
        status=SchemaChangeMigrationStatus.PLANNED,
        kind_counts=(MigrationKindCount(kind=_LEGACY_CIRCUIT, node_count=45, deleted_count=45),),
        causes=(_stated(0),),
    )
    builder.add_validation(
        parent_id=step_id,
        label="impact/legacy-circuit/peer",
        constraint_name="relationship.optional.update",
        path_type=SchemaPathType.RELATIONSHIP,
        schema_kind=_LEGACY_CIRCUIT,
        field_name="provider",
        property_name="optional",
        result=SchemaChangeValidationResult.PASSED if passes else SchemaChangeValidationResult.ERROR,
        error=None if passes else "The validation could not read the peers of InfraCircuitLegacy.",
        causes=(_stated(0),),
    )


def _add_platform_step(builder: _RecordsBuilder, parent_id: str) -> None:
    builder.add_step(
        parent_id=parent_id,
        label="impact/platform",
        status=SchemaChangeStepStatus.SKIPPED,
        summary="Drop the old platform field",
        version=6,
        left_out=(
            _element_removed(position=0, section=SchemaOperationSection.ATTRIBUTES, name="platform_name"),
            _element_removed(position=1, section=SchemaOperationSection.RELATIONSHIPS, name="platform"),
        ),
    )


def _impact(
    builder: _RecordsBuilder,
    status: SchemaChangeImpactStatus = SchemaChangeImpactStatus.DONE,
    refusals: tuple[str, ...] = (),
) -> SchemaChangeImpact:
    done = status is SchemaChangeImpactStatus.DONE
    return SchemaChangeImpact(
        uuid=builder.make_id("impact"),
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        branch=builder.branch,
        status=status,
        calculated_at=_CALCULATED_AT,
        calculated_by=_AUTHOR,
        resolutions_hash="",
        refusals=refusals,
        branched_from=_BRANCHED_FROM if done else None,
        branch_version=6 if done else None,
        default_branch_version=13 if done else None,
        task_id=STATIC_BEFORE_MERGE_TASK_ID,
        schema_hash="static-example" if done else None,
    )


def _main(builder: _RecordsBuilder) -> SchemaChangeImpact:
    impact = _impact(builder=builder)
    _add_serial_step(builder=builder, parent_id=impact.uuid, passes=False)
    _add_role_step(builder=builder, parent_id=impact.uuid, version=4, target_version=15)
    _add_legacy_circuit_step(builder=builder, parent_id=impact.uuid, passes=False)
    _add_platform_step(builder=builder, parent_id=impact.uuid)
    return impact


def _passes(builder: _RecordsBuilder) -> SchemaChangeImpact:
    impact = _impact(builder=builder)
    _add_serial_step(builder=builder, parent_id=impact.uuid, passes=True)
    _add_role_step(builder=builder, parent_id=impact.uuid, version=4, target_version=15)
    _add_legacy_circuit_step(builder=builder, parent_id=impact.uuid, passes=True)
    return impact


def _refused(builder: _RecordsBuilder) -> SchemaChangeImpact:
    impact = _impact(
        builder=builder,
        refusals=(
            "The branch changed the value of description on InfraDevice, which the default branch renamed to notes.",
        ),
    )
    _add_role_step(builder=builder, parent_id=impact.uuid, version=3, target_version=14)
    builder.add_step(
        parent_id=impact.uuid,
        label="impact/platform-vendor",
        status=SchemaChangeStepStatus.CONFLICT,
        summary="Add a vendor to InfraPlatform",
        version=4,
        error="The default branch removed InfraPlatform, which this schema change modifies.",
    )
    builder.add_step(
        parent_id=impact.uuid,
        label="impact/legacy-circuit",
        status=SchemaChangeStepStatus.NOT_CHECKED,
        summary="Remove InfraCircuitLegacy",
        version=5,
    )
    return impact


def _merge_application(
    builder: _RecordsBuilder, default_branch: str, status: SchemaChangeApplicationStatus, error: str | None = None
) -> SchemaChangeApplication:
    return SchemaChangeApplication(
        uuid=builder.make_id("merge"),
        branch=default_branch,
        application_type=SchemaChangeApplicationType.MERGE,
        status=status,
        at=_MERGE_AT,
        created_at=_MERGE_AT,
        created_by=_AUTHOR,
        updated_at=_MERGE_AT,
        updated_by=_AUTHOR,
        source_branch=builder.branch,
        error=error,
    )


def _refused_merge(builder: _RecordsBuilder, default_branch: str) -> SchemaChangeApplication:
    application = _merge_application(
        builder=builder,
        default_branch=default_branch,
        status=SchemaChangeApplicationStatus.REFUSED,
        error="The merge was refused: 1 validation would fail on InfraDevice.serial.optional.",
    )
    summaries = (
        "Make serial mandatory on InfraDevice",
        "Add role and rename description",
        "Remove InfraCircuitLegacy",
        "Drop the old platform field",
    )
    for offset, summary in enumerate(summaries):
        builder.add_step(
            parent_id=application.uuid,
            label=f"merge/step-{offset}",
            status=SchemaChangeStepStatus.NOT_REACHED,
            summary=summary,
            version=3 + offset,
        )
    return application


def _running_merge(builder: _RecordsBuilder, default_branch: str) -> SchemaChangeApplication:
    application = _merge_application(
        builder=builder, default_branch=default_branch, status=SchemaChangeApplicationStatus.RUNNING
    )
    applied_id = builder.add_step(
        parent_id=application.uuid,
        label="merge/step-0",
        status=SchemaChangeStepStatus.APPLIED,
        summary="Make serial mandatory on InfraDevice",
        version=3,
        target_version=14,
        at=_MERGE_AT,
    )
    builder.add_migration(
        step_id=applied_id,
        label="merge/step-0/migration-0",
        migration_name="attribute.optional.update",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind=_DEVICE,
        field_name="serial",
        status=SchemaChangeMigrationStatus.APPLIED,
        causes=(_stated(0),),
    )
    running_id = builder.add_step(
        parent_id=application.uuid,
        label="merge/step-1",
        status=SchemaChangeStepStatus.RUNNING,
        summary="Add role and rename description",
        version=4,
        at=_MERGE_AT,
    )
    running_migrations = (
        ("node.attribute.add", "role", SchemaChangeMigrationStatus.RUNNING),
        ("node.attribute.add", "site_code", SchemaChangeMigrationStatus.RUNNING),
        ("attribute.name.update", "notes", SchemaChangeMigrationStatus.APPLIED),
        ("node.attribute.add", "rack_unit", SchemaChangeMigrationStatus.WAITING),
    )
    for position, (migration_name, field_name, status) in enumerate(running_migrations):
        builder.add_migration(
            step_id=running_id,
            label=f"merge/step-1/migration-{position}",
            migration_name=migration_name,
            path_type=SchemaPathType.ATTRIBUTE,
            schema_kind=_DEVICE,
            field_name=field_name,
            status=status,
            causes=(_stated(position),),
        )
    builder.add_step(
        parent_id=application.uuid,
        label="merge/step-2",
        status=SchemaChangeStepStatus.WAITING,
        summary="Remove InfraCircuitLegacy",
        version=5,
    )
    return application


_KEYWORDS = ("no-result", "merge-refused", "merge-running", "refused", "running", "out-of-date", "passes")
"""Checked in this order, so that a keyword that contains another one is found first."""


def select_before_merge_scenario(*, branch_name: str, default_branch: str) -> BeforeMergeScenario | None:
    """Return the example before-merge result for a branch, or `None` for the default branch and for `no-result`."""
    if branch_name == default_branch:
        return None
    keyword = next((keyword for keyword in _KEYWORDS if keyword in branch_name), None)
    if keyword == "no-result":
        return None

    builder = _RecordsBuilder(branch=branch_name)
    merge_application: SchemaChangeApplication | None = None
    calculation_running = False
    if keyword == "refused":
        impact = _refused(builder=builder)
    elif keyword == "running":
        impact = _impact(builder=builder, status=SchemaChangeImpactStatus.RUNNING)
        calculation_running = True
    elif keyword == "passes":
        impact = _passes(builder=builder)
    else:
        impact = _main(builder=builder)
        if keyword == "merge-refused":
            merge_application = _refused_merge(builder=builder, default_branch=default_branch)
        elif keyword == "merge-running":
            merge_application = _running_merge(builder=builder, default_branch=default_branch)

    return BeforeMergeScenario(
        impact=impact,
        out_of_date=keyword == "out-of-date",
        merge_application=merge_application,
        records=builder.build(),
        calculation_running=calculation_running,
    )
