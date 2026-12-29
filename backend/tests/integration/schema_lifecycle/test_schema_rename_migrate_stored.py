from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.yaml import SchemaFile

from infrahub.core import registry
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry
from infrahub.database.validation import verify_graph

from .shared import TestSchemaLifecycleBase

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

NAMESPACE = "Testing"
OWNER_KIND = "TestingOwner"


class Holder(Enum):
    GENERIC = "generic"
    NODE = "node"
    ATTRIBUTE = "attribute"
    RELATIONSHIP = "relationship"
    GENERIC_ATTRIBUTE = "generic_attribute"


KIND_HOLDERS = frozenset({Holder.GENERIC, Holder.NODE})


class KeyAbsent(Enum):
    ABSENT = "absent"


MigrateValue = list[str] | None | KeyAbsent
StoredEntries = frozenset[KindMigrateEntry] | frozenset[ElementMigrateEntry] | None


@dataclass(frozen=True)
class PetNames:
    """The names of the elements of the pets schema; each field is named after the holder it names."""

    generic: str = "Animal"
    node: str = "Dog"
    attribute: str = "breed"
    relationship: str = "owner"
    generic_attribute: str = "nickname"

    def of(self, holder: Holder) -> str:
        match holder:
            case Holder.GENERIC:
                return self.generic
            case Holder.NODE:
                return self.node
            case Holder.ATTRIBUTE:
                return self.attribute
            case Holder.RELATIONSHIP:
                return self.relationship
            case Holder.GENERIC_ATTRIBUTE:
                return self.generic_attribute

    def renamed(self, holder: Holder, name: str) -> PetNames:
        return dataclasses.replace(self, **{holder.value: name})


def _set_migrate(definition: dict[str, Any], value: MigrateValue) -> None:
    if value is KeyAbsent.ABSENT:
        return
    definition["migrate"] = None if value is None else [{"name": name} for name in value]


def _pets_schema(names: PetNames, migrate: dict[Holder, MigrateValue]) -> dict[str, Any]:
    generic_attribute: dict[str, Any] = {"name": names.generic_attribute, "kind": "Text", "optional": True}
    generic: dict[str, Any] = {"name": names.generic, "namespace": NAMESPACE, "attributes": [generic_attribute]}
    attribute: dict[str, Any] = {"name": names.attribute, "kind": "Text", "optional": True}
    relationship: dict[str, Any] = {
        "name": names.relationship,
        "peer": OWNER_KIND,
        "cardinality": "one",
        "optional": True,
    }
    node: dict[str, Any] = {
        "name": names.node,
        "namespace": NAMESPACE,
        "inherit_from": [f"{NAMESPACE}{names.generic}"],
        "attributes": [attribute],
        "relationships": [relationship],
    }
    definitions = {
        Holder.GENERIC: generic,
        Holder.NODE: node,
        Holder.ATTRIBUTE: attribute,
        Holder.RELATIONSHIP: relationship,
        Holder.GENERIC_ATTRIBUTE: generic_attribute,
    }
    for holder, value in migrate.items():
        _set_migrate(definition=definitions[holder], value=value)
    owner = {
        "name": "Owner",
        "namespace": NAMESPACE,
        "attributes": [{"name": "name", "kind": "Text", "unique": True}],
    }
    return {"version": "1.0", "generics": [generic], "nodes": [node, owner]}


def _entries(holder: Holder, names: list[str]) -> StoredEntries:
    if holder in KIND_HOLDERS:
        return frozenset(KindMigrateEntry(name=name) for name in names)
    return frozenset(ElementMigrateEntry(name=name) for name in names)


