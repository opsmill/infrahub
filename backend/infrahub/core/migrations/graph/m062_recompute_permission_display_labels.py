from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub_sdk.template.exceptions import JinjaTemplateError
from rich.progress import Progress, TaskID

from infrahub.computed_attribute.jinja2 import InfrahubJinja2Template
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import GLOBAL_BRANCH_NAME, PermissionAppliesTo
from infrahub.core.initialization import get_root_node
from infrahub.core.migrations.query.update_attribute_values import UpdateAttributeValuesQuery
from infrahub.core.migrations.shared import (
    MigrationInput,
    MigrationRequiringRebase,
    MigrationResult,
)
from infrahub.core.query import Query, QueryType
from infrahub.core.schema.definitions.core.permission import core_global_permission, core_object_permission

from .load_schema_branch import get_or_load_schema_branch

if TYPE_CHECKING:
    from rich.console import Console

    from infrahub.core.schema import AttributeSchema
    from infrahub.database import InfrahubDatabase


@dataclass
class GlobalPermissionAttributes:
    """Attributes for a GlobalPermission node."""

    node_uuid: str
    action: str | None
    decision: int | None


@dataclass
class ObjectPermissionAttributes:
    """Attributes for an ObjectPermission node."""

    node_uuid: str
    namespace: str | None
    name: str | None
    action: str | None
    decision: int | None


class GetGlobalPermissionAttributesQuery(Query):
    """Get GlobalPermission nodes with their attribute values for computing display_label."""

    name = "get_global_permission_attributes"
    type = QueryType.READ
    insert_return = False

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params = {"branch_names": [GLOBAL_BRANCH_NAME]}

        query = """
MATCH (n:Node {kind: "CoreGlobalPermission"})-[e:IS_PART_OF]->(:Root)
WHERE e.branch IN $branch_names
AND e.status = "active"
AND e.to IS NULL
AND NOT exists((n)-[:IS_PART_OF {branch: e.branch, status: "deleted"}]->(:Root))
WITH DISTINCT n
// Get action attribute value
CALL (n) {
    MATCH (n)-[ha:HAS_ATTRIBUTE]->(action_attr:Attribute {name: "action"})
    WHERE ha.branch IN $branch_names AND ha.status = "active" AND ha.to IS NULL
    MATCH (action_attr)-[hv:HAS_VALUE]->(action_val:AttributeValue)
    WHERE hv.branch IN $branch_names AND hv.status = "active" AND hv.to IS NULL
    RETURN action_val.value AS action_value
}
// Get decision attribute value
CALL (n) {
    MATCH (n)-[ha:HAS_ATTRIBUTE]->(decision_attr:Attribute {name: "decision"})
    WHERE ha.branch IN $branch_names AND ha.status = "active" AND ha.to IS NULL
    MATCH (decision_attr)-[hv:HAS_VALUE]->(decision_val:AttributeValue)
    WHERE hv.branch IN $branch_names AND hv.status = "active" AND hv.to IS NULL
    RETURN decision_val.value AS decision_value
}
RETURN n.uuid AS node_uuid, action_value, decision_value
        """
        self.add_to_query(query)
        self.return_labels = ["node_uuid", "action_value", "decision_value"]

    def get_permission_results(self) -> list[GlobalPermissionAttributes]:
        """Return results as GlobalPermissionAttributes dataclasses."""
        return [
            GlobalPermissionAttributes(
                node_uuid=result.get_as_type("node_uuid", return_type=str),
                action=result.get_as_str("action_value"),
                decision=result.get_as_type("decision_value", return_type=int),
            )
            for result in self.get_results()
        ]


