from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.models import SchemaDiff

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp

    from .protocols import StoredSchemaStore


class ReplacedKindDeleter:
    """Deletes from the stored schema of a rebased branch each kind that the plan takes from the default branch instead.

    When both branches added a kind, the rebased branch reads two stored kinds of one name, and a read returns the one
    that was created last. The branch keeps the kind of the default branch, so that it receives the later changes of it.
    """

    def __init__(self, schema_store: StoredSchemaStore) -> None:
        self.schema_store = schema_store

    async def delete(self, *, branch: Branch, plan: MergeSchemaPlan, at: Timestamp, user_id: str) -> None:
        """Delete the kinds with their attributes and their relationships, as the removal of a kind does.

        Args:
            branch: The rebased branch, whose `branched_from` has moved.
            plan: The plan of the rebase, built before the branch moved.
            at: The timestamp of the deletion.

        Raises:
            ValueError: When a step of the plan is refused. Nothing is deleted.

        """
        # Without a schema change of the default branch, the branch reads no stored kind that it did not read before.
        if not plan.plan.default_on_branch:
            return
        branch_schema = plan.plan.default_on_branch[0].origin_schema
        if branch_schema is None or plan.ancestor_schema is None or plan.plan.final_schema is None:
            raise ValueError("The kinds that a rebase replaces can only be read from a plan without a refused step")
        kinds = self._list_replaced_kinds(
            branch_schema=branch_schema, ancestor_schema=plan.ancestor_schema, final_schema=plan.plan.final_schema
        )
        if kinds:
            await self.schema_store.save(
                schema=branch_schema.duplicate(),
                diff=SchemaDiff(removed=dict.fromkeys(kinds)),
                branch=branch,
                at=at,
                user_id=user_id,
            )

    def _list_replaced_kinds(
        self, *, branch_schema: SchemaBranch, ancestor_schema: SchemaBranch, final_schema: SchemaBranch
    ) -> list[str]:
        """Return each kind that the branch created and that has another ID in the final schema.

        The final schema holds no ID for a kind that only the branch added.
        """
        ancestor_ids = {
            ancestor_schema.get(name=kind, duplicate=False).id for kind in ancestor_schema.node_and_generic_names
        }
        replaced_kinds: list[str] = []
        for kind in branch_schema.node_and_generic_names:
            if not final_schema.has_node_or_generic(name=kind):
                continue
            branch_id = branch_schema.get(name=kind, duplicate=False).id
            final_id = final_schema.get(name=kind, duplicate=False).id
            if final_id is not None and branch_id not in {final_id, *ancestor_ids}:
                replaced_kinds.append(kind)
        return replaced_kinds
