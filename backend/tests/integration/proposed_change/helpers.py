from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.schema_change.factory import build_before_merge_result_repository, build_schema_change_history_reader

if TYPE_CHECKING:
    from infrahub.core.schema_change.models import SchemaChangeValidationSummary
    from infrahub.database import InfrahubDatabase


async def read_data_validations(db: InfrahubDatabase, branch: str) -> list[SchemaChangeValidationSummary]:
    """Read the completed pre-merge result of a branch with data changes only."""
    impact = await build_before_merge_result_repository(db=db).get(branch=branch)
    assert impact is not None
    assert impact.status is SchemaChangeImpactStatus.DONE
    assert impact.refusals == ()
    reader = build_schema_change_history_reader(db=db)
    steps = await reader.list_impact_steps(impact_ids=[impact.uuid], limit=1, offset=0)
    assert steps[impact.uuid].count == 0
    pages = await reader.list_impact_validations(
        impact_ids=[impact.uuid], limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT, offset=0
    )
    page = pages[impact.uuid]
    assert len(page.validations) == page.count
    return [entry.validation for entry in page.validations]