class GetObjectPermissionAttributesQuery(Query):
    """Get ObjectPermission nodes with their attribute values for computing display_label (default branch)."""

    name = "get_object_permission_attributes"
    type = QueryType.READ
    insert_return = False

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params = {"branch_names": [registry.default_branch]}

        query = """
MATCH (n:Node {kind: "CoreObjectPermission"})-[e:IS_PART_OF]->(:Root)
WHERE e.branch IN $branch_names
AND e.status = "active"
AND e.to IS NULL
AND NOT exists((n)-[:IS_PART_OF {branch: e.branch, status: "deleted"}]->(:Root))
WITH DISTINCT n
// Get namespace attribute value
CALL (n) {
    MATCH (n)-[ha:HAS_ATTRIBUTE]->(ns_attr:Attribute {name: "namespace"})
    WHERE ha.branch IN $branch_names AND ha.status = "active" AND ha.to IS NULL
    MATCH (ns_attr)-[hv:HAS_VALUE]->(ns_val:AttributeValue)
    WHERE hv.branch IN $branch_names AND hv.status = "active" AND hv.to IS NULL
    RETURN ns_val.value AS namespace_value
}
// Get name attribute value
CALL (n) {
    MATCH (n)-[ha:HAS_ATTRIBUTE]->(name_attr:Attribute {name: "name"})
    WHERE ha.branch IN $branch_names AND ha.status = "active" AND ha.to IS NULL
    MATCH (name_attr)-[hv:HAS_VALUE]->(name_val:AttributeValue)
    WHERE hv.branch IN $branch_names AND hv.status = "active" AND hv.to IS NULL
    RETURN name_val.value AS name_value
}
// Get action attribute value
CALL (n) {
    MATCH (n)-[ha:HAS_ATTRIBUTE]->(action_attr:Attribute {name: "action"})
    WHERE ha.branch IN $branch_names AND ha.status = "active" AND ha.to IS NULL
    MATCH (action_attr)-[hv:HAS_VALUE]->(action_val:AttributeValue)
    WHERE hv.branch IN $branch_names AND hv.status = "active" AND hv.to IS NULL
    RETURN action_val.value AS action_value
}
// Get decision attribute value
CALL (n) {
    MATCH (n)-[ha:HAS_ATTRIBUTE]->(decision_attr:Attribute {name: "decision"})
    WHERE ha.branch IN $branch_names AND ha.status = "active" AND ha.to IS NULL
    MATCH (decision_attr)-[hv:HAS_VALUE]->(decision_val:AttributeValue)
    WHERE hv.branch IN $branch_names AND hv.status = "active" AND hv.to IS NULL
    RETURN decision_val.value AS decision_value
}
RETURN n.uuid AS node_uuid, namespace_value, name_value, action_value, decision_value
        """
        self.add_to_query(query)
        self.return_labels = ["node_uuid", "namespace_value", "name_value", "action_value", "decision_value"]

    def get_permission_results(self) -> list[ObjectPermissionAttributes]:
        """Return results as ObjectPermissionAttributes dataclasses."""
        return [
            ObjectPermissionAttributes(
                node_uuid=result.get_as_type("node_uuid", return_type=str),
                namespace=result.get_as_str("namespace_value"),
                name=result.get_as_str("name_value"),
                action=result.get_as_str("action_value"),
                decision=result.get_as_type("decision_value", return_type=int),
            )
            for result in self.get_results()
        ]