def _holder_migrate(schema: SchemaBranch, names: PetNames, holder: Holder) -> StoredEntries:
    generic = schema.get_generic(name=f"{NAMESPACE}{names.generic}", duplicate=False)
    node = schema.get_node(name=f"{NAMESPACE}{names.node}", duplicate=False)
    match holder:
        case Holder.GENERIC:
            kind_migrate = generic.migrate
            return None if kind_migrate is None else frozenset(kind_migrate)
        case Holder.NODE:
            kind_migrate = node.migrate
            return None if kind_migrate is None else frozenset(kind_migrate)
        case Holder.ATTRIBUTE:
            element_migrate = node.get_attribute(name=names.attribute).migrate
        case Holder.RELATIONSHIP:
            element_migrate = node.get_relationship(name=names.relationship).migrate
        case Holder.GENERIC_ATTRIBUTE:
            element_migrate = generic.get_attribute(name=names.generic_attribute).migrate
    return None if element_migrate is None else frozenset(element_migrate)


async def _stored_migrate(
    db: InfrahubDatabase, names: PetNames, holders: list[Holder], branch: str | None = None
) -> dict[Holder, StoredEntries]:
    schema = await registry.schema.load_schema_from_db(db=db, branch=branch or registry.default_branch)
    return {holder: _holder_migrate(schema=schema, names=names, holder=holder) for holder in holders}


