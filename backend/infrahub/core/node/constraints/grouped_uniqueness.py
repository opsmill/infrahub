from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core import registry
from infrahub.core.constants import NULL_VALUE
from infrahub.core.schema.basenode_schema import (
    UniquenessConstraintType,
    UniquenessConstraintViolation,
)
from infrahub.core.validators.uniqueness.model import (
    NodeUniquenessQueryRequestValued,
    QueryAttributePathValued,
    QueryRelationshipPathValued,
)
from infrahub.exceptions import HFIDViolatedError, UniquenessViolationError

from .interface import NodeConstraintInterface

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.relationship.model import RelationshipManager
    from infrahub.core.schema import (
        AttributeSchema,
        MainSchemaTypes,
        SchemaAttributePath,
    )
    from infrahub.core.timestamp import Timestamp
    from infrahub.core.validators.uniqueness.query.builder import UniquenessValidationQueryBuilder
    from infrahub.database import InfrahubDatabase
    from infrahub.pools.number_pool_conflict import PooledNumberConflict

    from .uniqueness_violation_message import UniquenessViolationMessageBuilder


class PooledNumberConflictFinder(Protocol):
    """Finds the numbers pools just allocated to the violated fields, which another object already holds."""

    async def find(
        self, node: Node, fields: Sequence[str], holding_node_ids: Collection[str], branch: Branch
    ) -> PooledNumberConflict | None: ...