class GetObjectPermissionAttributesBranchQuery(Query):
    """Get ObjectPermission nodes with their attribute values on a non-default branch."""

    name = "get_object_permission_attributes_branch"
    type = QueryType.READ
    insert_return = False

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        branch_filter_r, branch_filter_params_r = self.branch.get_query_filter_path(
            at=self.at, variable_name="r", params_prefix="r_"
        )
        branch_filter_r2, branch_filter_params_r2 = self.branch.get_query_filter_path(
            at=self.at, variable_name="r2", params_prefix="r2_"
        )
        self.params = {**branch_filter_params_r, **branch_filter_params_r2}

        query = """
MATCH (n:Node {kind: "CoreObjectPermission"})
CALL (n) {
    MATCH (n)-[r:IS_PART_OF]->(:Root)
    WHERE %(branch_filter_r)s
    RETURN r AS is_part_of_e
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
}
WITH n, is_part_of_e
WHERE is_part_of_e.status = "active"
// Get namespace attribute value
CALL (n) {
    MATCH (n)-[r:HAS_ATTRIBUTE]->(ns_attr:Attribute {name: "namespace"})
    WHERE %(branch_filter_r)s
    WITH ns_attr, r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
    WITH ns_attr, r
    WHERE r.status = "active"
    MATCH (ns_attr)-[r2:HAS_VALUE]->(ns_val:AttributeValue)
    WHERE %(branch_filter_r2)s
    WITH ns_val, r2
    ORDER BY r2.branch_level DESC, r2.from DESC, r2.status ASC
    LIMIT 1
    WITH ns_val, r2
    WHERE r2.status = "active"
    RETURN ns_val.value AS namespace_value
}
// Get name attribute value
CALL (n) {
    MATCH (n)-[r:HAS_ATTRIBUTE]->(name_attr:Attribute {name: "name"})
    WHERE %(branch_filter_r)s
    WITH name_attr, r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
    WITH name_attr, r
    WHERE r.status = "active"
    MATCH (name_attr)-[r2:HAS_VALUE]->(name_val:AttributeValue)
    WHERE %(branch_filter_r2)s
    WITH name_val, r2
    ORDER BY r2.branch_level DESC, r2.from DESC, r2.status ASC
    LIMIT 1
    WITH name_val, r2
    WHERE r2.status = "active"
    RETURN name_val.value AS name_value
}
// Get action attribute value
CALL (n) {
    MATCH (n)-[r:HAS_ATTRIBUTE]->(action_attr:Attribute {name: "action"})
    WHERE %(branch_filter_r)s
    WITH action_attr, r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
    WITH action_attr, r
    WHERE r.status = "active"
    MATCH (action_attr)-[r2:HAS_VALUE]->(action_val:AttributeValue)
    WHERE %(branch_filter_r2)s
    WITH action_val, r2
    ORDER BY r2.branch_level DESC, r2.from DESC, r2.status ASC
    LIMIT 1
    WITH action_val, r2
    WHERE r2.status = "active"
    RETURN action_val.value AS action_value
}
// Get decision attribute value
CALL (n) {
    MATCH (n)-[r:HAS_ATTRIBUTE]->(decision_attr:Attribute {name: "decision"})
    WHERE %(branch_filter_r)s
    WITH decision_attr, r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
    WITH decision_attr, r
    WHERE r.status = "active"
    MATCH (decision_attr)-[r2:HAS_VALUE]->(decision_val:AttributeValue)
    WHERE %(branch_filter_r2)s
    WITH decision_val, r2
    ORDER BY r2.branch_level DESC, r2.from DESC, r2.status ASC
    LIMIT 1
    WITH decision_val, r2
    WHERE r2.status = "active"
    RETURN decision_val.value AS decision_value
}
RETURN n.uuid AS node_uuid, namespace_value, name_value, action_value, decision_value
        """ % {"branch_filter_r": branch_filter_r, "branch_filter_r2": branch_filter_r2}

        self.add_to_query(query)
        self.return_labels = ["node_uuid", "namespace_value", "name_value", "action_value", "decision_value"]

    def get_permission_results(self) -> list[ObjectPermissionAttributes]:
        """Return results as ObjectPermissionAttributes dataclasses."""
        return [
            ObjectPermissionAttributes(
                node_uuid=result.get_as_type("node_uuid", return_type=str),
                namespace=result.get_as_str("namespace_value"),
                name=result.get_as_str("name_value"),
                action=result.get_as_str("action_value"),
                decision=result.get_as_type("decision_value", return_type=int),
            )
            for result in self.get_results()
        ]


