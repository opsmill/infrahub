"""The merge and rebase checks read the value that a branch cleared in its schema."""

from __future__ import annotations

import itertools
import re
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from structlog.testing import capture_logs

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.tasks import rebase_branch
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.model.path import ConflictSelection
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.builder import build_branch_merge_orchestrator
from infrahub.core.merge.cleared_value_resolver import ClearedValueResolver
from infrahub.core.merge.conflict_gate import RefuseUnresolvedConflictGate
from infrahub.core.merge.schema_analyzer import MergeSchemaAnalyzer
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.cleared_fields import SchemaFieldClearsReader
from infrahub.core.schema.container import ContainerSchema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import DatabaseError, MergeSchemaChangesRefusedError
from infrahub.workers.dependencies import build_component, build_database, build_event_service
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema import save_schema
from tests.helpers.schema_load import build_schema_file, load_schema_on_branch, store_default_branch_schema

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache

WIDGET_NAMESPACE = "Testing"
STORED_REGEX = "^[a-z]+$"
MAIN_REGEX = "^[a-z0-9]+$"
CODES_CONTAINER = "codes"
REJECTED_BY_STORED_REGEX = "ABC"
ACCEPTED_BY_MAIN_REGEX = "abc1"

pytestmark = pytest.mark.usefixtures("workflow_recorder", "memory_cache")


class SharedRegistrySchemaManager(SchemaManager):
    """Serves the schemas of the global registry's schema manager, which keeps them in these four containers."""

    def __init__(self, registry_schema: SchemaManager) -> None:
        super().__init__()
        self._cache = registry_schema._cache
        self._branches = registry_schema._branches
        self._branch_hash_by_name = registry_schema._branch_hash_by_name
        self._sdk_branches = registry_schema._sdk_branches


class RecordingSchemaManager(SharedRegistrySchemaManager):
    """Records the timestamp of each schema load from the database."""

    def __init__(self, registry_schema: SchemaManager) -> None:
        super().__init__(registry_schema=registry_schema)
        self.loaded_at: list[Timestamp | None] = []

    async def load_schema_from_db(self, *args: Any, **kwargs: Any) -> SchemaBranch:
        self.loaded_at.append(kwargs.get("at"))
        return await super().load_schema_from_db(*args, **kwargs)


class PastSchemaUnavailableSchemaManager(SharedRegistrySchemaManager):
    """Fails every load of the schema at a past timestamp, the way an unreachable database does."""

    async def load_schema_from_db(self, *args: Any, **kwargs: Any) -> SchemaBranch:
        if kwargs.get("at") is not None:
            raise DatabaseError("the database is unavailable")
        return await super().load_schema_from_db(*args, **kwargs)


class PastSchemaUnavailableOnceSchemaManager(SharedRegistrySchemaManager):
    """Fails the first load of the schema at a past timestamp, the way a transient database error does."""

    def __init__(self, registry_schema: SchemaManager) -> None:
        super().__init__(registry_schema=registry_schema)
        self.failed = False

    async def load_schema_from_db(self, *args: Any, **kwargs: Any) -> SchemaBranch:
        if kwargs.get("at") is not None and not self.failed:
            self.failed = True
            raise DatabaseError("the database is unavailable")
        return await super().load_schema_from_db(*args, **kwargs)


def _widget_schema(name: str) -> NodeSchema:
    return NodeSchema(
        name=name,
        namespace=WIDGET_NAMESPACE,
        default_filter="name__value",
        generate_profile=True,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True),
            AttributeSchema(name="code", kind="Text", optional=True, parameters={"regex": STORED_REGEX}),
        ],
    )


@pytest.fixture(scope="class")
async def widget_numbers(
    db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_models_schema_scope_class: SchemaBranch
) -> Iterator[int]:
    """Store the core schema once for the tests of a class, which each create a widget kind and branches of their own."""
    await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
    return itertools.count(start=1)


