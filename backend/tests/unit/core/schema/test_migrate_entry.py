from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import ValidationError

from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry


@dataclass
class FrozenEntryTestCase:
    name: str
    entry: KindMigrateEntry | ElementMigrateEntry
    field: str


FROZEN_ENTRY_TEST_CASES: list[FrozenEntryTestCase] = [
    FrozenEntryTestCase(
        name="kind_entry_name",
        entry=KindMigrateEntry(name="Device", namespace="Infra"),
        field="name",
    ),
    FrozenEntryTestCase(
        name="kind_entry_namespace",
        entry=KindMigrateEntry(name="Device", namespace="Infra"),
        field="namespace",
    ),
    FrozenEntryTestCase(
        name="element_entry_name",
        entry=ElementMigrateEntry(name="hostname"),
        field="name",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FROZEN_ENTRY_TEST_CASES])
def test_migrate_entry_cannot_be_changed_after_creation(test_case: FrozenEntryTestCase) -> None:
    with pytest.raises(ValidationError, match=r"Instance is frozen"):
        setattr(test_case.entry, test_case.field, "Changed")


def test_kind_migrate_entries_sort_by_namespace_then_name_with_unset_fields_first() -> None:
    entries = [
        KindMigrateEntry(name="Router", namespace="Infra"),
        KindMigrateEntry(namespace="Infra"),
        KindMigrateEntry(name="Switch"),
        KindMigrateEntry(name="Device", namespace="Dcim"),
        KindMigrateEntry(name="Device", namespace="Infra"),
    ]

    assert sorted(entries) == [
        KindMigrateEntry(name="Switch"),
        KindMigrateEntry(name="Device", namespace="Dcim"),
        KindMigrateEntry(namespace="Infra"),
        KindMigrateEntry(name="Device", namespace="Infra"),
        KindMigrateEntry(name="Router", namespace="Infra"),
    ]


def test_element_migrate_entries_sort_by_name() -> None:
    entries = [ElementMigrateEntry(name="serial"), ElementMigrateEntry(name="hostname")]

    assert sorted(entries) == [ElementMigrateEntry(name="hostname"), ElementMigrateEntry(name="serial")]


def test_element_migrate_entry_requires_name() -> None:
    with pytest.raises(ValidationError, match=r"name\n  Field required"):
        ElementMigrateEntry.model_validate({})
