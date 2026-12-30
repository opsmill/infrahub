from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.diff.model.path import ConflictSelection, DataConflictPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.before_merge.out_of_date_reader import BeforeMergeOutOfDateReader
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.schema_change.replay.conflict_resolutions import (
    SchemaConflictResolutions,
    SchemaConflictSelection,
    SchemaConflictSelections,
)
from infrahub.core.schema_change.repository import StagedSchemaVersion
from infrahub.core.timestamp import Timestamp
from tests.unit.core.merge.helpers import BRANCHED_FROM, FixedMergeSchemaSource
from tests.unit.core.schema_change.helpers import schema_element_id
from tests.unit.core.schema_change.staging.helpers import FixedBranchReader, FixedStagedSchemaVersionReader

from .helpers import RecordingSelectionReader, running_calculation

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.models import SchemaChangeImpact

SOURCE = "feature"
DEFAULT = "main"


class RecordingVersions(FixedStagedSchemaVersionReader):
    def __init__(self) -> None:
        super().__init__(
            versions={
                SOURCE: StagedSchemaVersion(
                    schema_hash="source-hash", default_branch_schema_hash="default-hash", schema_change_id="staged"
                )
            }
        )
        self.requests: list[tuple[str, ...]] = []

    async def get_highest_applied_versions(self, *, branches: Sequence[str]) -> dict[str, int | None]:
        self.requests.append(tuple(branches))
        return {SOURCE: 3, DEFAULT: 7}


@pytest.fixture
def impact() -> SchemaChangeImpact:
    return replace(
        running_calculation(at=Timestamp(BRANCHED_FROM), stage="reading"),
        status=SchemaChangeImpactStatus.DONE,
        stage=None,
        branched_from=BRANCHED_FROM,
        schema_hash="source-hash",
        default_branch_schema_hash="default-hash",
        branch_version=3,
        default_branch_version=7,
        staged_schema_change_id="staged",
        resolutions_hash=SchemaConflictResolutions().hash(),
    )


@pytest.mark.parametrize(
    ("branch_version", "default_version"),
    [pytest.param(1, 7, id="branch"), pytest.param(3, 5, id="default")],
)
async def test_stale_version_skips_schema_and_conflict_reads(
    impact: SchemaChangeImpact, branch_version: int, default_version: int
) -> None:
    versions = RecordingVersions()
    conflicts = RecordingSelectionReader()
    reader = BeforeMergeOutOfDateReader(
        branch_reader=FixedBranchReader(branches=[Branch(name=SOURCE, branched_from=BRANCHED_FROM)], journal=[]),
        versions=versions,
        schema_source=FixedMergeSchemaSource(schemas={}),
        selection_reader=conflicts,
        default_branch_name=DEFAULT,
    )

    stale = await reader.read(
        impact=replace(impact, branch_version=branch_version, default_branch_version=default_version)
    )

    assert stale is True
    assert versions.default_branches == [DEFAULT]
    assert versions.requests == [(SOURCE, DEFAULT)]
    assert conflicts.requests == []


@pytest.mark.parametrize("with_element", [SOURCE, DEFAULT])
async def test_current_versions_still_compare_choices_on_either_schema(
    impact: SchemaChangeImpact, equivalence_base_schema: SchemaBranch, with_element: str
) -> None:
    branch = Branch(name=SOURCE, branched_from=BRANCHED_FROM)
    schemas = {name: SchemaBranch(cache={}, name=name) for name in (SOURCE, DEFAULT)}
    schemas[with_element] = equivalence_base_schema
    conflicts = RecordingSelectionReader()
    reader = BeforeMergeOutOfDateReader(
        branch_reader=FixedBranchReader(branches=[branch], journal=[]),
        versions=RecordingVersions(),
        schema_source=FixedMergeSchemaSource(schemas=schemas),
        selection_reader=conflicts,
        default_branch_name=DEFAULT,
    )

    assert await reader.read(impact=impact) is False
    element_id = schema_element_id(schema=equivalence_base_schema, kind="TestingDevice", element_name="manufacturer")
    conflicts.selections = SchemaConflictSelections(
        selections=(
            SchemaConflictSelection(
                path=DataConflictPath(node_id=element_id, field_name="label"),
                selected=ConflictSelection.DIFF_BRANCH,
                resolvable=True,
            ),
        )
    )

    assert await reader.read(impact=impact) is True
    assert conflicts.requests == [branch, branch]
