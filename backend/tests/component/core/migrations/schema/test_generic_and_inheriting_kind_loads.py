"""Loads that change a generic together with the kinds that inherit it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.constants import GLOBAL_BRANCH_NAME, HashableModelState
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData, SchemaMigrationPathResponseData
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.cleared_fields import SchemaFieldClears
from infrahub.core.schema.definitions.core.template import core_object_template
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.models.validate_migration import SchemaValidateMigrationData
from infrahub.core.validators.tasks import schema_validate_migrations
from infrahub.database.validation import verify_graph
from tests.adapters.migration_recorder import MIGRATION_ENDED, RecordingMigrationRecorder
from tests.component.core.migrations.schema.schema_load_helpers import (
    build_migration_runner,
    register_candidate,
)
from tests.helpers.schema.item import build_item_schema_root

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

ITEM = "TestingItem"
NOTE = "TestingNote"
MEMO = "TestingMemo"
DRAFT = "TestingDraft"
SHEET = "TestingSheet"

ACTIVE_ATTRIBUTES_QUERY = """
MATCH (node:Node {uuid: $node_id})-[edge:HAS_ATTRIBUTE]->(attribute:Attribute {name: $attribute_name})
WHERE edge.branch IN $branch_names
WITH attribute, edge
ORDER BY edge.branch_level DESC, edge.from DESC, edge.status ASC
WITH attribute, head(collect(edge)) AS latest_edge
WHERE latest_edge.status = "active" AND latest_edge.to IS NULL
RETURN count(attribute) AS attribute_count
"""


async def _count_active_attributes(db: InfrahubDatabase, branch: Branch, node_id: str, attribute_name: str) -> int:
    """Return how many active attributes with this name the node has on the branch."""
    records = await db.execute_query(
        query=ACTIVE_ATTRIBUTES_QUERY,
        params={
            "node_id": node_id,
            "attribute_name": attribute_name,
            "branch_names": [branch.name, GLOBAL_BRANCH_NAME],
        },
    )
    return records[0].get("attribute_count")


def _item_schema_file(
    revision_name: str = "revision",
    revision_id: str | None = None,
    note_revision_name: str = "revision",
    memo_attribute_names: tuple[str, ...] = (),
    has_templates: bool = True,
) -> SchemaRoot:
    """Return the schema file of the item kinds, with optional attributes so that profiles hold them.

    The file states no ID, except `revision_id` on the revision attribute of the generic, so that a load matches it
    with the stored attribute whatever its name.
    """
    schema_root = build_item_schema_root(
        revision_name=revision_name, note_revision_name=note_revision_name, memo_attribute_names=memo_attribute_names
    )
    for schema in [*schema_root.generics, *schema_root.nodes]:
        schema.id = None
        for attribute in schema.attributes:
            attribute.id = None
            attribute.optional = attribute.name != "name"
    for node_schema in schema_root.nodes:
        node_schema.generate_template = has_templates
    schema_root.generics[0].get_attribute(name=revision_name).id = revision_id
    return schema_root


async def _store_schema(db: InfrahubDatabase, branch: Branch, schema_file: SchemaRoot) -> str:
    """Register the schema file and store its kinds as a schema load does, and return the ID of `revision` on the generic.

    The elements get IDs, and each attribute inherited from the item generic gets the ID of the generic's attribute.
    """
    registry.schema.register_schema(schema=schema_file, branch=branch.name)
    schema = registry.schema.get_schema_branch(name=branch.name)
    kinds = [element.kind for element in [*schema_file.generics, *schema_file.nodes]]
    await registry.schema.load_schema_to_db(schema=schema, branch=branch, db=db, limit=kinds, at=Timestamp())
    item_schema = schema.get_generic(name=ITEM, duplicate=False)
    for node_file in schema_file.nodes:
        node_schema = schema.get_node(name=node_file.kind)
        for attribute in node_schema.attributes:
            generic_attribute = item_schema.get_attribute_or_none(name=attribute.name)
            if attribute.inherited and generic_attribute is not None:
                attribute.source_attribute_id = generic_attribute.id
        schema.set(name=node_file.kind, schema=node_schema)
    revision_id = item_schema.get_attribute(name="revision").id
    assert revision_id
    return revision_id


async def _load_schema_file(db: InfrahubDatabase, branch: Branch, schema_file: SchemaRoot) -> list[str]:
    """Load the schema file on the branch as a schema load does: run its checks, then its migrations.

    Returns the migration name of each result that the migrations reported, in the order they ended.
    """
    previous_schema = registry.schema.get_schema_branch(name=branch.name).duplicate()
    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=previous_schema,
        schema_root=schema_file,
        default_branch_schema=previous_schema,
        clears=SchemaFieldClears(),
    )
    assert candidate.validation.errors == []
    responses = await schema_validate_migrations(
        message=SchemaValidateMigrationData(
            branch=branch,
            schema_branch=candidate.schema,
            constraints=candidate.validation.constraints,
            is_isolated=True,
        )
    )
    assert [
        (response.constraint_name, response.schema_path.get_path(), response.error)
        for response in responses
        if response.has_failed or response.error
    ] == []
    await register_candidate(db=db, branch=branch, candidate=candidate.schema)
    recorder = RecordingMigrationRecorder()
    data = SchemaApplyMigrationData(
        branch=branch,
        previous_schema=previous_schema,
        new_schema=candidate.schema,
        migrations=candidate.validation.migrations,
        at=Timestamp(),
    )
    # The workflow receives the migration data serialized, without the private fields of the schemas.
    errors = await build_migration_runner(db=db, recorder=recorder).run(
        data=SchemaApplyMigrationData.model_validate(data.model_dump(mode="json"))
    )
    assert errors == []
    results = [call.arguments["result"] for call in recorder.calls if call.method == MIGRATION_ENDED]
    return [result.migration_name for result in results if isinstance(result, SchemaMigrationPathResponseData)]


async def _create_node(db: InfrahubDatabase, branch: Branch, kind: str, **values: str) -> str:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node.id


async def _versions(db: InfrahubDatabase, branch: Branch, node_ids: list[str]) -> dict[str, tuple[int, str]]:
    """Return, by node, how many active `version` attributes the node has and the value that a read returns."""
    versions: dict[str, tuple[int, str]] = {}
    for node_id in node_ids:
        node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
        attribute_count = await _count_active_attributes(
            db=db, branch=branch, node_id=node_id, attribute_name="version"
        )
        versions[node_id] = (attribute_count, node.get_attribute("version").value)
    return versions


@dataclass(frozen=True)
class _Items:
    revision_id: str
    item_profile_id: str
    note_id: str
    note_profile_id: str
    note_template_id: str
    memo_id: str
    memo_profile_id: str


class TestRemovalOfKindsThatInheritAGeneric:
    """Loads on a generic with `revision`, a note kind that defines its own `version` and a memo kind that only inherits.

    The note node uses the note Profile and comes from the note object template, so the load that removes the note
    kind removes both ends of these two relationships.

    The schema and the data are loaded once for the class, and the tests run in this order, each on what the test
    before it left:
    1. the load that renames `revision` of the generic to `version` and removes the note kind;
    2. the load that removes `version` from the generic;
    3. the load that removes the generic and the memo kind.
    """

    @pytest.fixture(scope="class")
    async def items(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> _Items:
        branch = default_branch_scope_class
        registry.schema.register_schema(schema=SchemaRoot(generics=[core_object_template]), branch=branch.name)
        revision_id = await _store_schema(
            db=db, branch=branch, schema_file=_item_schema_file(note_revision_name="version")
        )
        note_profile_id = await _create_node(
            db=db,
            branch=branch,
            kind=f"Profile{NOTE}",
            profile_name="note-profile",
            revision="note-profile-revision",
            version="note-profile-version",
        )
        note_template_id = await _create_node(
            db=db,
            branch=branch,
            kind=f"Template{NOTE}",
            template_name="note-template",
            revision="note-template-revision",
            version="note-template-version",
        )
        note = await Node.init(db=db, schema=NOTE, branch=branch)
        await note.new(
            db=db,
            name="note",
            revision="note-revision",
            version="note-version",
            profiles=[await NodeManager.get_one(db=db, id=note_profile_id, branch=branch, raise_on_error=True)],
            object_template={"id": note_template_id},
        )
        await note.save(db=db)
        return _Items(
            revision_id=revision_id,
            item_profile_id=await _create_node(
                db=db,
                branch=branch,
                kind=f"Profile{ITEM}",
                profile_name="item-profile",
                revision="item-profile-revision",
            ),
            note_id=note.id,
            note_profile_id=note_profile_id,
            note_template_id=note_template_id,
            memo_id=await _create_node(db=db, branch=branch, kind=MEMO, name="memo", revision="memo-revision"),
            memo_profile_id=await _create_node(
                db=db,
                branch=branch,
                kind=f"Profile{MEMO}",
                profile_name="memo-profile",
                revision="memo-profile-revision",
            ),
        )

    def _schema_file_after_the_rename(self, items: _Items) -> SchemaRoot:
        return _item_schema_file(revision_name="version", revision_id=items.revision_id, note_revision_name="version")

    async def test_generic_attribute_renamed_onto_a_name_of_a_kind_that_the_load_removes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, items: _Items
    ) -> None:
        schema_file = self._schema_file_after_the_rename(items)
        next(node for node in schema_file.nodes if node.kind == NOTE).state = HashableModelState.ABSENT

        await _load_schema_file(db=db, branch=default_branch_scope_class, schema_file=schema_file)

        for node_id in (items.note_id, items.note_profile_id, items.note_template_id):
            assert await NodeManager.get_one(db=db, id=node_id, branch=default_branch_scope_class) is None
        assert await _versions(
            db=db,
            branch=default_branch_scope_class,
            node_ids=[items.item_profile_id, items.memo_id, items.memo_profile_id],
        ) == {
            items.item_profile_id: (1, "item-profile-revision"),
            items.memo_id: (1, "memo-revision"),
            items.memo_profile_id: (1, "memo-profile-revision"),
        }
        await verify_graph(db=db)

    def _schema_file_without_the_note_kind(self, items: _Items) -> SchemaRoot:
        schema_file = self._schema_file_after_the_rename(items)
        schema_file.nodes = [node for node in schema_file.nodes if node.kind != NOTE]
        return schema_file

    async def test_generic_attribute_removed_from_its_own_profiles_and_from_the_kind_that_inherits_it(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, items: _Items
    ) -> None:
        schema_file = self._schema_file_without_the_note_kind(items)
        schema_file.generics[0].get_attribute(name="version").state = HashableModelState.ABSENT

        await _load_schema_file(db=db, branch=default_branch_scope_class, schema_file=schema_file)

        assert {
            node_id: await _count_active_attributes(
                db=db, branch=default_branch_scope_class, node_id=node_id, attribute_name="version"
            )
            for node_id in (items.item_profile_id, items.memo_id, items.memo_profile_id)
        } == {items.item_profile_id: 0, items.memo_id: 0, items.memo_profile_id: 0}
        await verify_graph(db=db)

    async def test_generic_removed_with_the_kind_that_inherits_it(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, items: _Items
    ) -> None:
        schema_file = self._schema_file_without_the_note_kind(items)
        item_schema = schema_file.generics[0]
        item_schema.attributes = [attribute for attribute in item_schema.attributes if attribute.name != "version"]
        for schema in [*schema_file.generics, *schema_file.nodes]:
            schema.state = HashableModelState.ABSENT

        await _load_schema_file(db=db, branch=default_branch_scope_class, schema_file=schema_file)

        for node_id in (items.item_profile_id, items.memo_id, items.memo_profile_id):
            assert await NodeManager.get_one(db=db, id=node_id, branch=default_branch_scope_class) is None
        await verify_graph(db=db)


MEMORANDUM = "TestingMemorandum"


class TestLoadThatRenamesAndAddsAttributesOfAGeneric:
    """One load on a generic with `revision`, a note kind with its own attributes and a memo kind that only inherits.

    The note kind defines its own `revision` and its own read-only `label`. The load renames `revision` of the
    generic to `version`, adds `label` to the generic and renames the memo kind. The schema, the data and the load
    run once for the class, and no test changes them.
    """

    def _schema_file(self, revision_name: str, revision_id: str | None, memo_id: str | None) -> SchemaRoot:
        schema_root = _item_schema_file(revision_name=revision_name, revision_id=revision_id)
        item_schema = schema_root.generics[0]
        item_schema.get_attribute(name=revision_name).default_value = "draft"
        next(node for node in schema_root.nodes if node.kind == NOTE).attributes.append(
            AttributeSchema(name="label", kind="Text", optional=True, read_only=True)
        )
        if memo_id is not None:
            item_schema.attributes.append(AttributeSchema(name="label", kind="Text", optional=True))
            memo_schema = next(node for node in schema_root.nodes if node.kind == MEMO)
            memo_schema.id = memo_id
            memo_schema.name = "Memorandum"
        return schema_root

    @pytest.fixture(scope="class")
    async def node_ids(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, str]:
        branch = default_branch_scope_class
        registry.schema.register_schema(schema=SchemaRoot(generics=[core_object_template]), branch=branch.name)
        revision_id = await _store_schema(
            db=db,
            branch=branch,
            schema_file=self._schema_file(revision_name="revision", revision_id=None, memo_id=None),
        )
        memo_id = registry.schema.get_schema_branch(name=branch.name).get_node(name=MEMO, duplicate=False).id
        assert memo_id
        node_ids = {
            f"{prefix}{kind}": await _create_node(
                db=db,
                branch=branch,
                kind=f"{prefix}{kind}",
                revision=f"{prefix}{kind}-revision",
                **{name_field: f"{prefix}{kind}"},
            )
            for kind in (NOTE, MEMO)
            for prefix, name_field in (("", "name"), ("Profile", "profile_name"), ("Template", "template_name"))
        }

        await _load_schema_file(
            db=db,
            branch=branch,
            schema_file=self._schema_file(revision_name="version", revision_id=revision_id, memo_id=memo_id),
        )
        return node_ids

    async def _attribute_counts(
        self, db: InfrahubDatabase, branch: Branch, node_ids: dict[str, str], kinds: tuple[str, ...]
    ) -> dict[str, dict[str, int]]:
        """Return, by kind before the load, how many active attributes with each name its node has."""
        return {
            kind: {
                attribute_name: await _count_active_attributes(
                    db=db, branch=branch, node_id=node_ids[kind], attribute_name=attribute_name
                )
                for attribute_name in ("revision", "version", "label")
            }
            for kind in kinds
        }

    async def test_kind_that_defines_the_previous_name_keeps_its_attribute_and_gets_the_renamed_one(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, node_ids: dict[str, str]
    ) -> None:
        counts = await self._attribute_counts(
            db=db,
            branch=default_branch_scope_class,
            node_ids=node_ids,
            kinds=(NOTE, f"Profile{NOTE}", f"Template{NOTE}"),
        )

        assert counts == {
            NOTE: {"revision": 1, "version": 1, "label": 1},
            f"Profile{NOTE}": {"revision": 1, "version": 1, "label": 0},
            f"Template{NOTE}": {"revision": 1, "version": 1, "label": 0},
        }
        note = await NodeManager.get_one(
            db=db, id=node_ids[NOTE], branch=default_branch_scope_class, raise_on_error=True
        )
        assert note.get_attribute(name="revision").value == f"{NOTE}-revision"
        assert note.get_attribute(name="version").value == "draft"

    async def test_kind_renamed_in_the_same_load_holds_the_renamed_and_the_added_attribute_once(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, node_ids: dict[str, str]
    ) -> None:
        counts = await self._attribute_counts(
            db=db,
            branch=default_branch_scope_class,
            node_ids=node_ids,
            kinds=(MEMO, f"Profile{MEMO}", f"Template{MEMO}"),
        )

        assert counts == {
            MEMO: {"revision": 0, "version": 1, "label": 1},
            f"Profile{MEMO}": {"revision": 0, "version": 1, "label": 1},
            f"Template{MEMO}": {"revision": 0, "version": 1, "label": 1},
        }
        versions_by_kind = {}
        for kind in (MEMO, f"Profile{MEMO}", f"Template{MEMO}"):
            node = await NodeManager.get_one(
                db=db, id=node_ids[kind], branch=default_branch_scope_class, raise_on_error=True
            )
            versions_by_kind[node.get_kind()] = node.get_attribute(name="version").value
        assert versions_by_kind == {
            MEMORANDUM: f"{MEMO}-revision",
            f"Profile{MEMORANDUM}": f"Profile{MEMO}-revision",
            f"Template{MEMORANDUM}": f"Template{MEMO}-revision",
        }
        await verify_graph(db=db)


def _profile_support_schema_file(
    is_item_revision_read_only: bool = False, item_uniqueness_constraints: list[list[str]] | None = None
) -> SchemaRoot:
    """Return the schema file of the item generic, three kinds that each define their own `revision` and one that inherits it.

    The note kind has its own uniqueness constraint, so it takes none from the generic. The memo kind has none, so it
    takes the constraints of the generic. The `revision` of the draft kind is read-only, so its profiles hold none.
    The sheet kind defines no attribute. The note kind and the sheet kind have object templates.
    """
    schema_root = _item_schema_file(memo_attribute_names=("revision",), has_templates=False)
    item_schema = schema_root.generics[0]
    item_schema.get_attribute(name="revision").read_only = is_item_revision_read_only
    item_schema.uniqueness_constraints = item_uniqueness_constraints
    note_schema = next(node for node in schema_root.nodes if node.kind == NOTE)
    note_schema.uniqueness_constraints = [["name__value"]]
    note_schema.generate_template = True
    schema_root.nodes.extend(
        [
            NodeSchema(
                name="Draft",
                namespace="Testing",
                inherit_from=[ITEM],
                uniqueness_constraints=[["name__value"]],
                attributes=[AttributeSchema(name="revision", kind="Text", optional=True, read_only=True)],
            ),
            NodeSchema(name="Sheet", namespace="Testing", inherit_from=[ITEM], generate_template=True),
        ]
    )
    return schema_root


class TestProfileSupportChangeOfAGenericAttribute:
    """Loads that change whether profiles and object templates support `revision` of a generic.

    Three inheriting kinds define `revision` themselves and one inherits it. The schema, the profiles and the object
    templates are loaded once for the class, and the tests run in this order, each on what the test before it left:
    1. the attribute of the generic becomes read-only;
    2. the attribute of the generic is no longer read-only;
    3. the generic gets a uniqueness constraint on the attribute.
    """

    @pytest.fixture(scope="class")
    async def profile_ids(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, str]:
        branch = default_branch_scope_class
        registry.schema.register_schema(schema=SchemaRoot(generics=[core_object_template]), branch=branch.name)
        await _store_schema(db=db, branch=branch, schema_file=_profile_support_schema_file())
        profile_ids = {
            kind: await _create_node(
                db=db, branch=branch, kind=f"Profile{kind}", profile_name=f"{kind}-profile", revision=f"{kind}-revision"
            )
            for kind in (ITEM, NOTE, MEMO)
        }
        profile_ids[DRAFT] = await _create_node(
            db=db, branch=branch, kind=f"Profile{DRAFT}", profile_name=f"{DRAFT}-profile"
        )
        return profile_ids

    @pytest.fixture(scope="class")
    async def template_ids(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, profile_ids: dict[str, str]
    ) -> dict[str, str]:
        return {
            kind: await _create_node(
                db=db,
                branch=default_branch_scope_class,
                kind=f"Template{kind}",
                template_name=f"{kind}-template",
                revision=f"{kind}-template-revision",
            )
            for kind in (NOTE, SHEET)
        }

    async def _revisions(
        self, db: InfrahubDatabase, branch: Branch, node_ids: dict[str, str]
    ) -> dict[str, tuple[int, str | None]]:
        """Return, by kind, how many active `revision` attributes its node has and the value that a read returns."""
        revisions: dict[str, tuple[int, str | None]] = {}
        for kind, node_id in node_ids.items():
            node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
            has_revision = "revision" in node.get_schema().attribute_names
            revisions[kind] = (
                await _count_active_attributes(db=db, branch=branch, node_id=node_id, attribute_name="revision"),
                node.get_attribute(name="revision").value if has_revision else None,
            )
        return revisions

    async def test_read_only_on_the_generic_removes_the_attribute_from_its_own_profiles_and_templates_only(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        profile_ids: dict[str, str],
        template_ids: dict[str, str],
    ) -> None:
        migration_names = await _load_schema_file(
            db=db,
            branch=default_branch_scope_class,
            schema_file=_profile_support_schema_file(is_item_revision_read_only=True),
        )

        assert migration_names == ["attribute.read_only.update"]
        assert await self._revisions(db=db, branch=default_branch_scope_class, node_ids=profile_ids) == {
            ITEM: (0, None),
            NOTE: (1, f"{NOTE}-revision"),
            MEMO: (1, f"{MEMO}-revision"),
            DRAFT: (0, None),
        }
        assert await self._revisions(db=db, branch=default_branch_scope_class, node_ids=template_ids) == {
            NOTE: (1, f"{NOTE}-template-revision"),
            SHEET: (0, None),
        }
        await verify_graph(db=db)

    async def test_read_only_removed_on_the_generic_adds_the_attribute_to_its_own_profiles_and_templates_only(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        profile_ids: dict[str, str],
        template_ids: dict[str, str],
    ) -> None:
        await _load_schema_file(db=db, branch=default_branch_scope_class, schema_file=_profile_support_schema_file())

        assert await self._revisions(db=db, branch=default_branch_scope_class, node_ids=profile_ids) == {
            ITEM: (1, None),
            NOTE: (1, f"{NOTE}-revision"),
            MEMO: (1, f"{MEMO}-revision"),
            DRAFT: (0, None),
        }
        assert await self._revisions(db=db, branch=default_branch_scope_class, node_ids=template_ids) == {
            NOTE: (1, f"{NOTE}-template-revision"),
            SHEET: (1, None),
        }
        await verify_graph(db=db)

    async def test_uniqueness_constraint_on_the_generic_removes_the_attribute_from_the_profiles_and_templates_of_the_kinds_that_take_it(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        profile_ids: dict[str, str],
        template_ids: dict[str, str],
    ) -> None:
        await _load_schema_file(
            db=db,
            branch=default_branch_scope_class,
            schema_file=_profile_support_schema_file(item_uniqueness_constraints=[["revision__value"]]),
        )

        assert await self._revisions(db=db, branch=default_branch_scope_class, node_ids=profile_ids) == {
            ITEM: (0, None),
            NOTE: (1, f"{NOTE}-revision"),
            MEMO: (0, None),
            DRAFT: (0, None),
        }
        assert await self._revisions(db=db, branch=default_branch_scope_class, node_ids=template_ids) == {
            NOTE: (1, f"{NOTE}-template-revision"),
            SHEET: (0, None),
        }
        await verify_graph(db=db)