@pytest.fixture
async def widget_kind(db: InfrahubDatabase, widget_numbers: Iterator[int]) -> str:
    widget = _widget_schema(name=f"Widget{next(widget_numbers)}")
    await save_schema(db=db, schema=SchemaRoot(nodes=[widget]))
    return widget.kind


def _branch_name(prefix: str, kind: str) -> str:
    return f"{prefix}-{kind.lower()}"


def _code_attribute(branch_name: str, kind: str) -> AttributeSchema:
    return registry.schema.get_schema_branch(name=branch_name).get(name=kind, duplicate=False).get_attribute("code")


async def _change_code_attribute(
    db: InfrahubDatabase, branch: Branch, kind: str, change: Callable[[AttributeSchema], None]
) -> None:
    schema_branch = registry.schema.get_schema_branch(name=branch.name).duplicate()
    widget = schema_branch.get(name=kind)
    change(widget.get_attribute("code"))
    schema_branch.set(name=kind, schema=widget)
    schema_branch.process()
    await registry.schema.update_schema_branch(db=db, branch=branch, schema=schema_branch, limit=[kind], update_db=True)
    branch.update_schema_hash()
    await branch.save(db=db)


def _clear_regex(attribute: AttributeSchema) -> None:
    attribute.parameters.regex = None
    attribute.regex = None


def _set_main_regex(attribute: AttributeSchema) -> None:
    attribute.parameters.regex = MAIN_REGEX
    attribute.regex = MAIN_REGEX


def _set_max_length(attribute: AttributeSchema) -> None:
    attribute.parameters.max_length = 20
    attribute.max_length = 20


def _change_label(attribute: AttributeSchema) -> None:
    attribute.label = "Product code"


async def _branch_with_cleared_regex(db: InfrahubDatabase, kind: str) -> Branch:
    """Create a branch that clears the regex of the code attribute with a schema load, which records its schema change."""
    branch = await create_branch(db=db, branch_name=_branch_name(prefix="clear-regex", kind=kind))
    payload = build_schema_file(
        schema_root=SchemaRoot(nodes=[_widget_schema(name=kind.removeprefix(WIDGET_NAMESPACE))])
    )
    code = next(attribute for attribute in payload["nodes"][0]["attributes"] if attribute["name"] == "code")
    del code["parameters"]
    schema = SchemaRoot.model_validate(payload)
    code["parameters"] = {"regex": None}
    await load_schema_on_branch(
        db=db, branch=branch, schema=schema, clears=SchemaFieldClearsReader().read(payloads=[payload])
    )
    assert _code_attribute(branch_name=branch.name, kind=kind).parameters.regex is None
    return branch


async def _create_widget(db: InfrahubDatabase, branch: Branch, kind: str, name: str, code: str) -> None:
    widget = await Node.init(db=db, schema=kind, branch=branch)
    await widget.new(db=db, name=name, code=code)
    await widget.save(db=db)


async def _create_widget_on_main_without_its_regex(db: InfrahubDatabase, default_branch: Branch, kind: str) -> None:
    """Write a widget on the default branch that the default branch's schema would refuse."""
    widget_schema = registry.schema.get_schema_branch(name=default_branch.name).get(name=kind)
    _clear_regex(widget_schema.get_attribute("code"))
    widget = await Node.init(db=db, schema=widget_schema, branch=default_branch)
    await widget.new(db=db, name="main-widget", code=REJECTED_BY_STORED_REGEX)
    await widget.save(db=db)


async def _branch_from_db(db: InfrahubDatabase, name: str) -> Branch:
    branch = await Branch.get_by_name(db=db, name=name)
    registry.branch[name] = branch
    return branch


