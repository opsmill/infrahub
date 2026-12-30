from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, Self

from infrahub import lock
from infrahub.core import protocols, registry
from infrahub.core.branch import Branch
from infrahub.core.changelog.models import RelationshipCardinalityManyChangelog, RelationshipPeerChangelog
from infrahub.core.constants import DiffAction, InfrahubKind, MutationAction, PermissionAction
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema.attribute_parameters import NumberPoolRangeParameters
from infrahub.database import retry_db_transaction, within_transaction
from infrahub.exceptions import SchemaNotFoundError, ValidationError
from infrahub.permissions.types import define_object_permission_from_branch
from infrahub.pools.number_pool_locker import NumberPoolLock
from infrahub.pools.number_pool_range_reconciler import NumberPoolRangeReconciler, RangeReconciliation
from infrahub.pools.number_pool_range_validation import (
    NumberRangeBounds,
    validate_number_pool_ranges,
    validate_shorthand_target,
)
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.pools.number_pool_shorthand import shorthand_bounds
from infrahub.pools.number_pool_space import attribute_domain
from infrahub.pools.pool_kinds import is_resource_pool_schema
from infrahub.pools.registration import get_branches_with_schema_number_pool
from infrahub.pools.scope import (
    SCOPE_FIELD,
    AllocationScope,
    AllocationScopeResolver,
    AllocationScopeValidator,
    UnknownScopeElementError,
)
from infrahub.tasks.registry import update_branch_registry

