import pytest

from infrahub import lock
from infrahub.lock import InfrahubLockRegistry
from tests.helpers.lock_registry import lock_registry_restored


def test_the_registry_is_put_back() -> None:
    before = lock.registry

    with lock_registry_restored():
        lock.registry = InfrahubLockRegistry(local_only=True)

    assert lock.registry is before


def test_the_registry_is_put_back_after_an_exception() -> None:
    before = lock.registry

    def replace_the_registry_then_fail() -> None:
        lock.registry = InfrahubLockRegistry(local_only=True)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match=r"^boom$"), lock_registry_restored():
        replace_the_registry_then_fail()

    assert lock.registry is before