async def _merge(db: InfrahubDatabase, branch: Branch, dependency_provider: Provider, cache: MemoryCache) -> None:
    source_branch = await _branch_from_db(db=db, name=branch.name)
    destination_branch = await registry.get_branch(db=db, branch=registry.default_branch)
    context = InfrahubContext.init(
        branch=destination_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
    )
    component = await build_worker_component(db=db, cache=cache)
    diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=source_branch)
    event_service = MemoryInfrahubEvent()
    with (
        override_dependency(build_event_service, lambda: event_service, dependency_provider=dependency_provider),
        override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
    ):
        orchestrator = await build_branch_merge_orchestrator(
            db=db,
            source_branch=source_branch,
            destination_branch=destination_branch,
            conflict_gate=RefuseUnresolvedConflictGate(diff_reader=diff_repository),
        )
        await orchestrator.merge(context=context)


async def _rebase(db: InfrahubDatabase, default_branch: Branch, branch: Branch, dependency_provider: Provider) -> None:
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
    )
    with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
        await rebase_branch(branch=branch.name, context=context, send_events=False)


async def _conflict_paths(
    db: InfrahubDatabase, default_branch: Branch, branch: Branch, selection: ConflictSelection | None = None
) -> list[str]:
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
    diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=branch)
    branch_diff = await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
    conflicts = [
        (conflict_path, conflict)
        async for conflict_path, conflict in diff_repository.get_all_conflicts_for_diff(
            diff_branch_name=branch.name, diff_id=branch_diff.uuid
        )
    ]
    if selection:
        for _, conflict in conflicts:
            await diff_repository.update_conflict_by_id(conflict_id=conflict.uuid, selection=selection)
    return sorted(conflict_path for conflict_path, _ in conflicts)


async def _schema_analyzer(
    db: InfrahubDatabase, branch: Branch, default_branch: Branch, schema_manager: SchemaManager
) -> MergeSchemaAnalyzer:
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
    await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
    diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=branch)
    return MergeSchemaAnalyzer(
        db=db,
        source_branch=branch,
        destination_branch=default_branch,
        diff_repository=diff_repository,
        schema_manager=schema_manager,
        cleared_value_resolver=ClearedValueResolver(),
    )