from ...main import DeleteResult, InfrahubMutation, build_graphql_response, check_delete, run_change_check
from .common import (
    SCHEMA_POOL_RANGES_REFUSED,
    SCHEMA_POOL_SHORTHAND_REFUSED,
    SCOPE_UPDATE_REFUSED,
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
    from collections.abc import Awaitable, Callable, Collection, Sequence

    from graphene import InputObjectType
    from graphql import GraphQLResolveInfo

    from infrahub.core.protocols import CoreNumberPoolRange
    from infrahub.core.schema import AttributeSchema
    from infrahub.database import InfrahubDatabase
    from infrahub.pools.number_ranges import NumberDomain

    from ....initialization import GraphqlContext


SHORTHAND_BACKWARDS = "start_range can't be larger than end_range"
RESOURCE_POOL_TARGET_REFUSED = "A number pool cannot allocate numbers for a resource pool"
SHORTHAND_WITH_RANGES = "start_range/end_range cannot be combined with ranges"
RANGE_FIELDS = frozenset({"start", "end", "allocation_weight", "pool"})
"""The fields of a range that the `ranges` input or the shorthand of a pool declares."""


class InfrahubNumberPoolMutation(InfrahubMutation):
    class Meta:
        # Abstract so the inherited schema check runs on the generated subclasses only.
        abstract = True

    @classmethod
    def change_check_gets_every_write(cls) -> bool:
        return False

    @classmethod
    @retry_db_transaction(name="resource_manager_create")
    async def mutate_create(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        database: InfrahubDatabase | None = None,  # noqa: ARG003
    ) -> Any:
        scope_input = data.get(SCOPE_FIELD)
        if not scope_input or not scope_input.get("value"):
            return await cls._create(info=info, data=data, branch=branch)
        # A schema load checks its changes against the scoped pools, so a scoped pool waits until no load can change
        # the fields its scope resolves to.
        async with lock.registry.global_schema_lock():
            # A load that ran while this worker waited for the lock is only in the database until the worker reloads it.
            graphql_context: GraphqlContext = info.context
            default_branch = await Branch.get_by_name(db=graphql_context.db, name=registry.default_branch)
            await update_branch_registry(db=graphql_context.db, branch=default_branch)
            return await cls._create(info=info, data=data, branch=branch)

    @classmethod
    async def _create(cls, info: GraphQLResolveInfo, data: InputObjectType, branch: Branch) -> Any:
        graphql_context: GraphqlContext = info.context
        attribute = cls._resolve_target_attribute(db=graphql_context.db, data=data, branch=branch)
        cls._resolve_scope(data=data, kind=data["node"].value, attribute_name=attribute.name)
        shorthand = cls._parse_shorthand(data=data, ranges_supplied="ranges" in data.keys())
        declared_ranges = cls._parse_ranges(data=data, domain=attribute_domain(attribute))
        if shorthand is not None:
            declared_ranges = [shorthand]
        elif declared_ranges is None:
            declared_ranges = [NumberPoolRangeParameters(start=None, end=None)]
        refuse_ranges_outside_attribute(attribute=attribute, ranges=declared_ranges)

        mirrored_bounds: dict[str, Any] = {}
        if shorthand is None:
            # Written with the pool so the creation records the bounds the mirror would otherwise write afterwards.
            start, end = shorthand_bounds(bounds=[(declared.start, declared.end) for declared in declared_ranges])
            mirrored_bounds = {
                "start_range": dict(data.get("start_range") or {}) | {"value": start},
                "end_range": dict(data.get("end_range") or {}) | {"value": end},
            }
        async with (
            pool_target_lock(kind=data["node"].value, attribute_name=attribute.name),
            graphql_context.db.start_transaction() as dbt,
        ):
            number_pool, _ = await super().mutate_create(
                info=info,
                data=cls._without_ranges(data=data),
                branch=branch,
                database=dbt,
                override_data=mirrored_bounds,
            )
            pool_id = number_pool.get_id()
            reconciler = NumberPoolRangeReconciler(range_store=NumberPoolRepository(db=dbt))
            if shorthand is None:
                reconciliation = await reconciler.reconcile(
                    pool=number_pool, declared=declared_ranges, user_id=graphql_context.assigned_user_id
                )
            else:
                reconciliation = await reconciler.rewrite_single_range(
                    pool=number_pool, declared=declared_ranges[0], user_id=graphql_context.assigned_user_id
                )
            cls._raise_for_range_permissions(graphql_context=graphql_context, reconciliation=reconciliation)
            await cls._check_range_writes(
                db=dbt, branch=branch, graphql_context=graphql_context, reconciliation=reconciliation
            )
            await refuse_ranges_overlapping_other_pools(
                db=dbt, pool=number_pool, attribute=attribute, ranges=range_bounds(reconciliation.ranges)
            )
            stored_pool = await sync_shorthand(
                db=dbt, pool_id=pool_id, ranges=reconciliation.ranges, user_id=graphql_context.assigned_user_id
            )
            cls._report_range_writes(pool=number_pool, reconciliation=reconciliation, mirrored_pool=stored_pool)
            result = cls(**await build_graphql_response(info=info, db=dbt, obj=stored_pool))

        return number_pool, result

    @classmethod
    def _parse_ranges(cls, data: InputObjectType, domain: NumberDomain) -> list[NumberPoolRangeParameters] | None:
        """Return the ranges the payload declares, or None when it leaves `ranges` out.

        Raises:
            ValidationError: When a declared range is backwards or overlaps another one.

        """
        if "ranges" not in data.keys():
            return None

        declared = [
            NumberPoolRangeParameters(
                start=declared_range.get("start"),
                end=declared_range.get("end"),
                weight=declared_range.get("allocation_weight"),
            )
            for declared_range in data["ranges"]
        ]
        validate_number_pool_ranges(
            ranges=[
                NumberRangeBounds(start=declared_range.start, end=declared_range.end, id=f"ranges[{index}]")
                for index, declared_range in enumerate(declared)
            ],
            domain=domain,
        )
        return declared

    @classmethod
    def _raise_for_range_permissions(
        cls, graphql_context: GraphqlContext, reconciliation: RangeReconciliation[CoreNumberPoolRange]
    ) -> None:
        """Refuse range writes the account may not make through the range mutations themselves.

        Raises:
            PermissionDeniedError: When the account lacks the create, update or delete permission on ranges that
                one of the writes needs.

        """
        if not graphql_context.account_session:
            return
        branch_name = graphql_context.branch.name
        range_schema = graphql_context.db.schema.get_node_schema(
            name=InfrahubKind.NUMBERPOOLRANGE, branch=branch_name, duplicate=False
        )
        for action, pool_ranges in (
            (PermissionAction.CREATE, reconciliation.created),
            (PermissionAction.UPDATE, reconciliation.updated),
            (PermissionAction.DELETE, reconciliation.deleted),
        ):
            if pool_ranges:
                # The mutation runs the change check on the ranges that it writes.
                graphql_context.active_permissions.raise_for_permission(
                    permission=define_object_permission_from_branch(
                        schema=range_schema, action=action, branch_name=branch_name
                    ),
                    change_check_gets_every_write=True,
                )

    @classmethod
    def _range_deletes_check(
        cls, db: InfrahubDatabase, branch: Branch, graphql_context: GraphqlContext
    ) -> Callable[[list[CoreNumberPoolRange]], Awaitable[None]]:
        """Return the change check of the ranges that a reconciliation deletes, which runs before the first delete."""

        async def check(pool_ranges: list[CoreNumberPoolRange]) -> None:
            range_ids = [pool_range.get_id() for pool_range in pool_ranges]
            await run_change_check(
                db=db,
                branch=branch,
                permissions=graphql_context.permissions,
                collect=lambda collector: collector.delete(
                    kinds_by_id=dict.fromkeys(range_ids, InfrahubKind.NUMBERPOOLRANGE), requested_ids=range_ids
                ),
            )

        return check

    @classmethod
    async def _check_range_writes(
        cls,
        db: InfrahubDatabase,
        branch: Branch,
        graphql_context: GraphqlContext,
        reconciliation: RangeReconciliation[CoreNumberPoolRange],
    ) -> None:
        """Run the change check on the ranges that a reconciliation created or updated.

        Raises:
            ChangeRefusedError: When the change check refuses one of these writes.
            TypeError: When a written range is not a node.

        """
        changes = [
            (_range_node(written_range=pool_range).node_changelog, action)
            for action, pool_ranges in (
                (PermissionAction.CREATE, reconciliation.created),
                (PermissionAction.UPDATE, reconciliation.updated),
            )
            for pool_range in pool_ranges
        ]
        await run_change_check(
            db=db,
            branch=branch,
            permissions=graphql_context.permissions,
            collect=lambda collector: collector.nodes_change(changes=changes, fields=RANGE_FIELDS),
        )

    @classmethod
    def _report_range_writes(
        cls, pool: Node, reconciliation: RangeReconciliation[CoreNumberPoolRange], mirrored_pool: Node
    ) -> None:
        """Add the range writes and the mirrored bounds to the pool's change log, and give each written range its own event.

        The ranges and the mirrored bounds are written outside the pool's own save, so its change log, which the
        mutation's events are built from, would otherwise leave them out.

        Raises:
            TypeError: When a written range is not a node.

        """
        changelog = pool.node_changelog
        peers = [
            RelationshipPeerChangelog(peer_id=pool_range.get_id(), peer_kind=pool_range.get_kind(), peer_status=status)
            for status, pool_ranges in (
                (DiffAction.ADDED, reconciliation.created),
                (DiffAction.REMOVED, reconciliation.deleted),
            )
            for pool_range in pool_ranges
        ]
        if peers:
            ranges_changelog = changelog.relationships.setdefault(
                "ranges", RelationshipCardinalityManyChangelog(name="ranges")
            )
            if isinstance(ranges_changelog, RelationshipCardinalityManyChangelog):
                ranges_changelog.peers.extend(peers)

        if mirrored_pool.has_changelog:
            for attribute in mirrored_pool.node_changelog.attributes.values():
                changelog.add_attribute(attribute=attribute)

        for range_action, written_ranges in (
            (MutationAction.CREATED, reconciliation.created),
            (MutationAction.UPDATED, reconciliation.updated),
            (MutationAction.DELETED, reconciliation.deleted),
        ):
            for written_range in written_ranges:
                pool.record_mutation_write(node=_range_node(written_range=written_range), action=range_action)

    @classmethod
    def _without_ranges(cls, data: InputObjectType) -> InputObjectType:
        """Return the payload without `ranges`, which the generic node write would read as references to peers."""
        return type(data)({key: value for key, value in data.items() if key != "ranges"})

    @classmethod
    def _resolve_target_attribute(cls, db: InfrahubDatabase, data: InputObjectType, branch: Branch) -> AttributeSchema:
        """Return the Number attribute the pool allocates for.

        Raises:
            SchemaNotFoundError: When the selected model does not exist.
            ValidationError: When the model is not a node or a generic, when it is a resource pool or the range of
                one, or when the attribute is missing or not a Number.

        """
        try:
            schema_node = db.schema.get(name=data["node"].value, branch=branch, duplicate=False)
            if not schema_node.is_generic_schema and not schema_node.is_node_schema:
                raise ValidationError(input_value="The selected model is not a Node or a Generic")
            if is_resource_pool_schema(schema=schema_node):
                raise ValidationError(input_value=RESOURCE_POOL_TARGET_REFUSED)
        except SchemaNotFoundError as exc:
            exc.message = "The selected model does not exist"
            raise exc

        attributes = [
            attribute for attribute in schema_node.attributes if attribute.name == data["node_attribute"].value
        ]
        if not attributes:
            raise ValidationError(input_value="The selected attribute doesn't exist in the selected model")

        attribute = attributes[0]
        if attribute.kind != "Number":
            raise ValidationError(input_value="The selected attribute is not of the kind Number")
        return attribute

    @classmethod
    def _resolve_scope(cls, data: InputObjectType, kind: str, attribute_name: str) -> None:
        """Replace the payload's allocation scope with its stored form, once the default branch's schema accepts it.

        The default branch's schema is the reference whatever branch the mutation runs on, because the pool is shared
        by every branch while the kind's fields differ between branches.

        Raises:
            ValidationError: When the scope is not a list of entries, an entry names no field of the kind, an element
                cannot divide the pool, the tracked attribute is unique, or the default branch's schema does not
                define the pool's kind.

        """
        scope_input = data.get(SCOPE_FIELD)
        if not scope_input:
            return
        entries = scope_input.get("value")
        if entries is None:
            return
        default_schema_branch = registry.schema.get_schema_branch(name=registry.default_branch)
        try:
            scope = AllocationScopeResolver(schema_branch=default_schema_branch).resolve(kind=kind, entries=entries)
        except UnknownScopeElementError as exc:
            # Only a plain ValidationError is classified onto the field it names.
            raise ValidationError({SCOPE_FIELD: exc.reason}) from exc
        AllocationScopeValidator(schema_branch=default_schema_branch).validate(
            kind=kind, tracked_attribute=attribute_name, scope=scope
        )
        scope_input["value"] = None if scope.is_empty else scope.to_stored()

    @classmethod
    def _refuse_scope_change(cls, data: InputObjectType, pool: Node) -> None:
        """Refuse an allocation scope that differs from the stored one, and keep the stored value for one that matches.

        A matching scope is accepted so that a pool re-sent whole, as an upsert does, still saves; the sent entries
        match when they name, on the default branch's schema, the stored element ids in the stored order. The elements
        are not checked again, because the scope is never set a second time.

        Raises:
            ValidationError: When the scope is not a list of entries, differs from the stored one (naming the first
                entry that names no field of the pool's kind, if any), or the stored scope is not a list of `{id, name}`
                elements.

        """
        scope_input = data.get(SCOPE_FIELD)
        if not scope_input or "value" not in scope_input:
            return

        stored_value = pool.get_attribute(SCOPE_FIELD).value
        stored_scope = AllocationScope.from_stored(value=stored_value, pool=str(pool.get_attribute("name").value))
        resolver = AllocationScopeResolver(
            schema_branch=registry.schema.get_schema_branch(name=registry.default_branch)
        )
        try:
            sent_scope = resolver.resolve(kind=str(pool.get_attribute("node").value), entries=scope_input["value"])
        except UnknownScopeElementError as exc:
            # An entry that names no field cannot match the stored scope.
            raise ValidationError(input_value=f"{SCOPE_UPDATE_REFUSED}; {exc.reason}") from exc
        if [element.id for element in sent_scope.elements] != [element.id for element in stored_scope.elements]:
            raise ValidationError(input_value=SCOPE_UPDATE_REFUSED)
        scope_input["value"] = stored_value

    @classmethod
    def _parse_shorthand(cls, data: InputObjectType, ranges_supplied: bool) -> NumberPoolRangeParameters | None:
        """Return the single range the shorthand describes, or None when neither bound is supplied.

        A bound left out or sent as null is open.

        Raises:
            ValidationError: When the shorthand comes with `ranges` or is backwards.

        """
        start_range_input = data.get("start_range")
        end_range_input = data.get("end_range")
        start_range = start_range_input.value if start_range_input else None
        end_range = end_range_input.value if end_range_input else None
        if start_range is None and end_range is None:
            return None
        if ranges_supplied:
            raise ValidationError(input_value=SHORTHAND_WITH_RANGES)

        shorthand_range = NumberPoolRangeParameters(start=start_range, end=end_range)
        if shorthand_range.lower > shorthand_range.upper:
            raise ValidationError(input_value=SHORTHAND_BACKWARDS)
        return shorthand_range

    @classmethod
    @retry_db_transaction(name="resource_manager_update")
    async def mutate_update(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        database: InfrahubDatabase | None = None,  # noqa: ARG003
        node: Node | None = None,
    ) -> tuple[Node, Self]:
        graphql_context: GraphqlContext = info.context
        new_node_value = data.get("node") and data.get("node").value
        new_node_attr_value = data.get("node_attribute") and data.get("node_attribute").value
        if new_node_value or new_node_attr_value:
            if node is None:
                node = await NodeManager.find_object(
                    db=graphql_context.db,
                    kind=InfrahubKind.NUMBERPOOL,
                    id=data.get("id"),
                    hfid=data.get("hfid"),
                    branch=branch,
                )
            if new_node_value and new_node_value != node.get_attribute("node").value:
                raise ValidationError(input_value="The fields 'node' or 'node_attribute' can't be changed.")
            if new_node_attr_value and new_node_attr_value != node.get_attribute("node_attribute").value:
                raise ValidationError(input_value="The fields 'node' or 'node_attribute' can't be changed.")

        return await super().mutate_update(info=info, data=data, branch=branch, node=node)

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
        cls._refuse_scope_change(data=data, pool=obj)
        shorthand_supplied = "start_range" in data.keys() or "end_range" in data.keys()
        ranges_supplied = "ranges" in data.keys()
        if not shorthand_supplied and not ranges_supplied:
            return await super()._call_mutate_update(
                info=info,
                data=data,
                branch=branch,
                db=db,
                obj=obj,
                skip_uniqueness_check=skip_uniqueness_check,
                sent_fields=sent_fields,
            )

        cls._refuse_unsupported_writes(pool=obj, shorthand_supplied=shorthand_supplied, ranges_supplied=ranges_supplied)
        # The pool's node and node_attribute cannot change on update, so the pool read before the lock names its target.
        attribute = pool_target_attribute(db=db, pool=obj, branch=branch)
        domain = attribute_domain(attribute)
        declared_ranges = cls._parse_ranges(data=data, domain=domain)

        graphql_context: GraphqlContext = info.context
        pool_id = obj.get_id()
        async with (
            pool_target_lock(kind=str(obj.get_attribute("node").value), attribute_name=attribute.name),
            NumberPoolLock(db=db).changing(pool_id=pool_id, pool_name=str(obj.get_attribute("name").value)),
            within_transaction(db=db) as dbt,
        ):
            # Re-read under the lock so a bound left out of the payload keeps what a concurrent range write stored.
            obj = await NodeManager.get_one(db=dbt, id=pool_id, kind=obj.get_kind(), branch=branch, raise_on_error=True)
            number_pool, _ = await super()._call_mutate_update(
                info=info,
                data=cls._without_ranges(data=data),
                branch=branch,
                db=dbt,
                obj=obj,
                skip_uniqueness_check=skip_uniqueness_check,
                sent_fields=sent_fields,
            )

            repository = NumberPoolRepository(db=dbt)
            reconciler = NumberPoolRangeReconciler(range_store=repository)
            if declared_ranges is None:
                shorthand_range = await cls._shorthand_range(
                    repository=repository, number_pool=number_pool, domain=domain
                )
                refuse_ranges_outside_attribute(attribute=attribute, ranges=[shorthand_range])
                reconciliation = await reconciler.rewrite_single_range(
                    pool=number_pool, declared=shorthand_range, user_id=graphql_context.assigned_user_id
                )
            else:
                declared_ranges = await cls._keep_stored_weights(
                    repository=repository, pool_id=pool_id, declared=declared_ranges, data=data
                )
                refuse_ranges_outside_attribute(attribute=attribute, ranges=declared_ranges)
                reconciliation = await reconciler.reconcile(
                    pool=number_pool,
                    declared=declared_ranges,
                    user_id=graphql_context.assigned_user_id,
                    before_delete=cls._range_deletes_check(db=dbt, branch=branch, graphql_context=graphql_context),
                )
            cls._raise_for_range_permissions(graphql_context=graphql_context, reconciliation=reconciliation)
            await cls._check_range_writes(
                db=dbt, branch=branch, graphql_context=graphql_context, reconciliation=reconciliation
            )
            if reconciliation.changed:
                await refuse_ranges_leaving_held_numbers(
                    db=dbt, pool=number_pool, ranges=range_bounds(reconciliation.ranges), domain=domain
                )
                await refuse_ranges_overlapping_other_pools(
                    db=dbt, pool=number_pool, attribute=attribute, ranges=range_bounds(reconciliation.ranges)
                )
            stored_pool = await sync_shorthand(
                db=dbt, pool_id=pool_id, ranges=reconciliation.ranges, user_id=graphql_context.assigned_user_id
            )
            cls._report_range_writes(pool=number_pool, reconciliation=reconciliation, mirrored_pool=stored_pool)
            result = await cls.mutate_update_to_graphql(db=dbt, info=info, obj=stored_pool)

        return number_pool, result

    @classmethod
    def _refuse_unsupported_writes(cls, pool: Node, shorthand_supplied: bool, ranges_supplied: bool) -> None:
        """Refuse a shorthand or `ranges` write on a schema-created pool, and the shorthand alongside `ranges`.

        Raises:
            ValidationError: On either refusal, the schema-created pool one first.

        """
        refuse_schema_pool(
            pool=pool, message=SCHEMA_POOL_SHORTHAND_REFUSED if shorthand_supplied else SCHEMA_POOL_RANGES_REFUSED
        )
        if shorthand_supplied and ranges_supplied:
            raise ValidationError(input_value=SHORTHAND_WITH_RANGES)

    @classmethod
    async def _keep_stored_weights(
        cls,
        repository: NumberPoolRepository,
        pool_id: str,
        declared: Sequence[NumberPoolRangeParameters],
        data: InputObjectType,
    ) -> list[NumberPoolRangeParameters]:
        """Give a range redeclared with its stored bounds and no `allocation_weight` the weight it holds."""
        bounds_without_weight = {
            (declared_range.get("start"), declared_range.get("end"))
            for declared_range in data["ranges"]
            if "allocation_weight" not in declared_range.keys()
        }
        stored_weights: dict[tuple[int | None, int | None], int | None] = {
            (pool_range.start.value, pool_range.end.value): pool_range.allocation_weight.value
            for pool_range in await repository.get_ranges(pool_id=pool_id)
        }
        return [
            NumberPoolRangeParameters(start=declared_range.start, end=declared_range.end, weight=stored_weights[bounds])
            if (bounds := (declared_range.start, declared_range.end)) in bounds_without_weight
            and bounds in stored_weights
            else declared_range
            for declared_range in declared
        ]

    @classmethod
    async def _shorthand_range(
        cls, repository: NumberPoolRepository, number_pool: Node, domain: NumberDomain
    ) -> NumberPoolRangeParameters:
        """Return the single range the pool's start_range / end_range describe, keeping the weight it holds.

        A bound the pool does not hold is open.

        Raises:
            ValidationError: When the pool holds more than one range, or the bounds are backwards.

        """
        stored_ranges = await repository.get_ranges(pool_id=number_pool.get_id())
        validate_shorthand_target(ranges=range_bounds(stored_ranges), domain=domain)
        stored_range = stored_ranges[0] if stored_ranges else None

        start = number_pool.get_attribute("start_range").value
        end = number_pool.get_attribute("end_range").value
        shorthand_range = NumberPoolRangeParameters(
            start=start if isinstance(start, int) else None,
            end=end if isinstance(end, int) else None,
            weight=stored_range.allocation_weight.value if stored_range else None,
        )
        if shorthand_range.lower > shorthand_range.upper:
            raise ValidationError(input_value=SHORTHAND_BACKWARDS)
        return shorthand_range

    @classmethod
    @retry_db_transaction(name="resource_manager_update")
    async def mutate_delete(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
    ) -> DeleteResult:
        graphql_context: GraphqlContext = info.context

        number_pool = await NodeManager.find_object(
            db=graphql_context.db,
            kind=protocols.CoreNumberPool,
            id=data.get("id"),
            hfid=data.get("hfid"),
            branch=branch,
        )

        violating_branches = get_branches_with_schema_number_pool(
            kind=number_pool.node.value, attribute_name=number_pool.node_attribute.value
        )

        if violating_branches:
            raise ValidationError(
                input_value=f"Unable to delete number pool {number_pool.node.value}.{number_pool.node_attribute.value}"
                f" is in use (branches: {','.join(violating_branches)})"
            )

        async with NumberPoolLock(db=graphql_context.db).changing(
            pool_id=number_pool.get_id(), pool_name=number_pool.name.value
        ):
            result = await super().mutate_delete(info=info, data=data, branch=branch)
        # The pool is deleted through its own copy, which is the one carrying the change log the events are built from.
        deleted_pool = next(
            (node for node in result.deleted_nodes if node.get_id() == number_pool.get_id()), result.node
        )
        return replace(result, node=deleted_pool)

    @classmethod
    async def _delete_obj(cls, graphql_context: GraphqlContext, branch: Branch, obj: Node) -> list[Node]:
        return await NumberPoolRepository(db=graphql_context.db).delete_pool(
            pool_id=obj.get_id(),
            user_id=graphql_context.assigned_user_id,
            before_delete=check_delete(branch=branch, permissions=graphql_context.permissions, requested=obj),
        )


def _range_node(written_range: CoreNumberPoolRange) -> Node:
    """Return a range that a reconciliation wrote as the node that it is.

    Raises:
        TypeError: When the range is not a node.

    """
    if not isinstance(written_range, Node):
        raise TypeError(f"expected a range node, got {type(written_range).__name__}")
    return written_range
