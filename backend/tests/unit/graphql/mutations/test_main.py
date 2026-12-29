import importlib
import pkgutil

from infrahub.graphql import mutations
from infrahub.graphql.mutations.main import InfrahubMutationMixin


def _mutation_classes_written_by_hand() -> set[type[InfrahubMutationMixin]]:
    """Return the subclasses of the mixin in the mutation modules, without the mutations generated for each kind."""
    for module in pkgutil.walk_packages(mutations.__path__, prefix=f"{mutations.__name__}."):
        importlib.import_module(module.name)
    found: set[type[InfrahubMutationMixin]] = set()
    pending: list[type[InfrahubMutationMixin]] = [InfrahubMutationMixin]
    while pending:
        for subclass in pending.pop().__subclasses__():
            pending.append(subclass)
            if subclass.__module__.startswith(f"{mutations.__name__}."):
                found.add(subclass)
    return found


def test_every_mutation_class_written_by_hand_tells_if_the_change_check_gets_every_write() -> None:
    """A subclass answers for itself, because it can add work that the change check does not get."""
    classes = _mutation_classes_written_by_hand()

    assert {"InfrahubMutation", "InfrahubNumberPoolMutation", "InfrahubIPAddressMutation"} <= {
        mutation_class.__name__ for mutation_class in classes
    }
    assert (
        sorted(
            mutation_class.__name__
            for mutation_class in classes
            if "change_check_gets_every_write" not in vars(mutation_class)
        )
        == []
    )