class TestMergeOfAClearedRegex:
    async def test_merge_accepts_a_branch_node_that_the_cleared_regex_rejected(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        widget_kind: str,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        await _create_widget(
            db=db, branch=branch, kind=widget_kind, name="branch-widget", code=REJECTED_BY_STORED_REGEX
        )

        await _merge(db=db, branch=branch, dependency_provider=dependency_provider, cache=memory_cache)

        assert _code_attribute(branch_name=default_branch_scope_class.name, kind=widget_kind).parameters.regex is None

    async def test_merge_accepts_a_main_node_that_the_cleared_regex_rejected(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        widget_kind: str,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        await _create_widget_on_main_without_its_regex(
            db=db, default_branch=default_branch_scope_class, kind=widget_kind
        )

        await _merge(db=db, branch=branch, dependency_provider=dependency_provider, cache=memory_cache)

        assert _code_attribute(branch_name=default_branch_scope_class.name, kind=widget_kind).parameters.regex is None

    async def test_merge_ignores_an_unrelated_change_on_main(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        widget_kind: str,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        await _create_widget(
            db=db, branch=branch, kind=widget_kind, name="branch-widget", code=REJECTED_BY_STORED_REGEX
        )
        await _change_code_attribute(db=db, branch=default_branch_scope_class, kind=widget_kind, change=_change_label)

        await _merge(db=db, branch=branch, dependency_provider=dependency_provider, cache=memory_cache)

        main_code = _code_attribute(branch_name=default_branch_scope_class.name, kind=widget_kind)
        assert (main_code.parameters.regex, main_code.label) == (None, "Product code")

    async def test_merge_is_blocked_by_a_regex_changed_on_both_branches_until_the_conflict_is_resolved(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        widget_kind: str,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        await _create_widget(db=db, branch=branch, kind=widget_kind, name="branch-widget", code=ACCEPTED_BY_MAIN_REGEX)
        await _change_code_attribute(db=db, branch=default_branch_scope_class, kind=widget_kind, change=_set_main_regex)

        conflict_paths = await _conflict_paths(db=db, default_branch=default_branch_scope_class, branch=branch)
        with pytest.raises(
            MergeSchemaChangesRefusedError,
            match=(
                rf"^{re.escape(f"Schema change '{widget_kind.lower()}_code_update_and_1_more' (version ")}\d+"
                + re.escape(
                    f"): The conflict on the property 'parameters' of the attribute 'code' of '{widget_kind}' is not "
                    "resolved. Select the branch to keep for this conflict in a proposed change, and merge the proposed "
                    "change."
                )
                + "$"
            ),
        ):
            await _merge(db=db, branch=branch, dependency_provider=dependency_provider, cache=memory_cache)
        assert (
            _code_attribute(branch_name=default_branch_scope_class.name, kind=widget_kind).parameters.regex
            == MAIN_REGEX
        )
        await _conflict_paths(
            db=db, default_branch=default_branch_scope_class, branch=branch, selection=ConflictSelection.BASE_BRANCH
        )
        await _merge(db=db, branch=branch, dependency_provider=dependency_provider, cache=memory_cache)

        assert sorted(path.rsplit("/", 2)[-2:] for path in conflict_paths) == [
            ["parameters", "value"],
            ["regex", "value"],
        ]
        assert (
            _code_attribute(branch_name=default_branch_scope_class.name, kind=widget_kind).parameters.regex
            == MAIN_REGEX
        )

    async def test_a_cleared_regex_conflicts_with_a_max_length_changed_on_main(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_kind: str
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        await _change_code_attribute(db=db, branch=default_branch_scope_class, kind=widget_kind, change=_set_max_length)

        conflict_paths = await _conflict_paths(db=db, default_branch=default_branch_scope_class, branch=branch)

        assert [path.rsplit("/", 2)[-2:] for path in conflict_paths] == [["parameters", "value"]]


class TestRebaseOfAClearedRegex:
    async def test_rebase_accepts_a_branch_node_that_the_cleared_regex_rejected(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_kind: str, dependency_provider: Provider
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        await _create_widget(
            db=db, branch=branch, kind=widget_kind, name="branch-widget", code=REJECTED_BY_STORED_REGEX
        )
        await _change_code_attribute(db=db, branch=default_branch_scope_class, kind=widget_kind, change=_change_label)

        await _rebase(
            db=db, default_branch=default_branch_scope_class, branch=branch, dependency_provider=dependency_provider
        )

        branch_code = _code_attribute(branch_name=branch.name, kind=widget_kind)
        assert (branch_code.parameters.regex, branch_code.label) == (None, "Product code")

    async def test_rebase_accepts_a_main_node_that_the_cleared_regex_rejected(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_kind: str, dependency_provider: Provider
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        await _create_widget_on_main_without_its_regex(
            db=db, default_branch=default_branch_scope_class, kind=widget_kind
        )

        await _rebase(
            db=db, default_branch=default_branch_scope_class, branch=branch, dependency_provider=dependency_provider
        )

        assert _code_attribute(branch_name=branch.name, kind=widget_kind).parameters.regex is None


class TestCandidateSchemaOfAClearedRegex:
    async def test_schemas_that_do_not_differ_load_no_past_schema(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_kind: str
    ) -> None:
        branch = await create_branch(db=db, branch_name=_branch_name(prefix="unchanged", kind=widget_kind))
        schema_manager = RecordingSchemaManager(registry_schema=registry.schema)
        analyzer = await _schema_analyzer(
            db=db, branch=branch, default_branch=default_branch_scope_class, schema_manager=schema_manager
        )

        candidate = await analyzer.get_candidate_schema()

        assert schema_manager.loaded_at == []
        assert candidate.get(name=widget_kind).get_attribute("code").parameters.regex == STORED_REGEX

    async def test_a_branch_that_changed_no_schema_loads_no_past_schema_after_main_changed_its_schema(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_kind: str
    ) -> None:
        branch = await create_branch(db=db, branch_name=_branch_name(prefix="data-only", kind=widget_kind))
        await _change_code_attribute(db=db, branch=default_branch_scope_class, kind=widget_kind, change=_set_main_regex)
        schema_manager = RecordingSchemaManager(registry_schema=registry.schema)
        analyzer = await _schema_analyzer(
            db=db, branch=branch, default_branch=default_branch_scope_class, schema_manager=schema_manager
        )

        candidate = await analyzer.get_candidate_schema()

        assert schema_manager.loaded_at == []
        assert candidate.get(name=widget_kind).get_attribute("code").parameters.regex == STORED_REGEX

    async def test_schemas_that_differ_load_the_schema_at_the_branch_creation(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_kind: str
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        schema_manager = RecordingSchemaManager(registry_schema=registry.schema)
        analyzer = await _schema_analyzer(
            db=db, branch=branch, default_branch=default_branch_scope_class, schema_manager=schema_manager
        )

        candidate = await analyzer.get_candidate_schema()

        assert [str(at) for at in schema_manager.loaded_at] == [str(Timestamp(branch.branched_from))]
        assert candidate.get(name=widget_kind).get_attribute("code").parameters.regex is None

    async def test_an_unavailable_past_schema_stops_the_candidate_schema(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_kind: str
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        analyzer = await _schema_analyzer(
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            schema_manager=PastSchemaUnavailableSchemaManager(registry_schema=registry.schema),
        )

        with pytest.raises(DatabaseError, match=r"^the database is unavailable$"):
            await analyzer.get_candidate_schema()

    async def test_an_unavailable_past_schema_keeps_the_destination_value_for_a_check(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_kind: str
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        analyzer = await _schema_analyzer(
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            schema_manager=PastSchemaUnavailableSchemaManager(registry_schema=registry.schema),
        )

        with capture_logs() as records:
            candidate = await analyzer.get_candidate_schema_for_check()

        assert candidate.get(name=widget_kind).get_attribute("code").parameters.regex == STORED_REGEX
        warnings = [record["event"] for record in records if record["log_level"] == "warning"]
        assert warnings == [
            f"Unable to read the schema changes of branch '{branch.name}' or the schema of '{default_branch_scope_class.name}' "
            "at its creation, the candidate schema keeps the destination's value of each field the branch cleared"
        ]

    async def test_merge_stops_when_the_first_load_of_the_past_schema_fails(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        widget_kind: str,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        monkeypatch.setattr(registry, "schema", PastSchemaUnavailableOnceSchemaManager(registry_schema=registry.schema))

        with pytest.raises(DatabaseError, match=r"^the database is unavailable$"):
            await _merge(db=db, branch=branch, dependency_provider=dependency_provider, cache=memory_cache)
        assert (
            _code_attribute(branch_name=default_branch_scope_class.name, kind=widget_kind).parameters.regex
            == STORED_REGEX
        )

    async def test_merge_of_a_branch_that_changed_no_schema_does_not_load_the_past_schema(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        widget_kind: str,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        branch = await create_branch(db=db, branch_name=_branch_name(prefix="data-only-merge", kind=widget_kind))
        await _create_widget(db=db, branch=branch, kind=widget_kind, name="branch-widget", code="abc")
        await _change_code_attribute(db=db, branch=default_branch_scope_class, kind=widget_kind, change=_change_label)
        monkeypatch.setattr(registry, "schema", PastSchemaUnavailableSchemaManager(registry_schema=registry.schema))

        await _merge(db=db, branch=branch, dependency_provider=dependency_provider, cache=memory_cache)

        widgets = await NodeManager.query(
            db=db, schema=widget_kind, branch=default_branch_scope_class, filters={"name__value": "branch-widget"}
        )
        assert [widget.code.value for widget in widgets] == ["abc"]

    async def test_rebase_stops_when_the_first_load_of_the_past_schema_fails(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        widget_kind: str,
        dependency_provider: Provider,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        branch = await _branch_with_cleared_regex(db=db, kind=widget_kind)
        monkeypatch.setattr(registry, "schema", PastSchemaUnavailableOnceSchemaManager(registry_schema=registry.schema))

        with pytest.raises(DatabaseError, match=r"^the database is unavailable$"):
            await _rebase(
                db=db, default_branch=default_branch_scope_class, branch=branch, dependency_provider=dependency_provider
            )
        assert _code_attribute(branch_name=branch.name, kind=widget_kind).parameters.regex is None


def _sectioned_widget_schema(name: str) -> NodeSchema:
    return NodeSchema(
        name=name,
        namespace=WIDGET_NAMESPACE,
        default_filter="name__value",
        containers=[ContainerSchema(name=CODES_CONTAINER, label="Codes")],
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True),
            AttributeSchema(name="code", kind="Text", optional=True, container=CODES_CONTAINER),
        ],
        relationships=[
            RelationshipSchema(
                name="parts",
                peer=f"{WIDGET_NAMESPACE}{name}",
                cardinality="many",
                optional=True,
                identifier=f"{name.lower()}__parts",
                container=CODES_CONTAINER,
            )
        ],
    )


@pytest.fixture
async def sectioned_widget_kind(db: InfrahubDatabase, widget_numbers: Iterator[int]) -> str:
    widget = _sectioned_widget_schema(name=f"SectionedWidget{next(widget_numbers)}")
    await save_schema(db=db, schema=SchemaRoot(nodes=[widget]))
    return widget.kind


async def _branch_with_cleared_containers(db: InfrahubDatabase, kind: str) -> Branch:
    """Create a branch whose schema load moves the code attribute and the parts relationship back to Details."""
    branch = await create_branch(db=db, branch_name=_branch_name(prefix="clear-container", kind=kind))
    payload = build_schema_file(
        schema_root=SchemaRoot(nodes=[_sectioned_widget_schema(name=kind.removeprefix(WIDGET_NAMESPACE))])
    )
    node = payload["nodes"][0]
    next(attribute for attribute in node["attributes"] if attribute["name"] == "code")["container"] = None
    next(relationship for relationship in node["relationships"] if relationship["name"] == "parts")["container"] = None
    await load_schema_on_branch(
        db=db,
        branch=branch,
        schema=SchemaRoot.model_validate(payload),
        clears=SchemaFieldClearsReader().read(payloads=[payload]),
    )
    return branch


def _field_containers(branch_name: str, kind: str) -> tuple[str | None, str | None]:
    node = registry.schema.get_schema_branch(name=branch_name).get(name=kind, duplicate=False)
    return node.get_attribute(name="code").container, node.get_relationship(name="parts").container


class TestMergeOfAClearedContainer:
    async def test_merge_takes_the_containers_cleared_on_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sectioned_widget_kind: str,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
    ) -> None:
        branch = await _branch_with_cleared_containers(db=db, kind=sectioned_widget_kind)
        assert _field_containers(branch_name=branch.name, kind=sectioned_widget_kind) == (None, None)
        assert _field_containers(branch_name=default_branch_scope_class.name, kind=sectioned_widget_kind) == (
            CODES_CONTAINER,
            CODES_CONTAINER,
        )

        await _merge(db=db, branch=branch, dependency_provider=dependency_provider, cache=memory_cache)

        assert _field_containers(branch_name=default_branch_scope_class.name, kind=sectioned_widget_kind) == (
            None,
            None,
        )
        stored = await registry.schema.load_schema_from_db(db=db, branch=default_branch_scope_class)
        stored_widget = stored.get(name=sectioned_widget_kind, duplicate=False)
        assert stored_widget.get_attribute(name="code").container is None
        assert stored_widget.get_relationship(name="parts").container is None
