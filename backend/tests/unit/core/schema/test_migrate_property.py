from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry

if TYPE_CHECKING:
    from collections.abc import Callable


def kind_entries(names: list[str] | None) -> list[KindMigrateEntry] | None:
    if names is None:
        return None
    return [KindMigrateEntry(name=name, namespace="Infra") for name in names]


def element_entries(names: list[str] | None) -> list[ElementMigrateEntry] | None:
    if names is None:
        return None
    return [ElementMigrateEntry(name=name.lower()) for name in names]


@dataclass
class MigrateHolderTestCase:
    name: str
    build: Callable[[list[str] | None], NodeSchema | GenericSchema | AttributeSchema | RelationshipSchema]


MIGRATE_HOLDER_TEST_CASES: list[MigrateHolderTestCase] = [
    MigrateHolderTestCase(
        name="node",
        build=lambda names: NodeSchema(name="Device", namespace="Dcim", migrate=kind_entries(names)),
    ),
    MigrateHolderTestCase(
        name="generic",
        build=lambda names: GenericSchema(name="Interface", namespace="Dcim", migrate=kind_entries(names)),
    ),
    MigrateHolderTestCase(
        name="attribute",
        build=lambda names: AttributeSchema(name="hostname", kind="Text", migrate=element_entries(names)),
    ),
    MigrateHolderTestCase(
        name="relationship",
        build=lambda names: RelationshipSchema(
            name="site", peer="DcimSite", optional=True, migrate=element_entries(names)
        ),
    ),
]


@pytest.mark.parametrize("test_case", MIGRATE_HOLDER_TEST_CASES, ids=lambda test_case: test_case.name)
def test_update_replaces_the_stored_migrate_list(test_case: MigrateHolderTestCase) -> None:
    stored = test_case.build(["Alpha", "Beta"])

    stored.update(test_case.build(["Gamma", "Alpha"]))

    assert stored.migrate is not None
    assert [(entry.name or "").lower() for entry in stored.migrate] == ["gamma", "alpha"]


@pytest.mark.parametrize("test_case", MIGRATE_HOLDER_TEST_CASES, ids=lambda test_case: test_case.name)
def test_hash_ignores_the_order_of_the_migrate_entries(test_case: MigrateHolderTestCase) -> None:
    in_order = test_case.build(["Alpha", "Beta", "Gamma"])
    reordered = test_case.build(["Gamma", "Alpha", "Beta"])

    assert in_order.get_hash() == reordered.get_hash()


@pytest.mark.parametrize("test_case", MIGRATE_HOLDER_TEST_CASES, ids=lambda test_case: test_case.name)
def test_hash_differs_for_different_migrate_entries(test_case: MigrateHolderTestCase) -> None:
    original = test_case.build(["Alpha", "Beta"])
    changed = test_case.build(["Alpha", "Gamma"])

    assert original.get_hash() != changed.get_hash()


@pytest.mark.parametrize("test_case", MIGRATE_HOLDER_TEST_CASES, ids=lambda test_case: test_case.name)
def test_element_without_migrate_has_none(test_case: MigrateHolderTestCase) -> None:
    assert test_case.build(None).migrate is None
