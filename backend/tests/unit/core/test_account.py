from __future__ import annotations

from dataclasses import FrozenInstanceError, dataclass, fields

import pytest

from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.constants import PermissionDecision


@dataclass
class PermissionTestCase:
    name: str
    permission: GlobalPermission | ObjectPermission


PERMISSION_TEST_CASES = [
    PermissionTestCase(
        name="global_permission",
        permission=GlobalPermission(action="manage_accounts", decision=PermissionDecision.DENY.value),
    ),
    PermissionTestCase(
        name="object_permission",
        permission=ObjectPermission(
            namespace="Builtin", name="Tag", action="update", decision=PermissionDecision.DENY.value
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PERMISSION_TEST_CASES])
def test_no_field_of_a_permission_can_change(test_case: PermissionTestCase) -> None:
    """A change check receives the permissions that the request keeps as loaded, so it must not change them."""
    for field in fields(test_case.permission):
        with pytest.raises(FrozenInstanceError, match=rf"^cannot assign to field '{field.name}'$"):
            setattr(test_case.permission, field.name, "changed")
