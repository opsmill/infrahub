from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

from infrahub.core.constants import InfrahubKind, MutationAction
from infrahub.core.manager import NodeManager
from infrahub.database import retry_db_transaction, within_transaction
from infrahub.exceptions import ValidationError
from infrahub.pools.number_pool_locker import NumberPoolLock
from infrahub.pools.number_pool_range_validation import validate_number_pool_range
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.pools.number_pool_space import attribute_domain

from ...main import InfrahubMutation, check_delete
from .common import (
    SCHEMA_POOL_RANGES_REFUSED,
    pool_target_attribute,
    pool_target_lock,
    range_bounds,
    refuse_ranges_leaving_held_numbers,
    refuse_ranges_outside_attribute,
    refuse_ranges_overlapping_other_pools,
    refuse_schema_pool,
    sync_shorthand,
)

if TYPE_CHECKING:
    from collections.abc import Collection

    from graphene import InputObjectType
    from graphql import GraphQLResolveInfo

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.database import InfrahubDatabase

    from ....initialization import GraphqlContext


RANGE_WITHOUT_POOL = "A number pool range must belong to a number pool"


class InfrahubNumberPoolRangeMutation(InfrahubMutation):
    """Range writes run under the pool lock allocation holds, so a range check never races another write."""

    class Meta:
        # Abstract so the inherited schema check runs on the generated subclasses only.
        abstract = True

    @classmethod
    def change_check_gets_every_write(cls) -> bool:
        return False

    @classmethod
    @retry_db_transaction(name="number_pool_range_create")
    async def mutate_create(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        database: InfrahubDatabase | None = None,  # noqa: ARG003
        override_data: dict[str, Any] | None = None,
    ) -> tuple[Node, Self]:
        graphql_context: GraphqlContext = info.context
        pool_input = data.get("pool") or {}
        pool = await NodeManager.find_object(
            db=graphql_context.db,
            kind=InfrahubKind.NUMBERPOOL,
            id=pool_input.get("id"),
            hfid=pool_input.get("hfid"),
            branch=branch,
        )
        refuse_schema_pool(pool=pool, message=SCHEMA_POOL_RANGES_REFUSED)
        pool_id = pool.get_id()

        async with (
            pool_target_lock(
                kind=str(pool.get_attribute("node").value),
                attribute_name=str(pool.get_attribute("node_attribute").value),
            ),
            NumberPoolLock(db=graphql_context.db).changing(
                pool_id=pool_id, pool_name=str(pool.get_attribute("name").value)
            ),
            graphql_context.db.start_transaction() as dbt,
        ):
            range_node, result = await super().mutate_create(
                info=info, data=data, branch=branch, database=dbt, override_data=override_data
            )
            await cls._validate_and_sync(
                db=dbt,
                pool=pool,
                branch=branch,
                range_node=range_node,
                user_id=graphql_context.assigned_user_id,
            )

        return range_node, result

    @classmethod
    async def _call_mutate_update(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        db: InfrahubDatabase,
        obj: Node,
        skip_uniqueness_check: bool = False,
        sent_fields: Collection[str] | None = None,
    ) -> tuple[Node, Self]:
        graphql_context: GraphqlContext = info.context
        pool = await cls._get_editable_pool(db=db, range_node=obj)
        pool_id = pool.get_id()

        async with (
            pool_target_lock(
                kind=str(pool.get_attribute("node").value),
                attribute_name=str(pool.get_attribute("node_attribute").value),
            ),
            NumberPoolLock(db=db).changing(pool_id=pool_id, pool_name=str(pool.get_attribute("name").value)),
            within_transaction(db=db) as dbt,
        ):
            # Re-read under the lock so the bounds compared below are the ones a concurrent range write stored.
            obj = await NodeManager.get_one(
                db=dbt, id=obj.get_id(), kind=obj.get_kind(), branch=branch, raise_on_error=True
            )
            stored_bounds = (obj.get_attribute("start").value, obj.get_attribute("end").value)
            range_node, result = await super()._call_mutate_update(
                info=info,
                data=data,
                branch=branch,
                db=dbt,
                obj=obj,
                skip_uniqueness_check=skip_uniqueness_check,
                sent_fields=sent_fields,
            )
            if await cls._get_pool_id(db=dbt, range_node=range_node) != pool_id:
                raise ValidationError(input_value="The field 'pool' can't be changed.")
            await cls._validate_and_sync(
                db=dbt,
                pool=pool,
                branch=branch,
                range_node=range_node,
                user_id=graphql_context.assigned_user_id,
                bounds_changed=(range_node.get_attribute("start").value, range_node.get_attribute("end").value)
                != stored_bounds,
            )

        return range_node, result

    @classmethod
    async def _delete_obj(cls, graphql_context: GraphqlContext, branch: Branch, obj: Node) -> list[Node]:
        pool = await cls._get_editable_pool(db=graphql_context.db, range_node=obj)
        pool_id = pool.get_id()

        async with (
            NumberPoolLock(db=graphql_context.db).changing(
                pool_id=pool_id, pool_name=str(pool.get_attribute("name").value)
            ),
            graphql_context.db.start_transaction() as dbt,
        ):
            deleted = await NodeManager.delete(
                db=dbt,
                branch=branch,
                nodes=[obj],
                user_id=graphql_context.assigned_user_id,
                before_delete=check_delete(branch=branch, permissions=graphql_context.permissions, requested=obj),
            )
            ranges = await NumberPoolRepository(db=dbt).get_ranges(pool_id=pool_id)
            await refuse_ranges_leaving_held_numbers(
                db=dbt,
                pool=pool,
                ranges=range_bounds(ranges),
                domain=attribute_domain(pool_target_attribute(db=dbt, pool=pool, branch=branch)),
            )
            mirrored_pool = await sync_shorthand(
                db=dbt, pool_id=pool_id, ranges=ranges, user_id=graphql_context.assigned_user_id
            )
        cls._record_mirrored_pool(range_node=obj, mirrored_pool=mirrored_pool)

        return deleted

    @classmethod
    async def _get_pool_id(cls, db: InfrahubDatabase, range_node: Node) -> str:
        pool_id = await range_node.get_relationship("pool").get_peer_id(db=db)
        if pool_id is None:
            raise ValidationError(input_value=RANGE_WITHOUT_POOL)
        return pool_id

    @classmethod
    async def _get_editable_pool(cls, db: InfrahubDatabase, range_node: Node) -> Node:
        pool = await range_node.get_relationship("pool").get_peer(db=db)
        if pool is None:
            raise ValidationError(input_value=RANGE_WITHOUT_POOL)
        refuse_schema_pool(pool=pool, message=SCHEMA_POOL_RANGES_REFUSED)
        return pool

    @classmethod
    async def _validate_and_sync(
        cls,
        db: InfrahubDatabase,
        pool: Node,
        branch: Branch,
        range_node: Node,
        user_id: str,
        bounds_changed: bool = True,
    ) -> None:
        """Validate the saved range against the pool's other ranges and the attribute, then mirror the shorthand.

        Without `bounds_changed` the ranges cover the same numbers as before, so the tracked numbers are not read.
        """
        pool_id = pool.get_id()
        ranges = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)
        bounds_by_id = {bounds.id: bounds for bounds in range_bounds(ranges)}
        candidate = bounds_by_id[range_node.get_id()]
        attribute = pool_target_attribute(db=db, pool=pool, branch=branch)
        domain = attribute_domain(attribute)
        validate_number_pool_range(candidate=candidate, others=bounds_by_id.values(), domain=domain)
        refuse_ranges_outside_attribute(attribute=attribute, ranges=[candidate])
        if bounds_changed:
            await refuse_ranges_leaving_held_numbers(
                db=db, pool=pool, ranges=list(bounds_by_id.values()), domain=domain
            )
            await refuse_ranges_overlapping_other_pools(db=db, pool=pool, attribute=attribute, ranges=[candidate])
        mirrored_pool = await sync_shorthand(db=db, pool_id=pool_id, ranges=ranges, user_id=user_id)
        cls._record_mirrored_pool(range_node=range_node, mirrored_pool=mirrored_pool)

    @classmethod
    def _record_mirrored_pool(cls, range_node: Node, mirrored_pool: Node) -> None:
        """Give the pool its own event when the range write changed its start_range and end_range."""
        if not (mirrored_pool.has_changelog and mirrored_pool.node_changelog.has_changes):
            return
        range_node.record_mutation_write(node=mirrored_pool, action=MutationAction.UPDATED)
