"""Test implementations of the constraint checker interface and of the builder that registers them."""

from collections.abc import Generator
from contextlib import contextmanager

from infrahub.core.path import GroupedDataPaths
from infrahub.core.validators.aggregated_checker import AggregatedConstraintChecker
from infrahub.core.validators.interface import ConstraintCheckerInterface
from infrahub.core.validators.model import SchemaConstraintValidatorRequest
from infrahub.dependencies.builder.constraint.schema.aggregated import AggregatedSchemaConstraintsDependency
from infrahub.dependencies.interface import DependencyBuilder, DependencyBuilderContext
from infrahub.dependencies.registry import get_component_registry

RAISING_CHECKER_ERROR = "The checker could not read the nodes"
CHECKER_BUILD_ERROR = "The checker could not be built"


class RaisingConstraintChecker(ConstraintCheckerInterface):
    """A checker that supports every request and raises on each check."""

    @property
    def name(self) -> str:
        return "raising.checker"

    def supports(self, request: SchemaConstraintValidatorRequest) -> bool:
        return True

    async def check(self, request: SchemaConstraintValidatorRequest) -> list[GroupedDataPaths]:
        raise RuntimeError(RAISING_CHECKER_ERROR)


class RaisingConstraintCheckerDependency(DependencyBuilder[AggregatedConstraintChecker]):
    """Builds an aggregated checker whose only checker raises.

    The component registry reads the return annotation of `build` as a class, so this module does not postpone the
    evaluation of its annotations.
    """

    @classmethod
    def build(cls, context: DependencyBuilderContext) -> AggregatedConstraintChecker:
        return AggregatedConstraintChecker(
            constraints=[RaisingConstraintChecker()], db=context.db, branch=context.branch
        )


class FailingToBuildConstraintCheckerDependency(DependencyBuilder[AggregatedConstraintChecker]):
    """Raises when it builds the aggregated checker, so that the validation task fails before any check."""

    @classmethod
    def build(cls, context: DependencyBuilderContext) -> AggregatedConstraintChecker:
        raise RuntimeError(CHECKER_BUILD_ERROR)


@contextmanager
def raising_checker_registered() -> Generator[None]:
    """Give every schema validation the raising checker inside the block, and the registered checkers after it."""
    component_registry = get_component_registry()
    component_registry.track_dependency(RaisingConstraintCheckerDependency)
    try:
        yield
    finally:
        component_registry.track_dependency(AggregatedSchemaConstraintsDependency)


@contextmanager
def checker_that_fails_to_build_registered() -> Generator[None]:
    """Make the build of the checker of every schema validation fail inside the block, and register the checkers after it."""
    component_registry = get_component_registry()
    component_registry.track_dependency(FailingToBuildConstraintCheckerDependency)
    try:
        yield
    finally:
        component_registry.track_dependency(AggregatedSchemaConstraintsDependency)