class NodeGroupedUniquenessConstraint(NodeConstraintInterface):
    def __init__(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        query_builder: UniquenessValidationQueryBuilder,
        message_builder: UniquenessViolationMessageBuilder,
        number_pool_conflict_finder: PooledNumberConflictFinder,
    ) -> None:
        self.db = db
        self.branch = branch
        self.schema_branch = registry.schema.get_schema_branch(branch.name)
        self._query_builder = query_builder
        self._message_builder = message_builder
        self._number_pool_conflict_finder = number_pool_conflict_finder

    async def _get_unique_valued_paths(
        self,
        updated_node: Node,
        path_group: list[SchemaAttributePath],
        filters: list[str],
    ) -> list[QueryAttributePathValued | QueryRelationshipPathValued]:
        # if filters are provided, we need to check if the path group is relevant to the filters
        if filters:
            field_names: list[str] = []
            for schema_attribute_path in path_group:
                if schema_attribute_path.relationship_schema:
                    field_names.append(schema_attribute_path.relationship_schema.name)
                elif schema_attribute_path.attribute_schema:
                    field_names.append(schema_attribute_path.attribute_schema.name)

            if not set(field_names) & set(filters):
                return []

        valued_paths: list[QueryAttributePathValued | QueryRelationshipPathValued] = []
        for schema_attribute_path in path_group:
            if schema_attribute_path.relationship_schema:
                relationship_name = schema_attribute_path.relationship_schema.name
                relationship_manager: RelationshipManager = getattr(updated_node, relationship_name)
                # The constraint compares the peer this node points at, which its id identifies.
                related_node_id = await relationship_manager.get_peer_id(db=self.db)
                valued_paths.append(
                    QueryRelationshipPathValued(
                        relationship_schema=schema_attribute_path.relationship_schema,
                        peer_id=related_node_id,
                        attribute_name=None,
                        attribute_value=None,
                    )
                )
            elif schema_attribute_path.attribute_schema:
                attribute_name = schema_attribute_path.attribute_schema.name
                attribute_field = getattr(updated_node, attribute_name)
                attribute_value = getattr(attribute_field, schema_attribute_path.attribute_property_name or "value")
                if attribute_field.is_enum and attribute_value:
                    attribute_value = attribute_value.value
                elif attribute_value is None:
                    attribute_value = NULL_VALUE
                valued_paths.append(
                    QueryAttributePathValued(
                        attribute_name=attribute_name,
                        value=attribute_value,
                    )
                )
        return valued_paths

    async def _get_single_schema_violations(
        self,
        node: Node,
        node_schema: MainSchemaTypes,
        filters: list[str],
        at: Timestamp | None = None,
    ) -> list[UniquenessConstraintViolation]:
        schema_branch = self.db.schema.get_schema_branch(name=self.branch.name)

        uniqueness_constraint_paths = node_schema.get_unique_constraint_schema_attribute_paths(
            schema_branch=schema_branch
        )

        violations: list[UniquenessConstraintViolation] = []
        for uniqueness_constraint_path in uniqueness_constraint_paths:
            valued_paths = await self._get_unique_valued_paths(
                updated_node=node,
                path_group=uniqueness_constraint_path.attributes_paths,
                filters=filters,
            )

            if not valued_paths:
                continue

            # Create the valued query request for this constraint
            valued_query_request = NodeUniquenessQueryRequestValued(
                kind=node_schema.kind,
                unique_valued_paths=valued_paths,
            )

            # Execute the query
            query = await self._query_builder.build(
                branch=self.branch,
                at=at,
                query_request=valued_query_request,
                node_ids_to_exclude=[node.get_id()],
            )
            await query.execute(db=self.db)

            # Get violation nodes from the query results
            violation_nodes = query.get_violation_nodes()
            if not violation_nodes:
                continue

            # Create violation object
            uniqueness_constraint_fields = []
            for valued_path in valued_paths:
                if isinstance(valued_path, QueryRelationshipPathValued):
                    uniqueness_constraint_fields.append(valued_path.relationship_schema.name)
                elif isinstance(valued_path, QueryAttributePathValued):
                    uniqueness_constraint_fields.append(valued_path.attribute_name)

            matching_node_ids = {node_id for node_id, _ in violation_nodes}
            if matching_node_ids:
                violations.append(
                    UniquenessConstraintViolation(
                        nodes_ids=matching_node_ids,
                        fields=uniqueness_constraint_fields,
                        typ=uniqueness_constraint_path.typ,
                    )
                )

        return violations

    async def check(self, node: Node, at: Timestamp | None = None, filters: list[str] | None = None) -> None:
        def _frozen_constraints(schema: MainSchemaTypes) -> frozenset[frozenset[str]]:
            if not schema.uniqueness_constraints:
                return frozenset()
            return frozenset(frozenset(uc) for uc in schema.uniqueness_constraints)

        node_schema = node.get_schema()
        include_node_schema = True
        frozen_node_constraints = _frozen_constraints(node_schema)
        schemas_to_check: list[MainSchemaTypes] = []
        if node_schema.inherit_from:
            for parent_schema_name in node_schema.inherit_from:
                parent_schema = self.schema_branch.get(name=parent_schema_name, duplicate=False)
                if not parent_schema.uniqueness_constraints:
                    continue
                schemas_to_check.append(parent_schema)
                frozen_parent_constraints = _frozen_constraints(parent_schema)
                if frozen_node_constraints <= frozen_parent_constraints:
                    include_node_schema = False

        if include_node_schema:
            schemas_to_check.append(node_schema)

        violations: list[UniquenessConstraintViolation] = []

        for schema in schemas_to_check:
            schema_filters = list(filters) if filters is not None else []
            for attr_schema in schema.attributes:
                if self._should_implicitly_check_uniqueness(attr_schema=attr_schema, schema_filters=schema_filters):
                    schema_filters.append(attr_schema.name)

            schema_violations = await self._get_single_schema_violations(
                node=node, node_schema=schema, at=at, filters=schema_filters
            )
            violations.extend(schema_violations)

        hfid_violations = [violation for violation in violations if violation.typ == UniquenessConstraintType.HFID]
        hfid_violation = hfid_violations[0] if len(hfid_violations) > 0 else None

        # If there are both a hfid violation and another one, in case of an upsert, we still want to update the node in case other violations are:
        # - either on subset fields of hfid, which would be necessarily violated too
        # - or on uniqueness constraints with a matching node id being the id of the hfid violation

        for violation in violations:
            if violation.typ == UniquenessConstraintType.HFID:
                continue

            if hfid_violation:
                if violation.typ == UniquenessConstraintType.SUBSET_OF_HFID:
                    continue

                if (
                    violation.typ == UniquenessConstraintType.STANDARD
                    and len(violation.nodes_ids) == 1
                    and next(iter(violation.nodes_ids)) == next(iter(hfid_violation.nodes_ids))
                ):
                    continue

            conflict = await self._pooled_number_conflict(node=node, violation=violation)
            error_msg = self._message_builder.build(
                node_schema=node.get_schema(),
                fields=violation.fields,
                advice=conflict.advice() if conflict is not None else None,
            )
            raise UniquenessViolationError(error_msg, node_kind=node.get_schema().kind, fields=violation.fields)

        if hfid_violation:
            conflict = await self._pooled_number_conflict(node=node, violation=hfid_violation)
            error_msg = self._message_builder.build(
                node_schema=node.get_schema(),
                fields=hfid_violation.fields,
                advice=conflict.advice() if conflict is not None else None,
            )
            if conflict is not None:
                # A number a pool just drew does not identify an existing object, so an upsert must not update it.
                raise UniquenessViolationError(
                    error_msg, node_kind=node.get_schema().kind, fields=hfid_violation.fields
                )
            raise HFIDViolatedError(
                error_msg,
                node_kind=node.get_schema().kind,
                fields=hfid_violation.fields,
                matching_nodes_ids=hfid_violation.nodes_ids,
            )

    async def _pooled_number_conflict(
        self, node: Node, violation: UniquenessConstraintViolation
    ) -> PooledNumberConflict | None:
        return await self._number_pool_conflict_finder.find(
            node=node, fields=violation.fields, holding_node_ids=violation.nodes_ids, branch=self.branch
        )

    def _should_implicitly_check_uniqueness(self, attr_schema: AttributeSchema, schema_filters: list[str]) -> bool:
        """Decide whether an attribute must be validated for uniqueness despite being absent from the user-provided filters.

        Optional attributes can carry a default value and computed attributes are populated after
        the request is submitted, so neither appears in the user-provided filter list but both must
        still be evaluated for uniqueness.
        """
        if attr_schema.name in schema_filters:
            return False
        if not attr_schema.unique:
            return False
        return bool(attr_schema.optional or attr_schema.computed_attribute)
