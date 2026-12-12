# Measurements for the node construction cost research

The result files in this directory are the outputs that [research.md](../research.md) uses. The table in
[What was measured and how](../research.md#what-was-measured-and-how) says what each file contains.
The call trees of the sampling profile (`tree_*.txt`) are not kept, because each one is larger than
100 kB.

## How to run the harness again

The harness is an extended copy of the [baseline harness](../../draft-read-path-baseline/README.md). It
needs the fixtures of the backend tests, a Docker daemon, and `pyinstrument`, which is not a
dependency of the project. The source is kept in this file and not as a Python file for that reason.

- Copy the source below to a temporary file in `backend/tests/benchmark/`.
- Run the command below from the root of the repository.
- Delete the temporary file after the run.

```bash
PROFILE_OUTPUT=<path of a JSON file> PROFILE_NBR_NODES=1000 INFRAHUB_LOG_LEVEL=CRITICAL \
  uv run --with pyinstrument pytest -q backend/tests/benchmark/<temporary file> --dist=no -p no:cacheprovider
```

## Source of the extended harness

```python
"""Temporary profiling harness for node construction cost, not meant to be committed."""

import gc
import json
import os
import statistics
import time
import tracemalloc
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from neo4j.graph import Relationship as Neo4jRelationship
from pyinstrument import Profiler

from infrahub.core import registry
from infrahub.core.attribute import BaseAttribute
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind, PermissionLevel
from infrahub.core.initialization import create_default_branch, create_global_branch, create_root_node
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.property import NodePropertyMixin
from infrahub.core.query import QueryResult
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.graphql import graphql
from tests.test_data.dataset04 import load_data

NBR_NODES = int(os.getenv("PROFILE_NBR_NODES", "1000"))
NBR_WARMUP = 2
NBR_RUNS = int(os.getenv("PROFILE_NBR_RUNS", "5"))
NBR_ROUNDS = int(os.getenv("PROFILE_NBR_ROUNDS", "5"))
OUTPUT = Path(os.environ["PROFILE_OUTPUT"])
TREE_DIR = OUTPUT.parent

RESULTS: dict[str, Any] = {}


def save() -> None:
    OUTPUT.write_text(json.dumps(RESULTS, indent=2))


def frame_key(frame: Any) -> str:
    file_path = frame.file_path or ""
    short = file_path.split("site-packages/")[-1].split("/backend/")[-1]
    class_name = getattr(frame, "class_name", None)
    function = f"{class_name}.{frame.function}" if class_name else frame.function
    return f"{short}:{function}"


def walk(frame: Any, ancestors: list[str], inclusive: dict[str, float], deepcopy_callers: dict[str, float]) -> None:
    if frame.is_synthetic:
        return
    key = frame_key(frame)
    if key not in ancestors:
        inclusive[key] += frame.time
    if key.endswith("copy.py:deepcopy") and not any(item.endswith("copy.py:deepcopy") for item in ancestors):
        callers = [item for item in ancestors if "copy.py" not in item][-4:]
        deepcopy_callers[" > ".join(callers)] += frame.time
    ancestors.append(key)
    for child in frame.children:
        walk(child, ancestors, inclusive, deepcopy_callers)
    ancestors.pop()


async def profile(name: str, run: Callable[[], Awaitable[Any]], runs: int = NBR_RUNS) -> None:
    for _ in range(NBR_WARMUP):
        await run()
    profiler = Profiler(interval=0.0005, async_mode="disabled")
    profiler.start()
    for _ in range(runs):
        await run()
    profiler.stop()
    session = profiler.last_session
    root = session.root_frame()
    inclusive: dict[str, float] = defaultdict(float)
    deepcopy_callers: dict[str, float] = defaultdict(float)
    walk(root, [], inclusive, deepcopy_callers)
    total = root.time
    RESULTS.setdefault("profiles", {})[name] = {
        "total_sampled_seconds": total,
        "inclusive_percent": {
            key: round(value / total * 100, 2)
            for key, value in sorted(inclusive.items(), key=lambda item: -item[1])
            if value / total >= 0.004
        },
        "deepcopy_callers_percent": {
            key: round(value / total * 100, 2) for key, value in sorted(deepcopy_callers.items(), key=lambda i: -i[1])
        },
    }
    slug = "".join(char if char.isalnum() else "_" for char in name)
    (TREE_DIR / f"tree_{slug}.txt").write_text(
        profiler.output_text(unicode=False, color=False, show_all=True, timeline=False)
    )
    save()


async def cpu_per_run(run: Callable[[], Awaitable[Any]], runs: int) -> float:
    gc.collect()
    start = time.process_time()
    for _ in range(runs):
        await run()
    return (time.process_time() - start) / runs * 1000


# ----------------------------------------------------------------------------------------
# What-if patches. None of them is production code, each one estimates the gain of one change.
# ----------------------------------------------------------------------------------------
@contextmanager
def patched(monkeypatch: pytest.MonkeyPatch, patches: list[tuple[Any, str, Any]]) -> Iterator[None]:
    with monkeypatch.context() as context:
        for target, name, value in patches:
            context.setattr(target, name, value)
        yield


def fast_init_node_property_mixin(self: Any, kwargs: dict | None = None) -> None:
    values = self.__dict__
    values["_source"] = None
    values["source_id"] = None
    values["_clear_source"] = False
    values["_owner"] = None
    values["owner_id"] = None
    values["_clear_owner"] = False
    if not kwargs:
        return
    for node in ("source", "owner"):
        value = kwargs.get(node)
        if value is not None:
            setattr(self, node, value)
        value_id = kwargs.get(f"{node}_id")
        if value_id is not None:
            values[f"{node}_id"] = value_id


def fast_set_node_property(self: Any, name: str, value: Any) -> None:
    values = self.__dict__
    if value is None:
        values[f"_{name}"] = None
        values[f"{name}_id"] = None
    elif isinstance(value, (str, UUID)):
        values[f"{name}_id"] = value
        values[f"_{name}"] = None
    elif isinstance(value, dict) and "id" in value:
        values[f"{name}_id"] = value["id"]
        values[f"_{name}"] = None
    elif hasattr(value, "_schema"):
        values[f"_{name}"] = value
        values[f"{name}_id"] = getattr(value, "id", None)
    else:
        raise ValueError("Unable to process the node property")


def fast_query_result_init(self: QueryResult, data: list, labels: list[str]) -> None:
    self.data = data
    self.labels = labels
    self.permission_score = PermissionLevel.DEFAULT
    branch_score = 0
    time_score = 0
    has_deleted_rels = False
    for item in data:
        if isinstance(item, Neo4jRelationship):
            properties = item._properties
            branch_level = properties.get("branch_level")
            if branch_level:
                branch_score += branch_level
            if properties.get("branch"):
                time_score += 1 if properties.get("to") else 2
            if properties.get("status") == "deleted":
                has_deleted_rels = True
    self.branch_score = branch_score
    self.time_score = time_score
    self.has_deleted_rels = has_deleted_rels


def no_validate(cls: Any, value: Any, name: str, schema: Any) -> bool:  # noqa: ARG001
    return True


async def requested_only_attributes(
    self: Node, fields: dict, db: Any, process_pools: bool, pooled_attributes: list, template_pools: Any = None
) -> list:
    if not self._existing:
        return await ORIGINAL_PROCESS_FIELDS_ATTRIBUTES(
            self,
            fields=fields,
            db=db,
            process_pools=process_pools,
            pooled_attributes=pooled_attributes,
            template_pools=template_pools,
        )
    for attr_schema in self._schema.attributes:
        if attr_schema.name not in fields:
            continue
        self._attributes.append(attr_schema.name)
        setattr(
            self,
            attr_schema.name,
            await self._generate_attribute_default(
                db=db, name=attr_schema.name, schema=attr_schema, data=fields.get(attr_schema.name)
            ),
        )
    return []


async def requested_only_relationships(self: Node, fields: dict, db: Any) -> list:
    if not self._existing:
        return await ORIGINAL_PROCESS_FIELDS_RELATIONSHIPS(self, fields=fields, db=db)
    return []


ORIGINAL_PROCESS_FIELDS_ATTRIBUTES = Node._process_fields_attributes
ORIGINAL_PROCESS_FIELDS_RELATIONSHIPS = Node._process_fields_relationships

PROPERTY_PATCHES = [
    (NodePropertyMixin, "_init_node_property_mixin", fast_init_node_property_mixin),
    (NodePropertyMixin, "_set_node_property", fast_set_node_property),
]
QUERY_RESULT_PATCHES = [(QueryResult, "__init__", fast_query_result_init)]
VALIDATE_PATCHES = [(BaseAttribute, "validate", classmethod(no_validate))]
REQUESTED_ONLY_PATCHES = [
    (Node, "_process_fields_attributes", requested_only_attributes),
    (Node, "_process_fields_relationships", requested_only_relationships),
]


@pytest.fixture(scope="module")
async def reset_environment(db: InfrahubDatabase) -> None:
    registry.delete_all()
    await delete_all_nodes(db=db)
    await create_root_node(db=db)


@pytest.fixture(scope="module")
async def default_branch(reset_environment: None, db: InfrahubDatabase) -> Branch:
    branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema = SchemaManager()
    return branch


@pytest.fixture(scope="module")
async def register_default_schema(db: InfrahubDatabase, default_branch: Branch) -> SchemaBranch:
    schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.process()
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
    return schema_branch


@pytest.fixture(scope="module")
async def dataset(db: InfrahubDatabase, default_branch: Branch, register_default_schema: SchemaBranch) -> None:
    await load_data(db=db, nbr_query=NBR_NODES)


QUERY_ATTRIBUTES = """
query {
    CoreGraphQLQuery {
        count
        edges { node { id display_label name { value } query { value } } }
    }
}
"""

QUERY_ATTRIBUTES_NO_LABEL = """
query {
    CoreGraphQLQuery {
        count
        edges { node { id name { value } query { value } } }
    }
}
"""

QUERY_RELATIONSHIPS = """
query {
    CoreGraphQLQuery {
        count
        edges {
            node {
                id
                display_label
                name { value }
                repository { node { id name { value } } }
                tags { edges { node { id display_label } } }
            }
        }
    }
}
"""


def census() -> Counter:
    gc.collect()
    return Counter(type(item).__qualname__ for item in gc.get_objects())


@pytest.mark.timeout(7200)
async def test_profile_node_construction(  # noqa: PLR0915
    db: InfrahubDatabase,
    default_branch: Branch,
    dataset: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    schema = registry.schema.get_node_schema(name=InfrahubKind.GRAPHQLQUERY, branch=default_branch)
    RESULTS["schema"] = {
        "kind": schema.kind,
        "attributes": [attribute.name for attribute in schema.attributes],
        "relationships": [relationship.name for relationship in schema.relationships],
        "display_label": schema.display_label,
        "human_friendly_id": schema.human_friendly_id,
        "nbr_nodes": NBR_NODES,
    }
    save()

    def graphql_run(source: str) -> Callable[[], Awaitable[Any]]:
        async def _run() -> None:
            result = await graphql(
                schema=gql_params.schema,
                source=source,
                context_value=gql_params.context,
                root_value=None,
                variable_values={},
            )
            assert result.errors is None, result.errors
            assert len(result.data["CoreGraphQLQuery"]["edges"]) == NBR_NODES

        return _run

    async def node_manager_query() -> None:
        nodes = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch)
        assert len(nodes) == NBR_NODES

    fields_two_attributes = {"id": None, "display_label": None, "name": {"value": None}, "query": {"value": None}}

    async def node_manager_query_fields() -> None:
        nodes = await NodeManager.query(
            db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch, fields=dict(fields_two_attributes)
        )
        assert len(nodes) == NBR_NODES

    graphql_attributes = graphql_run(QUERY_ATTRIBUTES)
    graphql_attributes_no_label = graphql_run(QUERY_ATTRIBUTES_NO_LABEL)
    graphql_relationships = graphql_run(QUERY_RELATIONSHIPS)

    # ------------------------------------------------------------------------------------
    # 1. Objects retained per node
    # ------------------------------------------------------------------------------------
    for label, fields in (("all attributes", None), ("two attributes requested", fields_two_attributes)):
        await node_manager_query()
        before = census()
        tracemalloc.start()
        snapshot_before = tracemalloc.take_snapshot()
        nodes = await NodeManager.query(
            db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch, fields=dict(fields) if fields else None
        )
        gc.collect()
        snapshot_after = tracemalloc.take_snapshot()
        tracemalloc.stop()
        after = census()
        diff = {name: count - before.get(name, 0) for name, count in after.items() if count - before.get(name, 0)}
        stats = snapshot_after.compare_to(snapshot_before, "filename")
        blocks = sum(stat.count_diff for stat in stats)
        size = sum(stat.size_diff for stat in stats)
        first = nodes[0]
        RESULTS.setdefault("retained_objects", {})[label] = {
            "nodes": len(nodes),
            "gc_tracked_objects_per_node_by_type": {
                name: round(count / len(nodes), 2)
                for name, count in sorted(diff.items(), key=lambda item: -abs(item[1]))
                if abs(count) >= len(nodes) / 2
            },
            "gc_tracked_objects_per_node": round(sum(diff.values()) / len(nodes), 1),
            "memory_blocks_per_node": round(blocks / len(nodes), 1),
            "bytes_per_node": round(size / len(nodes)),
            "attributes_built_on_first_node": len(first._attributes),
            "relationship_managers_built_on_first_node": len(first._relationships),
            "instance_attributes_of_one_attribute": sorted(vars(first.get_attribute("name")).keys()),
            "memory_blocks_per_node_by_file": {
                str(stat.traceback[0].filename).split("site-packages/")[-1].split("/backend/")[-1]: round(
                    stat.count_diff / len(nodes), 1
                )
                for stat in sorted(stats, key=lambda item: -item.count_diff)[:12]
            },
        }
        del nodes, first
        save()

    # ------------------------------------------------------------------------------------
    # 2. Where the time goes, with callers
    # ------------------------------------------------------------------------------------
    await profile("graphql list attributes only", graphql_attributes)
    await profile("graphql list with relationships", graphql_relationships)
    await profile("NodeManager.query all attributes", node_manager_query)

    # ------------------------------------------------------------------------------------
    # 3. What-if experiments, interleaved with the baseline
    # ------------------------------------------------------------------------------------
    workflows: dict[str, Callable[[], Awaitable[Any]]] = {
        "graphql list attributes only": graphql_attributes,
        "graphql list attributes only, no display_label": graphql_attributes_no_label,
        "graphql list with relationships": graphql_relationships,
        "NodeManager.query all attributes": node_manager_query,
        "NodeManager.query two attributes requested": node_manager_query_fields,
    }
    variants: dict[str, list[tuple[Any, str, Any]]] = {
        "baseline": [],
        "property mixin without setattr and union isinstance": PROPERTY_PATCHES,
        "query result scored in one pass": QUERY_RESULT_PATCHES,
        "no validation of values read from the database": VALIDATE_PATCHES,
        "property mixin + query result + no validation": PROPERTY_PATCHES + QUERY_RESULT_PATCHES + VALIDATE_PATCHES,
        "only requested attributes, no relationship manager": REQUESTED_ONLY_PATCHES,
        "all of the above": PROPERTY_PATCHES + QUERY_RESULT_PATCHES + VALIDATE_PATCHES + REQUESTED_ONLY_PATCHES,
    }
    requested_only_workflows = {
        "graphql list attributes only",
        "graphql list attributes only, no display_label",
        "NodeManager.query two attributes requested",
        "NodeManager.query all attributes",
    }
    samples: dict[str, dict[str, list[float]]] = {name: defaultdict(list) for name in workflows}
    for workflow in workflows.values():
        await workflow()
    for _ in range(NBR_ROUNDS):
        for workflow_name, workflow in workflows.items():
            for variant_name, patches in variants.items():
                if any(patch in REQUESTED_ONLY_PATCHES for patch in patches) and (
                    workflow_name not in requested_only_workflows
                ):
                    continue
                with patched(monkeypatch, patches):
                    samples[workflow_name][variant_name].append(await cpu_per_run(workflow, runs=2))
        experiments: dict[str, Any] = {}
        for workflow_name, by_variant in samples.items():
            baseline = statistics.median(by_variant["baseline"])
            experiments[workflow_name] = {
                variant_name: {
                    "median_cpu_ms": round(statistics.median(values), 1),
                    "min_cpu_ms": round(min(values), 1),
                    "max_cpu_ms": round(max(values), 1),
                    "median_change_percent": round((statistics.median(values) / baseline - 1) * 100, 1),
                    "samples": len(values),
                }
                for variant_name, values in by_variant.items()
            }
        RESULTS["experiments_process_cpu"] = experiments
        save()


def cpu_ms(function: Callable[[], Any], repeats: int = 7) -> dict[str, float]:
    values = []
    for _ in range(repeats):
        gc.collect()
        start = time.process_time()
        function()
        values.append((time.process_time() - start) * 1000)
    return {"median_cpu_ms": round(statistics.median(values), 2), "min_cpu_ms": round(min(values), 2)}


async def cpu_ms_async(function: Callable[[], Awaitable[Any]], repeats: int = 7) -> dict[str, float]:
    values = []
    for _ in range(repeats):
        gc.collect()
        start = time.process_time()
        await function()
        values.append((time.process_time() - start) * 1000)
    return {"median_cpu_ms": round(statistics.median(values), 2), "min_cpu_ms": round(min(values), 2)}


@pytest.mark.timeout(7200)
async def test_micro_steps(  # noqa: PLR0915
    db: InfrahubDatabase,
    default_branch: Branch,
    dataset: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from infrahub.core.constants import NULL_VALUE  # noqa: PLC0415
    from infrahub.core.manager import identify_node_class  # noqa: PLC0415
    from infrahub.core.query import cleanup_return_labels  # noqa: PLC0415
    from infrahub.core.query.node import (  # noqa: PLC0415
        NodeGetListQuery,
        NodeListGetAttributeQuery,
        NodeListGetInfoQuery,
    )
    from infrahub.core.timestamp import Timestamp  # noqa: PLC0415
    from infrahub.graphql.constants import KIND_GRAPHQL_FIELD_NAME  # noqa: PLC0415

    micro: dict[str, Any] = {}
    RESULTS["micro_steps"] = micro
    schema = registry.schema.get_node_schema(name=InfrahubKind.GRAPHQLQUERY, branch=default_branch, duplicate=False)
    at = Timestamp()
    list_query = await NodeGetListQuery.init(db=db, schema=schema, branch=default_branch, at=at)
    await list_query.execute(db=db)
    ids = list_query.get_node_ids()
    assert len(ids) == NBR_NODES

    info_query = await NodeListGetInfoQuery.init(db=db, ids=ids, branch=default_branch, at=at)
    info_rendered = info_query.render()
    info_records = await db.execute_query(query=info_rendered.text, params=info_rendered.params, name=info_query.name)
    info_labels = cleanup_return_labels(info_query.return_labels)

    async def step_node_info() -> dict:
        info_query.results = [QueryResult(data=record, labels=info_labels) for record in info_records]
        return {node.node_uuid: node async for node in info_query.get_nodes(db=db)}

    micro["node_list_get_info rows to NodeToProcess"] = await cpu_ms_async(step_node_info)
    nodes_info = await step_node_info()

    field_sets: dict[str, dict | None] = {
        "all attributes": None,
        "two attributes and display_label": {
            "id": None,
            "display_label": None,
            "name": {"value": None},
            "query": {"value": None},
        },
    }
    for label, fields in field_sets.items():
        entry: dict[str, Any] = {}
        micro[label] = entry
        attribute_query = await NodeListGetAttributeQuery.init(
            db=db, ids=ids, fields=dict(fields) if fields else None, branch=default_branch, at=at
        )
        rendered = attribute_query.render()
        before = census()
        records = await db.execute_query(query=rendered.text, params=rendered.params, name=attribute_query.name)
        after = census()
        entry["rows"] = len(records)
        entry["driver_objects_per_row_by_type"] = {
            name: round((count - before.get(name, 0)) / len(records), 2)
            for name, count in sorted(after.items(), key=lambda item: -(item[1] - before.get(item[0], 0)))
            if count - before.get(name, 0) >= len(records) / 2
        }
        labels = cleanup_return_labels(attribute_query.return_labels)
        entry["return_labels"] = labels

        def wrap_rows() -> list[QueryResult]:
            return [QueryResult(data=record, labels=labels) for record in records]

        entry["wrap rows in QueryResult"] = cpu_ms(wrap_rows)
        with patched(monkeypatch, QUERY_RESULT_PATCHES):
            entry["wrap rows in QueryResult, scored in one pass"] = cpu_ms(wrap_rows)
        attribute_query.results = wrap_rows()
        attribute_query.has_been_executed = True

        entry["group rows and extract AttributeFromDB"] = cpu_ms(attribute_query.get_attributes_group_by_node)
        before = census()
        grouped = attribute_query.get_attributes_group_by_node()
        after = census()
        entry["extraction_objects_per_row_by_type"] = {
            name: round((count - before.get(name, 0)) / len(records), 2)
            for name, count in sorted(after.items(), key=lambda item: -(item[1] - before.get(item[0], 0)))
            if count - before.get(name, 0) >= len(records) / 2
        }
        node_attributes = {node_id: node.attrs for node_id, node in grouped.items()}

        async def construct() -> dict[str, Node]:
            nodes: dict[str, Node] = {}
            for node_id in ids:
                node = nodes_info[node_id]
                new_node_data: dict[str, Any] = {"db_id": node.node_id, "id": node_id}
                new_node_data.update(node_attributes[node_id])
                node_class = identify_node_class(node=node)
                node_branch = await registry.get_branch(db=db, branch=node.branch)
                item = await node_class.init(schema=node.schema, branch=node_branch, at=at, db=db)
                await item.load(**new_node_data, db=db)
                item._set_created_at(node.created_at)
                item._set_created_by(node.created_by)
                item._set_updated_at(node.updated_at)
                item._set_updated_by(node.updated_by)
                nodes[node_id] = item
            return nodes

        construct_variants: dict[str, list[tuple[Any, str, Any]]] = {
            "construct nodes": [],
            "construct nodes, property mixin without setattr and union isinstance": PROPERTY_PATCHES,
            "construct nodes, no validation of values read from the database": VALIDATE_PATCHES,
            "construct nodes, only requested attributes and no relationship manager": REQUESTED_ONLY_PATCHES,
            "construct nodes, all three changes": PROPERTY_PATCHES + VALIDATE_PATCHES + REQUESTED_ONLY_PATCHES,
        }
        for _ in range(2):
            for variant_name, patches in construct_variants.items():
                with patched(monkeypatch, patches):
                    entry[variant_name] = await cpu_ms_async(construct)

        nodes = await construct()
        node_fields = dict(fields) if fields else None

        async def render() -> list[dict]:
            return [await node.to_graphql(db=db, fields=node_fields) for node in nodes.values()]

        entry["Node.to_graphql"] = await cpu_ms_async(render)
        rendered_nodes = await render()

        if fields:
            kind = schema.kind

            def direct() -> list[dict]:
                output = []
                for node_id in ids:
                    attrs = node_attributes[node_id]
                    name = attrs["name"]
                    query = attrs["query"]
                    display_label = attrs["display_label"].value
                    output.append(
                        {
                            "id": node_id,
                            KIND_GRAPHQL_FIELD_NAME: kind,
                            "display_label": None if display_label == NULL_VALUE else display_label,
                            "name": {"id": name.attr_uuid, "value": None if name.value == NULL_VALUE else name.value},
                            "query": {
                                "id": query.attr_uuid,
                                "value": None if query.value == NULL_VALUE else query.value,
                            },
                        }
                    )
                return output

            assert direct() == rendered_nodes
            entry["dictionaries built directly from AttributeFromDB, hand-written for these fields"] = cpu_ms(direct)
        del nodes, rendered_nodes, grouped, node_attributes, records
        save()


@pytest.mark.timeout(7200)
async def test_deepcopy_callers(db: InfrahubDatabase, default_branch: Branch, dataset: None) -> None:
    import copy  # noqa: PLC0415
    import sys  # noqa: PLC0415

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    deepcopy_code = copy.deepcopy.__code__
    copy_file = deepcopy_code.co_filename

    async def run_graphql(source: str) -> None:
        result = await graphql(
            schema=gql_params.schema,
            source=source,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )
        assert result.errors is None, result.errors

    async def run_manager() -> None:
        await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch)

    workflows: dict[str, Callable[[], Awaitable[Any]]] = {
        "graphql list attributes only": lambda: run_graphql(QUERY_ATTRIBUTES),
        "graphql list with relationships": lambda: run_graphql(QUERY_RELATIONSHIPS),
        "NodeManager.query all attributes": run_manager,
    }
    output: dict[str, Any] = {}
    RESULTS["deepcopy_calls_per_run"] = output
    for name, workflow in workflows.items():
        await workflow()
        callers: Counter = Counter()

        def tracer(frame: Any, event: str, arg: Any, callers: Counter = callers) -> None:  # noqa: ARG001
            if event != "call" or frame.f_code is not deepcopy_code:
                return
            parent = frame.f_back
            if parent is None or parent.f_code.co_filename == copy_file:
                return
            chain = []
            current = parent
            while current is not None and len(chain) < 5:
                file_name = current.f_code.co_filename.split("site-packages/")[-1].split("/backend/")[-1]
                chain.append(f"{file_name}:{current.f_code.co_qualname}")
                current = current.f_back
            callers[" < ".join(chain)] += 1

        sys.setprofile(tracer)
        try:
            await workflow()
        finally:
            sys.setprofile(None)
        output[name] = {
            "top_level_deepcopy_calls": sum(callers.values()),
            "per_node": round(sum(callers.values()) / NBR_NODES, 2),
            "by_caller": dict(callers.most_common(10)),
        }
        save()


@pytest.mark.timeout(7200)
async def test_whole_request_diagnostics(
    db: InfrahubDatabase,
    default_branch: Branch,
    dataset: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy  # noqa: PLC0415

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    responses: dict[str, Any] = {}

    def graphql_run(source: str, key: str) -> Callable[[], Awaitable[Any]]:
        async def _run() -> None:
            result = await graphql(
                schema=gql_params.schema,
                source=source,
                context_value=gql_params.context,
                root_value=None,
                variable_values={},
            )
            assert result.errors is None, result.errors
            assert len(result.data["CoreGraphQLQuery"]["edges"]) == NBR_NODES
            responses[key] = result.data

        return _run

    async def node_manager_query() -> None:
        nodes = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch)
        assert len(nodes) == NBR_NODES

    def grouped_applies(self: Any, fields: dict | None, nodes: Any, include_metadata: Any) -> bool:
        if not fields or not GroupedAttributeReadPolicy._requests_no_metadata(include_metadata=include_metadata):
            return False
        return set(fields.keys()) == {"id", "display_label", "name", "query"}

    grouped_patches = [(GroupedAttributeReadPolicy, "applies", grouped_applies)]

    @contextmanager
    def gc_disabled() -> Iterator[None]:
        gc.collect()
        gc.disable()
        try:
            yield
        finally:
            gc.enable()

    @contextmanager
    def nothing() -> Iterator[None]:
        yield

    workflows: dict[str, Callable[[], Awaitable[Any]]] = {
        "graphql list attributes only": graphql_run(QUERY_ATTRIBUTES, "attributes"),
        "graphql list with relationships": graphql_run(QUERY_RELATIONSHIPS, "relationships"),
        "NodeManager.query all attributes": node_manager_query,
    }
    variants: dict[str, tuple[list[tuple[Any, str, Any]], Any, set[str] | None]] = {
        "baseline": ([], nothing, None),
        "garbage collector disabled during the request": ([], gc_disabled, None),
        "property mixin + query result scored in one pass": (PROPERTY_PATCHES + QUERY_RESULT_PATCHES, nothing, None),
        "only requested attributes, no relationship manager": (
            REQUESTED_ONLY_PATCHES,
            nothing,
            {"graphql list attributes only", "NodeManager.query all attributes"},
        ),
        "grouped read also used when display_label is requested": (
            grouped_patches,
            nothing,
            {"graphql list attributes only"},
        ),
        "grouped read + requested only + property mixin + one pass": (
            grouped_patches + REQUESTED_ONLY_PATCHES + PROPERTY_PATCHES + QUERY_RESULT_PATCHES,
            nothing,
            {"graphql list attributes only"},
        ),
        "requested only + property mixin + one pass": (
            REQUESTED_ONLY_PATCHES + PROPERTY_PATCHES + QUERY_RESULT_PATCHES,
            nothing,
            {"graphql list attributes only", "NodeManager.query all attributes"},
        ),
    }

    await workflows["graphql list attributes only"]()
    reference = responses["attributes"]
    identical: dict[str, bool] = {}
    for variant_name, (patches, _, only) in variants.items():
        if only is None or "graphql list attributes only" in only:
            with patched(monkeypatch, patches):
                await workflows["graphql list attributes only"]()
            identical[variant_name] = responses["attributes"] == reference
    RESULTS["response_identical_to_baseline"] = identical
    save()

    samples: dict[str, dict[str, list[float]]] = {name: defaultdict(list) for name in workflows}
    walls: dict[str, dict[str, list[float]]] = {name: defaultdict(list) for name in workflows}
    for workflow in workflows.values():
        await workflow()
    for _ in range(NBR_ROUNDS):
        for workflow_name, workflow in workflows.items():
            for variant_name, (patches, context, only) in variants.items():
                if only is not None and workflow_name not in only:
                    continue
                with patched(monkeypatch, patches), context():
                    wall_start = time.perf_counter()
                    samples[workflow_name][variant_name].append(await cpu_per_run(workflow, runs=2))
                    walls[workflow_name][variant_name].append((time.perf_counter() - wall_start) / 2 * 1000)
        output: dict[str, Any] = {}
        for workflow_name, by_variant in samples.items():
            baseline_median = statistics.median(by_variant["baseline"])
            baseline_min = min(by_variant["baseline"])
            output[workflow_name] = {
                variant_name: {
                    "median_cpu_ms": round(statistics.median(values), 1),
                    "min_cpu_ms": round(min(values), 1),
                    "max_cpu_ms": round(max(values), 1),
                    "median_change_percent": round((statistics.median(values) / baseline_median - 1) * 100, 1),
                    "min_change_percent": round((min(values) / baseline_min - 1) * 100, 1),
                    "median_wall_ms": round(statistics.median(walls[workflow_name][variant_name]), 1),
                    "samples": len(values),
                }
                for variant_name, values in by_variant.items()
            }
        RESULTS["whole_request_process_cpu"] = output
        save()


@pytest.mark.timeout(7200)
async def test_gc_diagnostics(db: InfrahubDatabase, default_branch: Branch, dataset: None) -> None:
    import sys  # noqa: PLC0415

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    def graphql_run(source: str) -> Callable[[], Awaitable[Any]]:
        async def _run() -> None:
            result = await graphql(
                schema=gql_params.schema,
                source=source,
                context_value=gql_params.context,
                root_value=None,
                variable_values={},
            )
            assert result.errors is None, result.errors
            assert len(result.data["CoreGraphQLQuery"]["edges"]) == NBR_NODES

        return _run

    async def node_manager_query() -> None:
        nodes = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch)
        assert len(nodes) == NBR_NODES

    workflows: dict[str, Callable[[], Awaitable[Any]]] = {
        "graphql list attributes only": graphql_run(QUERY_ATTRIBUTES),
        "graphql list with relationships": graphql_run(QUERY_RELATIONSHIPS),
        "NodeManager.query all attributes": node_manager_query,
    }
    for workflow in workflows.values():
        await workflow()
    gc.collect()
    output: dict[str, Any] = {
        "python_version": sys.version,
        "gc_threshold": gc.get_threshold(),
        "gc_tracked_objects_in_process_before_requests": len(gc.get_objects()),
    }
    RESULTS["gc_diagnostics"] = output

    state: dict[str, Any] = {"start_cpu": 0.0, "cpu": 0.0, "collections": Counter()}

    def callback(phase: str, info: dict[str, Any]) -> None:
        if phase == "start":
            state["start_cpu"] = time.process_time()
        else:
            state["cpu"] += time.process_time() - state["start_cpu"]
            state["collections"][info["generation"]] += 1

    @contextmanager
    def default_settings() -> Iterator[None]:
        yield

    @contextmanager
    def frozen() -> Iterator[None]:
        gc.collect()
        gc.freeze()
        try:
            yield
        finally:
            gc.unfreeze()

    @contextmanager
    def raised_threshold() -> Iterator[None]:
        previous = gc.get_threshold()
        gc.set_threshold(100_000, 50, 100)
        try:
            yield
        finally:
            gc.set_threshold(*previous)

    settings = {
        "default garbage collector settings": default_settings,
        "long-lived objects frozen before the request (gc.freeze)": frozen,
        "first threshold raised from 2,000 to 100,000 allocations": raised_threshold,
    }
    samples: dict[str, dict[str, dict[str, list[float]]]] = {
        name: {setting: defaultdict(list) for setting in settings} for name in workflows
    }
    gc.callbacks.append(callback)
    try:
        for _ in range(NBR_ROUNDS):
            for workflow_name, workflow in workflows.items():
                for setting_name, setting in settings.items():
                    with setting():
                        state["cpu"] = 0.0
                        state["collections"] = Counter()
                        start = time.process_time()
                        await workflow()
                        total = (time.process_time() - start) * 1000
                    entry = samples[workflow_name][setting_name]
                    entry["request_cpu_ms"].append(total)
                    entry["gc_cpu_ms"].append(state["cpu"] * 1000)
                    for generation in (0, 1, 2):
                        entry[f"collections_generation_{generation}"].append(state["collections"][generation])
            output["per_request"] = {
                workflow_name: {
                    setting_name: {
                        key: round(statistics.median(values), 1) for key, values in entry.items()
                    }
                    | {
                        "min_request_cpu_ms": round(min(entry["request_cpu_ms"]), 1),
                        "gc_share_of_request_cpu_percent": round(
                            statistics.median(entry["gc_cpu_ms"]) / statistics.median(entry["request_cpu_ms"]) * 100, 1
                        ),
                        "samples": len(entry["request_cpu_ms"]),
                    }
                    for setting_name, entry in by_setting.items()
                }
                for workflow_name, by_setting in samples.items()
            }
            save()
    finally:
        gc.callbacks.remove(callback)

    def count_nodes() -> int:
        return sum(1 for item in gc.get_objects() if isinstance(item, Node))

    gc.collect()
    gc.disable()
    try:
        before_read = count_nodes()
        nodes = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch)
        held = count_nodes()
        del nodes
        after_release = count_nodes()
        gc.collect()
        after_collection = count_nodes()
    finally:
        gc.enable()
    output["node_instances_alive"] = {
        "before_the_read": before_read,
        "while_the_caller_holds_the_result": held,
        "after_the_caller_releases_the_result_without_a_collection": after_release,
        "after_a_collection": after_collection,
    }
    save()


@pytest.mark.timeout(7200)
async def test_gc_by_generation(db: InfrahubDatabase, default_branch: Branch, dataset: None) -> None:
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    async def graphql_attributes() -> None:
        result = await graphql(
            schema=gql_params.schema,
            source=QUERY_ATTRIBUTES,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )
        assert result.errors is None, result.errors

    async def graphql_relationships() -> None:
        result = await graphql(
            schema=gql_params.schema,
            source=QUERY_RELATIONSHIPS,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )
        assert result.errors is None, result.errors

    async def node_manager_query() -> None:
        nodes = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch)
        assert len(nodes) == NBR_NODES

    workflows: dict[str, Callable[[], Awaitable[Any]]] = {
        "graphql list attributes only": graphql_attributes,
        "graphql list with relationships": graphql_relationships,
        "NodeManager.query all attributes": node_manager_query,
    }
    for workflow in workflows.values():
        await workflow()

    state: dict[str, Any] = {"start": 0.0, "cpu": [0.0, 0.0, 0.0], "count": [0, 0, 0], "collected": 0}

    def callback(phase: str, info: dict[str, Any]) -> None:
        if phase == "start":
            state["start"] = time.process_time()
        else:
            state["cpu"][info["generation"]] += time.process_time() - state["start"]
            state["count"][info["generation"]] += 1
            state["collected"] += info["collected"]

    @contextmanager
    def default_settings() -> Iterator[None]:
        yield

    @contextmanager
    def collected_first() -> Iterator[None]:
        gc.collect()
        yield

    @contextmanager
    def frozen() -> Iterator[None]:
        gc.collect()
        gc.freeze()
        try:
            yield
        finally:
            gc.unfreeze()

    settings = {
        "default settings": default_settings,
        "full collection before the request": collected_first,
        "full collection and gc.freeze before the request": frozen,
    }
    output: dict[str, Any] = {}
    RESULTS["gc_by_generation"] = output
    samples: dict[str, dict[str, list[dict[str, Any]]]] = {
        name: {setting: [] for setting in settings} for name in workflows
    }
    gc.callbacks.append(callback)
    try:
        for _ in range(NBR_ROUNDS):
            for workflow_name, workflow in workflows.items():
                for setting_name, setting in settings.items():
                    with setting():
                        state["cpu"] = [0.0, 0.0, 0.0]
                        state["count"] = [0, 0, 0]
                        state["collected"] = 0
                        start = time.process_time()
                        await workflow()
                        total = (time.process_time() - start) * 1000
                    samples[workflow_name][setting_name].append(
                        {
                            "request_cpu_ms": round(total, 1),
                            "gc_cpu_ms_by_generation": [round(value * 1000, 1) for value in state["cpu"]],
                            "collections_by_generation": list(state["count"]),
                            "objects_collected": state["collected"],
                        }
                    )
            output["samples"] = samples
            save()
    finally:
        gc.callbacks.remove(callback)
```
