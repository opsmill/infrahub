from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType, InfrahubKind
from infrahub.core.initialization import get_root_node
from infrahub.core.migrations.helpers.attribute_recompute import format_hfid_row, paginate_recompute
from infrahub.core.migrations.query.attribute_add import AttributeAddQuery
from infrahub.core.migrations.shared import MigrationInput, MigrationRequiringRebase, MigrationResult
from infrahub.core.schema.definitions.core.permission import core_object_permission

from .load_schema_branch import build_internal_schema_branch

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class Migration086(MigrationRequiringRebase):
    """Give `applies_to` to each object permission that has none, and store its human-friendly ID with that value.

    The writes are new edges at the time of the migration, so a read at an earlier time returns the earlier
    human-friendly ID. A second run finds every permission with the attribute and the right human-friendly ID.
    """

    name: str = "086_object_permission_applies_to"
    description: str = "Set applies_to on every object permission and recompute its human-friendly ID"
    minimum_version: int = 85
    update_batch_size: int = 1000

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()

    async def _run(self, migration_input: MigrationInput, branch: Branch) -> MigrationResult:
        db = migration_input.db
        applies_to = core_object_permission.get_attribute(name="applies_to")
        hfid_paths = [
            core_object_permission.parse_schema_path(path=path)
            for path in core_object_permission.human_friendly_id or []
        ]
        hfid_attribute = build_internal_schema_branch().get_node(name="SchemaNode").get_attribute("human_friendly_id")
        try:
            add_query = await AttributeAddQuery.init(
                db=db,
                branch=branch,
                at=migration_input.at,
                user_id=migration_input.user_id,
                node_kinds=[InfrahubKind.OBJECTPERMISSION],
                attribute_name=applies_to.name,
                attribute_kind=applies_to.kind,
                branch_support=BranchSupportType.AWARE.value,
                default_value=applies_to.default_value,
            )
            await add_query.execute(db=db)
            await paginate_recompute(
                db=db,
                branch=branch,
                schema_kind=InfrahubKind.OBJECTPERMISSION,
                schema_paths=hfid_paths,
                attribute_schema=hfid_attribute,
                format_row=format_hfid_row,
                at=migration_input.at,
                batch_size=self.update_batch_size,
            )
        # reported through the result so the runner prints it against this migration
        except Exception as exc:  # noqa: BLE001
            return MigrationResult(errors=[str(exc) or repr(exc)])
        return MigrationResult()

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        root_node = await get_root_node(db=migration_input.db, initialize=False)
        default_branch = await Branch.get_by_name(db=migration_input.db, name=root_node.default_branch)
        return await self._run(migration_input=migration_input, branch=default_branch)

    async def execute_against_branch(self, migration_input: MigrationInput, branch: Branch) -> MigrationResult:
        return await self._run(migration_input=migration_input, branch=branch)
