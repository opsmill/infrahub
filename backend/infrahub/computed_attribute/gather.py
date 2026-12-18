from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from prefect import task
from prefect.cache_policies import NONE
from prefect.logging import get_run_logger

from infrahub import log as infrahub_log
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreTransformPython as CoreTransformPythonNode
from infrahub.core.registry import registry
from infrahub.database import InfrahubDatabase  # noqa: TC001  needed for prefect flow
from infrahub.git.utils import get_repositories_commit_per_branch
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.execution import cached_parse
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.trigger.constants import TRIGGER_PLACEHOLDER_FIELD

from .models import (
    ComputedAttrJinja2TriggerDefinition,
    ComputedAttrPythonQueryTriggerDefinition,
    ComputedAttrPythonTriggerDefinition,
    PythonTransformComputedAttribute,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from infrahub.git.models import RepositoryData


async def gather_python_transform_attributes(
    db: InfrahubDatabase, branch_name: str, repositories: dict[str, RepositoryData] | None = None
) -> list[PythonTransformComputedAttribute]:
    log = infrahub_log.get_run_logger()
    schema_branch = registry.schema.get_schema_branch(name=branch_name)
    branch = registry.get_branch_from_registry(branch=branch_name)

    transform_attributes = schema_branch.computed_attributes.python_attributes_by_transform

    transform_keys = list(transform_attributes.keys())

    if not transform_keys:
        return []

    fields = {"id": None, "name": None, "repository": None, "query": None}
    transforms = await NodeManager.query(
        db=db,
        schema=CoreTransformPythonNode,
        branch=branch_name,
        fields=fields,
        filters={"name__values": transform_keys},
        prefetch_relationships=True,
    )

    # An attribute wires its transform by name or by id, so a key no name answered is tried as one.
    resolved_keys = {transform.name.value for transform in transforms}
    unresolved_keys = [key for key in transform_keys if key not in resolved_keys]
    if unresolved_keys:
        transforms_by_id = await NodeManager.query(
            db=db,
            schema=CoreTransformPythonNode,
            branch=branch_name,
            fields=fields,
            filters={"ids": unresolved_keys},
            prefetch_relationships=True,
        )
        known_ids = {transform.get_id() for transform in transforms}
        transforms.extend(transform for transform in transforms_by_id if transform.get_id() not in known_ids)
        resolved_keys.update(transform.get_id() for transform in transforms_by_id)

    for transform_key in transform_keys:
        if transform_key not in resolved_keys:
            log.warning(
                msg=f"The transform {transform_key} is assigned to a computed attribute but the transform could not be found on branch {branch_name}."
            )
    repositories = repositories or await get_repositories_commit_per_branch(db=db)
    graphql_params = await prepare_graphql_params(db=db, branch=branch)

    computed_attributes: list[PythonTransformComputedAttribute] = []
    for transform in transforms:
        repository = await transform.repository.get_peer(db=db, raise_on_error=True)
        query = await transform.query.get_peer(db=db, raise_on_error=True)
        query_analyzer = InfrahubGraphQLQueryAnalyzer(
            query=query.query.value,
            branch=branch,
            schema_branch=schema_branch,
            schema=graphql_params.schema,
            document=cached_parse(query.query.value),
        )
        attributes = list(transform_attributes.get(transform.name.value, []))
        if transform.get_id() != transform.name.value:
            attributes.extend(transform_attributes.get(transform.get_id(), []))
        for attribute in attributes:
            python_transform_computed_attribute = PythonTransformComputedAttribute(
                name=transform.name.value,
                transform_id=transform.get_id(),
                branch_name=branch_name,
                repository_id=repository.get_id(),
                repository_name=repository.name.value,
                repository_kind=repository.get_kind(),
                query_analyzer=query_analyzer,
                query_id=query.get_id(),
                computed_attribute=attribute,
            )
            python_transform_computed_attribute.populate_branch_commit(
                repository_data=repositories.get(repository.name.value)
            )
            if branch_name not in python_transform_computed_attribute.branch_commit:
                log.warning(
                    msg=(
                        f"Skipping computed attribute {transform.name.value}: no commit of repository "
                        f"{repository.name.value} found on branch {branch_name}, it may have been deleted."
                    )
                )
                continue
            computed_attributes.append(python_transform_computed_attribute)

    return computed_attributes


@task(
    name="gather-trigger-computed-attribute-jinja2",
    cache_policy=NONE,
)
async def gather_trigger_computed_attribute_jinja2(
    db: InfrahubDatabase | None = None,  # noqa: ARG001 Needed to have a common function signature for gathering functions
) -> list[ComputedAttrJinja2TriggerDefinition]:
    log = get_run_logger()

    # Build a list of all branches to process based on which branch is different from main
    branches_with_diff_from_main = registry.get_altered_schema_branches()
    branches_to_process: list[tuple[str, list[str]]] = [(branch, []) for branch in branches_with_diff_from_main]
    branches_to_process.append((registry.default_branch, branches_with_diff_from_main))

    triggers: list[ComputedAttrJinja2TriggerDefinition] = []

    for branch_scope, branches_out_of_scope in branches_to_process:
        schema_branch = registry.schema.get_schema_branch(name=branch_scope)
        mapping = schema_branch.computed_attributes.get_jinja2_trigger_nodes()

        log.info(f"Generating {len(mapping)} Jinja2 trigger for {branch_scope} (except {branches_out_of_scope})")

        for computed_attribute, trigger_nodes in mapping.items():
            for trigger_node in trigger_nodes:
                effective_trigger = trigger_node
                if trigger_node.targets_self:
                    # Self-targeting triggers use placeholder fields so they never match real
                    # NodeUpdatedEvents. The trigger definition still exists for schema-change
                    # detection in the setup flow. This matches the HFID and display label pattern.
                    effective_trigger = trigger_node.model_copy(
                        update={"attributes": [TRIGGER_PLACEHOLDER_FIELD], "relationships": []}
                    )
                trigger = ComputedAttrJinja2TriggerDefinition.from_computed_attribute(
                    branch=branch_scope,
                    computed_attribute=computed_attribute,
                    trigger_node=effective_trigger,
                    branches_out_of_scope=branches_out_of_scope,
                )
                triggers.append(trigger)

    return triggers


def _divergent_branches(
    indexes: Iterable[dict[str, PythonTransformComputedAttribute]], altered_schema_branches: list[str]
) -> set[str]:
    """The branches that answer for themselves across every Python automation of this gather.

    A branch diverges when its schema differs from the default branch, or when a repository
    holding one of its transforms sits on another commit. Read once for the whole gather, because
    a branch can repoint an attribute at another transform: it then shares no index entry with the
    default branch, which would otherwise never learn it has to step aside for it.
    """
    divergent = set(altered_schema_branches)
    for branches in indexes:
        default = branches.get(registry.default_branch)
        if default is None:
            continue
        divergent.update(
            branch_name
            for branch_name, item in branches.items()
            if branch_name != registry.default_branch and item.repository_commit != default.repository_commit
        )
    return divergent


def _branch_scopes(
    branches: dict[str, PythonTransformComputedAttribute], divergent_branches: set[str]
) -> list[tuple[str, list[str]]]:
    """Which branch each automation is built for, and the branches it must not answer for.

    A divergent branch owns the automations of what it declares, and the default-branch one steps
    aside for every divergent branch, not only for the ones sharing this entry. Ownership and
    exclusion read the same set, so stepping aside never leaves a branch uncovered. The
    default-branch automation covers every other branch, the ones created after this gather
    included.
    """
    if registry.default_branch not in branches:
        return [(branch_name, []) for branch_name in branches]

    owning_branches = [branch_name for branch_name in branches if branch_name in divergent_branches]

    scopes: list[tuple[str, list[str]]] = [(branch_name, []) for branch_name in owning_branches]
    scopes.append((registry.default_branch, sorted(divergent_branches)))
    return scopes


@task(
    name="gather-trigger-computed-attribute-python",
    cache_policy=NONE,
)
async def gather_trigger_computed_attribute_python(
    db: InfrahubDatabase,
) -> tuple[list[ComputedAttrPythonTriggerDefinition], list[ComputedAttrPythonQueryTriggerDefinition]]:
    triggers_python = []
    triggers_python_query = []

    repositories = await get_repositories_commit_per_branch(db=db)
    altered_schema_branches = registry.get_altered_schema_branches()

    # Keyed by attribute and by transform: an attribute gets its own owner automation even when it
    # shares a transform, and a branch that repoints the attribute keeps a definition of its own.
    by_attribute: dict[tuple[str, str], dict[str, PythonTransformComputedAttribute]] = defaultdict(dict)
    by_transform: dict[str, dict[str, PythonTransformComputedAttribute]] = defaultdict(dict)
    for branch in list(registry.branch.values()):
        if branch.is_global:
            continue

        computed_attributes = await gather_python_transform_attributes(
            db=db, branch_name=branch.name, repositories=repositories
        )
        for computed_attribute in computed_attributes:
            key = (computed_attribute.computed_attribute.key_name, computed_attribute.name)
            by_attribute[key][branch.name] = computed_attribute
            # Any attribute of the transform will do: they share its query analyzer.
            by_transform[computed_attribute.name][branch.name] = computed_attribute

    divergent_branches = _divergent_branches(by_attribute.values(), altered_schema_branches)

    for branches in by_attribute.values():
        for branch_scope, branches_out_of_scope in _branch_scopes(branches, divergent_branches):
            triggers_python.append(
                ComputedAttrPythonTriggerDefinition.from_object(
                    computed_attribute=branches[branch_scope],
                    branch=branch_scope,
                    branches_out_of_scope=branches_out_of_scope,
                )
            )

    for branches in by_transform.values():
        for branch_scope, branches_out_of_scope in _branch_scopes(branches, divergent_branches):
            computed_attribute = branches[branch_scope]
            for kind, access in computed_attribute.query_analyzer.query_report.requested_read.items():
                if not access.fields:
                    # A kind reached through a generic relationship is reported for every member,
                    # even the ones the query reads no field from. Such a trigger would get no
                    # field filter and fire on every update to that kind.
                    continue

                triggers_python_query.append(
                    ComputedAttrPythonQueryTriggerDefinition.from_object(
                        kind=kind,
                        computed_attribute=computed_attribute,
                        branch=branch_scope,
                        branches_out_of_scope=branches_out_of_scope,
                    )
                )

    return triggers_python, triggers_python_query