class Migration062(MigrationRequiringRebase):
    """Recompute display_label for all permission nodes (CoreObjectPermission and CoreGlobalPermission)."""

    name: str = "062_recompute_permission_display_labels"
    description: str = "N/A"
    minimum_version: int = 61
    update_batch_size: int = 1000

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()

    async def _compute_object_permission_display_labels(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        attribute_schema: AttributeSchema,
        console: Console,
        progress: Progress | None = None,
        update_task: TaskID | None = None,
    ) -> None:
        """Compute and update display_label for ObjectPermission nodes."""
        if not core_object_permission.display_label:
            return

        query: GetObjectPermissionAttributesQuery | GetObjectPermissionAttributesBranchQuery
        if branch.is_default:
            query = await GetObjectPermissionAttributesQuery.init(db=db)
        else:
            query = await GetObjectPermissionAttributesBranchQuery.init(db=db, branch=branch)
        await query.execute(db=db)
        results = query.get_permission_results()

        if not results:
            return

        values_by_id: dict[str, str] = {}
        jinja_template = InfrahubJinja2Template(template=core_object_permission.display_label)

        for row in results:
            if row.namespace is None or row.name is None or row.action is None or row.decision is None:
                continue

            variables = {
                "namespace__value": row.namespace,
                "name__value": row.name,
                "action__value": row.action,
                "decision__value": row.decision,
                "applies_to__value": PermissionAppliesTo.ALL_OBJECTS.value,
            }

            try:
                rendered = await jinja_template.render(variables=variables)
                if rendered is not None:
                    values_by_id[row.node_uuid] = rendered
            except JinjaTemplateError as exc:
                console.log(f"[yellow]Warning: Failed to render display_label for node {row.node_uuid}: {exc}[/yellow]")
                continue

        if values_by_id:
            for offset in range(0, len(values_by_id), self.update_batch_size):
                batch_ids = list(values_by_id.keys())[offset : offset + self.update_batch_size]
                batch_map = {k: values_by_id[k] for k in batch_ids}

                update_query = await UpdateAttributeValuesQuery.init(
                    db=db, branch=branch, attribute_schema=attribute_schema, values_by_id_map=batch_map
                )
                await update_query.execute(db=db)

                if progress is not None and update_task is not None:
                    progress.update(update_task, advance=len(batch_ids))

    async def _compute_global_permission_display_labels(
        self,
        db: InfrahubDatabase,
        attribute_schema: AttributeSchema,
        console: Console,
        progress: Progress | None = None,
        update_task: TaskID | None = None,
    ) -> None:
        """Compute and update display_label for GlobalPermission nodes (branch-agnostic)."""
        if not core_global_permission.display_label:
            return

        query = await GetGlobalPermissionAttributesQuery.init(db=db)
        await query.execute(db=db)
        results = query.get_permission_results()

        if not results:
            return

        values_by_id: dict[str, str] = {}
        jinja_template = InfrahubJinja2Template(template=core_global_permission.display_label)

        for row in results:
            if row.action is None or row.decision is None:
                continue

            variables = {"action__value": row.action, "decision__value": row.decision}

            try:
                rendered = await jinja_template.render(variables=variables)
                if rendered is not None:
                    values_by_id[row.node_uuid] = rendered
            except JinjaTemplateError as exc:
                console.log(f"[yellow]Warning: Failed to render display_label for node {row.node_uuid}: {exc}[/yellow]")
                continue

        if values_by_id:
            global_branch = await Branch.get_by_name(db=db, name=GLOBAL_BRANCH_NAME)
            for offset in range(0, len(values_by_id), self.update_batch_size):
                batch_ids = list(values_by_id.keys())[offset : offset + self.update_batch_size]
                batch_map = {k: values_by_id[k] for k in batch_ids}

                update_query = await UpdateAttributeValuesQuery.init(
                    db=db, branch=global_branch, attribute_schema=attribute_schema, values_by_id_map=batch_map
                )
                await update_query.execute(db=db)

                if progress is not None and update_task is not None:
                    progress.update(update_task, advance=len(batch_ids))

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        console = migration_input.console
        db = migration_input.db

        root_node = await get_root_node(db=db, initialize=False)
        default_branch_name = root_node.default_branch
        default_branch = await Branch.get_by_name(db=db, name=default_branch_name)

        schema_branch = await get_or_load_schema_branch(db=db, branch=default_branch)
        base_node_schema = schema_branch.get("SchemaNode", duplicate=False)
        display_label_attribute_schema = base_node_schema.get_attribute("display_label")

        obj_count_query = await GetObjectPermissionAttributesQuery.init(db=db)
        await obj_count_query.execute(db=db)
        obj_permission_count = len(obj_count_query.get_permission_results())

        global_count_query = await GetGlobalPermissionAttributesQuery.init(db=db)
        await global_count_query.execute(db=db)
        global_permission_count = len(global_count_query.get_permission_results())

        total_count = obj_permission_count + global_permission_count

        try:
            with Progress(console=migration_input.console) as progress:
                if total_count > 0:
                    update_task = progress.add_task(
                        f"Recomputing display_label for {total_count} permissions", total=total_count
                    )

                    await self._compute_object_permission_display_labels(
                        db=db,
                        branch=default_branch,
                        attribute_schema=display_label_attribute_schema,
                        console=console,
                        progress=progress,
                        update_task=update_task,
                    )
                    await self._compute_global_permission_display_labels(
                        db=db,
                        attribute_schema=display_label_attribute_schema,
                        console=console,
                        progress=progress,
                        update_task=update_task,
                    )

        # Migration contract: failures become MigrationResult errors; the runner reports them and halts
        except Exception as exc:  # noqa: BLE001
            error_msg = str(exc) or f"{type(exc).__name__}: {exc!r}"
            return MigrationResult(errors=[error_msg])

        return MigrationResult()

    async def execute_against_branch(self, migration_input: MigrationInput, branch: Branch) -> MigrationResult:
        """Execute migration on non-default branches (only ObjectPermission, GlobalPermission is branch-agnostic)."""
        console = migration_input.console
        db = migration_input.db

        schema_branch = await get_or_load_schema_branch(db=db, branch=branch)
        base_node_schema = schema_branch.get("SchemaNode", duplicate=False)
        display_label_attribute_schema = base_node_schema.get_attribute("display_label")

        try:
            await self._compute_object_permission_display_labels(
                db=db, branch=branch, attribute_schema=display_label_attribute_schema, console=console
            )
        # Migration contract: failures become MigrationResult errors; the runner reports them and halts
        except Exception as exc:  # noqa: BLE001
            error_msg = str(exc) or f"{type(exc).__name__}: {exc!r}"
            return MigrationResult(errors=[error_msg])

        return MigrationResult()