async def _load(client: InfrahubClient, schemas: list[dict[str, Any]], branch: str | None = None) -> dict[str, Any]:
    """Load the files and return the body; a load that fails the comparison of its two builds answers 422."""
    response = await client._post(
        url=f"{client.address}/api/schema/load?branch={branch or registry.default_branch}",
        payload={"schemas": schemas},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "errors" not in body
    return body


def _renamed_warning(holder: Holder, names: PetNames, previous: str) -> dict[str, Any]:
    if holder in KIND_HOLDERS:
        return {
            "type": "renamed",
            "kinds": [{"kind": f"{NAMESPACE}{names.of(holder)}", "field": None}],
            "message": f"Renamed from '{NAMESPACE}{previous}' through 'migrate'",
        }
    parent = names.generic if holder == Holder.GENERIC_ATTRIBUTE else names.node
    return {
        "type": "renamed",
        "kinds": [{"kind": f"{NAMESPACE}{parent}", "field": names.of(holder)}],
        "message": f"Renamed from '{previous}' through 'migrate'",
    }


STORED_HOLDERS = [Holder.GENERIC, Holder.NODE, Holder.ATTRIBUTE, Holder.RELATIONSHIP]

PREVIOUS_NAMES: dict[Holder, tuple[str, str, str]] = {
    Holder.GENERIC: ("Pet", "Fauna", "Critter"),
    Holder.NODE: ("Canine", "Mutt", "Pooch"),
    Holder.ATTRIBUTE: ("variety", "stock", "pedigree"),
    Holder.RELATIONSHIP: ("guardian", "handler", "carer"),
}


def _previous(holder: Holder, *positions: int) -> list[str]:
    return [PREVIOUS_NAMES[holder][position] for position in positions]


def _stored(*positions: int) -> dict[Holder, StoredEntries]:
    return {holder: _entries(holder=holder, names=_previous(holder, *positions)) for holder in STORED_HOLDERS}


class PetsSchemaLoaded(TestSchemaLifecycleBase):
    """Loads the pets schema without `migrate` first, so that `migrate` lists name elements that exist."""

    @pytest.fixture(scope="class", autouse=True)
    async def pets_schema_loaded(self, client: InfrahubClient) -> None:
        body = await _load(client=client, schemas=[_pets_schema(names=PetNames(), migrate={})])
        assert body["warnings"] == []


@dataclass(frozen=True)
class StoredListLoad:
    name: str
    value: dict[Holder, MigrateValue]
    expected: dict[Holder, StoredEntries]


def _every_holder(positions: list[int] | KeyAbsent | None) -> dict[Holder, MigrateValue]:
    if positions is None or positions is KeyAbsent.ABSENT:
        return dict.fromkeys(STORED_HOLDERS, positions)
    return {holder: _previous(holder, *positions) for holder in STORED_HOLDERS}


class TestStoredMigrateWithoutRename(PetsSchemaLoaded):
    """Each load sets the same value on the four holders and renames nothing; the loads run in order."""

    @pytest.mark.parametrize(
        "load",
        [
            StoredListLoad(name="first-list", value=_every_holder([0, 1]), expected=_stored(0, 1)),
            StoredListLoad(name="entry-left-out", value=_every_holder([0]), expected=_stored(0)),
            StoredListLoad(name="new-list", value=_every_holder([1, 2]), expected=_stored(1, 2)),
            StoredListLoad(name="key-absent", value=_every_holder(KeyAbsent.ABSENT), expected=_stored(1, 2)),
            StoredListLoad(name="null", value=_every_holder(None), expected=dict.fromkeys(STORED_HOLDERS)),
            StoredListLoad(name="list-after-clear", value=_every_holder([0]), expected=_stored(0)),
            StoredListLoad(name="empty-list", value=_every_holder([]), expected=dict.fromkeys(STORED_HOLDERS)),
        ],
        ids=lambda load: load.name,
    )
    async def test_load_replaces_the_stored_list(
        self, db: InfrahubDatabase, client: InfrahubClient, load: StoredListLoad
    ) -> None:
        names = PetNames()

        body = await _load(client=client, schemas=[_pets_schema(names=names, migrate=load.value)])

        assert body["warnings"] == []
        assert await _stored_migrate(db=db, names=names, holders=STORED_HOLDERS) == load.expected

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


@dataclass(frozen=True)
class RenameCase:
    """A holder renamed through its own list, and the element renamed through `migrate` when the holder has none."""

    holder: Holder
    own_names: tuple[str, str, str]
    other: Holder
    other_names: tuple[str, str, str, str]

    def names(self, own: int, other: int) -> PetNames:
        return (
            PetNames()
            .renamed(holder=self.holder, name=self.own_names[own])
            .renamed(holder=self.other, name=self.other_names[other])
        )

    def entries(self, *positions: int) -> list[str]:
        return _previous(self.holder, *positions)


class StoredMigrateWithRenameSteps(PetsSchemaLoaded):
    """Every load renames an element through `migrate`; the subclasses choose the holder."""

    @pytest.fixture(scope="class")
    def case(self) -> RenameCase:
        raise NotImplementedError

    async def _load_and_check(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        case: RenameCase,
        names: PetNames,
        migrate: dict[Holder, MigrateValue],
        expected_warnings: list[dict[str, Any]],
        expected: StoredEntries,
    ) -> None:
        body = await _load(client=client, schemas=[_pets_schema(names=names, migrate=migrate)])

        assert body["warnings"] == expected_warnings
        assert await _stored_migrate(db=db, names=names, holders=[case.holder]) == {case.holder: expected}

    async def test_step_01_store_entries(self, db: InfrahubDatabase, client: InfrahubClient, case: RenameCase) -> None:
        await self._load_and_check(
            db=db,
            client=client,
            case=case,
            names=case.names(own=0, other=0),
            migrate={case.holder: case.entries(0, 1)},
            expected_warnings=[],
            expected=_entries(holder=case.holder, names=case.entries(0, 1)),
        )

    async def test_step_02_rename_with_an_entry_left_out(
        self, db: InfrahubDatabase, client: InfrahubClient, case: RenameCase
    ) -> None:
        names = case.names(own=1, other=0)
        file_list = [case.own_names[0], *case.entries(0)]

        await self._load_and_check(
            db=db,
            client=client,
            case=case,
            names=names,
            migrate={case.holder: file_list},
            expected_warnings=[_renamed_warning(holder=case.holder, names=names, previous=case.own_names[0])],
            expected=_entries(holder=case.holder, names=file_list),
        )

    async def test_step_03_rename_with_a_new_list(
        self, db: InfrahubDatabase, client: InfrahubClient, case: RenameCase
    ) -> None:
        names = case.names(own=2, other=0)
        file_list = [case.own_names[1], *case.entries(2)]

        await self._load_and_check(
            db=db,
            client=client,
            case=case,
            names=names,
            migrate={case.holder: file_list},
            expected_warnings=[_renamed_warning(holder=case.holder, names=names, previous=case.own_names[1])],
            expected=_entries(holder=case.holder, names=file_list),
        )

    async def test_step_04_rename_with_the_key_absent(
        self, db: InfrahubDatabase, client: InfrahubClient, case: RenameCase
    ) -> None:
        names = case.names(own=2, other=1)

        await self._load_and_check(
            db=db,
            client=client,
            case=case,
            names=names,
            migrate={case.holder: KeyAbsent.ABSENT, case.other: [case.other_names[0]]},
            expected_warnings=[_renamed_warning(holder=case.other, names=names, previous=case.other_names[0])],
            expected=_entries(holder=case.holder, names=[case.own_names[1], *case.entries(2)]),
        )

    async def test_step_05_rename_with_null(
        self, db: InfrahubDatabase, client: InfrahubClient, case: RenameCase
    ) -> None:
        names = case.names(own=2, other=2)

        await self._load_and_check(
            db=db,
            client=client,
            case=case,
            names=names,
            migrate={case.holder: None, case.other: [case.other_names[1]]},
            expected_warnings=[_renamed_warning(holder=case.other, names=names, previous=case.other_names[1])],
            expected=None,
        )

    async def test_step_06_store_entries_again(
        self, db: InfrahubDatabase, client: InfrahubClient, case: RenameCase
    ) -> None:
        await self._load_and_check(
            db=db,
            client=client,
            case=case,
            names=case.names(own=2, other=2),
            migrate={case.holder: case.entries(0)},
            expected_warnings=[],
            expected=_entries(holder=case.holder, names=case.entries(0)),
        )

    async def test_step_07_rename_with_an_empty_list(
        self, db: InfrahubDatabase, client: InfrahubClient, case: RenameCase
    ) -> None:
        names = case.names(own=2, other=3)

        await self._load_and_check(
            db=db,
            client=client,
            case=case,
            names=names,
            migrate={case.holder: [], case.other: [case.other_names[2]]},
            expected_warnings=[_renamed_warning(holder=case.other, names=names, previous=case.other_names[2])],
            expected=None,
        )

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


class TestStoredMigrateWithRenameOfGeneric(StoredMigrateWithRenameSteps):
    @pytest.fixture(scope="class")
    def case(self) -> RenameCase:
        return RenameCase(
            holder=Holder.GENERIC,
            own_names=("Animal", "Creature", "Beast"),
            other=Holder.GENERIC_ATTRIBUTE,
            other_names=("nickname", "alias", "moniker", "handle"),
        )


class TestStoredMigrateWithRenameOfNode(StoredMigrateWithRenameSteps):
    @pytest.fixture(scope="class")
    def case(self) -> RenameCase:
        return RenameCase(
            holder=Holder.NODE,
            own_names=("Dog", "Puppy", "Hound"),
            other=Holder.ATTRIBUTE,
            other_names=("breed", "race", "strain", "lineage"),
        )


class TestStoredMigrateWithRenameOfAttribute(StoredMigrateWithRenameSteps):
    @pytest.fixture(scope="class")
    def case(self) -> RenameCase:
        return RenameCase(
            holder=Holder.ATTRIBUTE,
            own_names=("breed", "race", "strain"),
            other=Holder.NODE,
            other_names=("Dog", "Puppy", "Hound", "Doggo"),
        )


class TestStoredMigrateWithRenameOfRelationship(StoredMigrateWithRenameSteps):
    @pytest.fixture(scope="class")
    def case(self) -> RenameCase:
        return RenameCase(
            holder=Holder.RELATIONSHIP,
            own_names=("owner", "keeper", "master"),
            other=Holder.NODE,
            other_names=("Dog", "Puppy", "Hound", "Doggo"),
        )


def _pets_yaml(migrate_line: str) -> str:
    """Return the pets schema as YAML, with `migrate_line` as the `migrate` key of each of the four holders."""
    return f"""---
version: "1.0"
generics:
  - name: Animal
    namespace: Testing
    {migrate_line}
    attributes:
      - name: nickname
        kind: Text
        optional: true
nodes:
  - name: Dog
    namespace: Testing
    inherit_from: ["TestingAnimal"]
    {migrate_line}
    attributes:
      - name: breed
        kind: Text
        optional: true
        {migrate_line}
    relationships:
      - name: owner
        peer: TestingOwner
        cardinality: one
        optional: true
        {migrate_line}
  - name: Owner
    namespace: Testing
    attributes:
      - name: name
        kind: Text
        unique: true
"""


def _schema_file_payload(directory: Path, file_name: str, content: str) -> dict[str, Any]:
    path = directory / file_name
    path.write_text(content)
    [schema_file] = SchemaFile.load_file_from_disk(path=path)
    assert schema_file.valid, schema_file.error_message
    return schema_file.payload


class TestStoredMigrateFromSchemaFile(PetsSchemaLoaded):
    @pytest.fixture(scope="class")
    def files_directory(self, tmp_path_factory: pytest.TempPathFactory) -> Path:
        return tmp_path_factory.mktemp("migrate_schema_files")

    async def test_step_01_store_entries(self, db: InfrahubDatabase, client: InfrahubClient) -> None:
        names = PetNames()

        body = await _load(client=client, schemas=[_pets_schema(names=names, migrate=_every_holder([0]))])

        assert body["warnings"] == []
        assert await _stored_migrate(db=db, names=names, holders=STORED_HOLDERS) == _stored(0)

    async def test_step_02_key_with_no_value_keeps_the_entries(
        self, db: InfrahubDatabase, client: InfrahubClient, files_directory: Path
    ) -> None:
        payload = _schema_file_payload(
            directory=files_directory, file_name="no_value.yml", content=_pets_yaml(migrate_line="migrate:")
        )

        body = await _load(client=client, schemas=[payload])

        assert body["warnings"] == []
        assert body["schema_updated"] is False
        assert await _stored_migrate(db=db, names=PetNames(), holders=STORED_HOLDERS) == _stored(0)

    async def test_step_03_null_removes_the_entries(
        self, db: InfrahubDatabase, client: InfrahubClient, files_directory: Path
    ) -> None:
        payload = _schema_file_payload(
            directory=files_directory, file_name="null.yml", content=_pets_yaml(migrate_line="migrate: null")
        )

        body = await _load(client=client, schemas=[payload])

        assert body["warnings"] == []
        assert body["schema_updated"] is True
        assert await _stored_migrate(db=db, names=PetNames(), holders=STORED_HOLDERS) == dict.fromkeys(STORED_HOLDERS)

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


CONFLICT_HOLDERS = [Holder.NODE, Holder.ATTRIBUTE]


class TestMigrateChangedOnBothBranchesMerge(PetsSchemaLoaded):
    @pytest.fixture(scope="class")
    async def branch_name(self, client: InfrahubClient) -> str:
        await _load(
            client=client,
            schemas=[
                _pets_schema(names=PetNames(), migrate={holder: _previous(holder, 0) for holder in CONFLICT_HOLDERS})
            ],
        )
        branch = await client.branch.create(branch_name="migrate-conflict", sync_with_git=False)
        return branch.name

    async def test_step_01_change_the_lists_on_both_branches(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_name: str
    ) -> None:
        for branch, position in [(registry.default_branch, 1), (branch_name, 2)]:
            await _load(
                client=client,
                schemas=[
                    _pets_schema(
                        names=PetNames(), migrate={holder: _previous(holder, position) for holder in CONFLICT_HOLDERS}
                    )
                ],
                branch=branch,
            )

        assert await _stored_migrate(db=db, names=PetNames(), holders=CONFLICT_HOLDERS, branch=branch_name) == {
            Holder.NODE: frozenset({KindMigrateEntry(name="Pooch")}),
            Holder.ATTRIBUTE: frozenset({ElementMigrateEntry(name="pedigree")}),
        }

    async def test_step_02_merge_is_refused_for_the_conflict(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_name: str
    ) -> None:
        with pytest.raises(GraphQLError) as exc:
            await client.branch.merge(branch_name=branch_name)

        assert await _stored_migrate(db=db, names=PetNames(), holders=CONFLICT_HOLDERS) == {
            Holder.NODE: frozenset({KindMigrateEntry(name="Mutt")}),
            Holder.ATTRIBUTE: frozenset({ElementMigrateEntry(name="stock")}),
        }
        assert [error["message"] for error in exc.value.errors] == [
            "Schema revision 'testingdog_migrate_update_and_1_more' (version 3): The conflict on the property"
            " 'migrate' of the kind 'TestingDog' is not resolved. Select the branch to keep for this conflict"
            " in a proposed change, and merge the proposed change."
        ]

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


CLEARED_ON_BRANCH_HOLDERS = [Holder.GENERIC, Holder.NODE, Holder.ATTRIBUTE]


class TestMigrateClearedOnBranchMerge(PetsSchemaLoaded):
    @pytest.fixture(scope="class")
    async def branch_name(self, db: InfrahubDatabase, client: InfrahubClient) -> str:
        await _load(
            client=client,
            schemas=[
                _pets_schema(
                    names=PetNames(), migrate={holder: _previous(holder, 0, 1) for holder in CLEARED_ON_BRANCH_HOLDERS}
                )
            ],
        )
        assert await _stored_migrate(db=db, names=PetNames(), holders=CLEARED_ON_BRANCH_HOLDERS) == {
            Holder.GENERIC: frozenset({KindMigrateEntry(name="Pet"), KindMigrateEntry(name="Fauna")}),
            Holder.NODE: frozenset({KindMigrateEntry(name="Canine"), KindMigrateEntry(name="Mutt")}),
            Holder.ATTRIBUTE: frozenset({ElementMigrateEntry(name="variety"), ElementMigrateEntry(name="stock")}),
        }
        branch = await client.branch.create(branch_name="migrate-clear", sync_with_git=False)
        return branch.name

    async def test_step_01_clear_on_the_branch(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_name: str
    ) -> None:
        body = await _load(
            client=client,
            schemas=[_pets_schema(names=PetNames(), migrate={holder: [] for holder in CLEARED_ON_BRANCH_HOLDERS})],
            branch=branch_name,
        )

        assert body["warnings"] == []
        assert await _stored_migrate(
            db=db, names=PetNames(), holders=CLEARED_ON_BRANCH_HOLDERS, branch=branch_name
        ) == dict.fromkeys(CLEARED_ON_BRANCH_HOLDERS)

    async def test_step_02_merge_clears_the_default_branch(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_name: str
    ) -> None:
        assert await client.branch.merge(branch_name=branch_name) is True

        assert await _stored_migrate(db=db, names=PetNames(), holders=CLEARED_ON_BRANCH_HOLDERS) == dict.fromkeys(
            CLEARED_ON_BRANCH_HOLDERS
        )
        default_schema = registry.schema.get_schema_branch(name=registry.default_branch)
        assert _holder_migrate(schema=default_schema, names=PetNames(), holder=Holder.GENERIC) is None
        assert _holder_migrate(schema=default_schema, names=PetNames(), holder=Holder.NODE) is None
        assert _holder_migrate(schema=default_schema, names=PetNames(), holder=Holder.ATTRIBUTE) is None

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)
