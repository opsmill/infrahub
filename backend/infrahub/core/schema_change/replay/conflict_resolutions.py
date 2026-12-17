from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, assert_never

from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection, DataConflictPath
from infrahub.core.schema.schema_element import SchemaElementType
from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import EnrichedDiffConflict
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema.schema_element import StoredSchemaElement
    from infrahub.core.schema_change.protocols import BranchDiffReader


class ConflictSide(Enum):
    BRANCH = "branch"
    DEFAULT_BRANCH = "default_branch"


@dataclass(frozen=True)
class SchemaPropertyResolution:
    """One conflict of a branch's diff on the vertex of a kind, an attribute or a relationship of the schema."""

    element: SchemaElementKey
    """Named as in the schema that the branch started from."""

    property_name: str | None
    """The attribute or the relationship of the vertex that the conflict is on; `None` for a conflict on the vertex itself."""

    selected: ConflictSide | None
    """`None` when the conflict is not resolved, or cannot be resolved."""

    @property
    def sort_key(self) -> tuple[str, str, str, str, str]:
        """The texts of the resolution, with an empty text for each part that is not set."""
        return (
            self.element.kind,
            "" if self.element.section is None else self.element.section.value,
            "" if self.element.name is None else self.element.name,
            "" if self.property_name is None else self.property_name,
            "" if self.selected is None else self.selected.value,
        )


@dataclass(frozen=True)
class SchemaConflictResolutions:
    resolutions: tuple[SchemaPropertyResolution, ...] = ()

    def hash(self) -> str:
        """Return a hash that is the same for the same resolutions in any order."""
        rows = sorted(resolution.sort_key for resolution in self.resolutions)
        return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


@dataclass(frozen=True)
class SchemaConflictSelection:
    path: DataConflictPath
    selected: ConflictSelection | None
    resolvable: bool


@dataclass(frozen=True)
class SchemaConflictSelections:
    """One diff read, projected onto the ancestor for replay and both current schemas for freshness."""

    selections: tuple[SchemaConflictSelection, ...]

    def hash(self, *, branch_schema: SchemaBranch, default_branch_schema: SchemaBranch) -> str:
        if not self.selections:
            return SchemaConflictResolutions().hash()
        element_ids = (
            branch_schema.get_schema_element_ids().keys() | default_branch_schema.get_schema_element_ids().keys()
        )
        rows = sorted(
            (item.path.node_id, item.path.field_name or "", item.selected.value if item.selected is not None else "")
            for item in self.selections
            if item.path.node_id in element_ids
        )
        return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


class SchemaConflictResolutionReader:
    """Reads the conflicts of a branch's diff that are on a vertex of the schema, named by kind and element."""

    def __init__(self, diff_reader: BranchDiffReader) -> None:
        self.diff_reader = diff_reader

    async def read(self, *, branch: Branch, ancestor_schema: SchemaBranch) -> SchemaConflictResolutions:
        """Return the conflicts on the vertices that `ancestor_schema` holds, sorted, and leave every other conflict out."""
        schema_elements = ancestor_schema.get_schema_element_ids()
        resolutions: list[SchemaPropertyResolution] = []
        async for conflict_path, conflict in self.diff_reader.get_data_conflicts_for_diff(
            diff_branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name)
        ):
            schema_element = schema_elements.get(conflict_path.node_id)
            if schema_element is None:
                continue
            resolutions.append(
                SchemaPropertyResolution(
                    element=self._element_key(schema_element=schema_element),
                    property_name=conflict_path.field_name,
                    selected=self._selected_side(conflict=conflict),
                )
            )
        return SchemaConflictResolutions(
            resolutions=tuple(sorted(resolutions, key=lambda resolution: resolution.sort_key))
        )

    def _element_key(self, *, schema_element: StoredSchemaElement) -> SchemaElementKey:
        match schema_element.element_type:
            case SchemaElementType.NODE | SchemaElementType.GENERIC:
                return SchemaElementKey(kind=schema_element.kind, section=None, name=None)
            case SchemaElementType.ATTRIBUTE:
                section = SchemaOperationSection.ATTRIBUTES
            case SchemaElementType.RELATIONSHIP:
                section = SchemaOperationSection.RELATIONSHIPS
            case _ as unreachable:
                assert_never(unreachable)
        return SchemaElementKey(kind=schema_element.kind, section=section, name=schema_element.field_name)

    def _selected_side(self, *, conflict: EnrichedDiffConflict) -> ConflictSide | None:
        if not conflict.resolvable:
            return None
        match conflict.selected_branch:
            case None:
                return None
            case ConflictSelection.BASE_BRANCH:
                return ConflictSide.DEFAULT_BRANCH
            case ConflictSelection.DIFF_BRANCH:
                return ConflictSide.BRANCH
            case _ as unreachable:
                assert_never(unreachable)
