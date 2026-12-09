from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

import pytest

from infrahub.core.schema.schema_branch import SchemaBranch
from tests.helpers.schema.car import CAR
from tests.helpers.schema.device import INTERFACE

CAR_ID = "car-id"
INTERFACE_ID = "interface-id"
INHERITING_KINDS = ["TestingPhysicalInterface", "TestingVirtualInterface"]


def _schema_branch() -> SchemaBranch:
    car = deepcopy(CAR)
    car.id = CAR_ID
    interface = deepcopy(INTERFACE)
    interface.id = INTERFACE_ID
    interface.used_by = INHERITING_KINDS
    branch = SchemaBranch(cache={}, name="test")
    branch.set(name=car.kind, schema=car)
    branch.set(name=interface.kind, schema=interface)
    return branch


@dataclass(frozen=True, kw_only=True)
class KindByIdCase:
    name: str
    kind_id: str
    expected_kind: str | None


KIND_BY_ID_CASES = [
    KindByIdCase(name="node", kind_id=CAR_ID, expected_kind="TestingCar"),
    KindByIdCase(name="generic", kind_id=INTERFACE_ID, expected_kind="TestingInterface"),
    KindByIdCase(name="missing_id", kind_id="missing-id", expected_kind=None),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in KIND_BY_ID_CASES])
def test_get_node_or_generic_by_id_or_none(case: KindByIdCase) -> None:
    node = _schema_branch().get_node_or_generic_by_id_or_none(id=case.kind_id)

    assert (node.kind if node is not None else None) == case.expected_kind


def test_get_node_or_generic_by_id_or_none_returns_a_copy_unless_asked_not_to() -> None:
    branch = _schema_branch()

    copy = branch.get_node_or_generic_by_id_or_none(id=CAR_ID)
    held = branch.get_node_or_generic_by_id_or_none(id=CAR_ID, duplicate=False)

    assert copy is not branch.get(name="TestingCar", duplicate=False)
    assert held is branch.get(name="TestingCar", duplicate=False)


@dataclass(frozen=True, kw_only=True)
class KindsInheritingCase:
    name: str
    kind: str
    expected: list[str]


KINDS_INHERITING_CASES = [
    KindsInheritingCase(name="generic", kind="TestingInterface", expected=INHERITING_KINDS),
    KindsInheritingCase(name="node", kind="TestingCar", expected=[]),
    KindsInheritingCase(name="missing_kind", kind="TestingMissing", expected=[]),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in KINDS_INHERITING_CASES])
def test_get_kinds_inheriting(case: KindsInheritingCase) -> None:
    assert _schema_branch().get_kinds_inheriting(name=case.kind) == case.expected
