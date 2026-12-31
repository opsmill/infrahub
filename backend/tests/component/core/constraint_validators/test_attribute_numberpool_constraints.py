from dataclasses import dataclass

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind, PathType, SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.path import DataPath, SchemaPath
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.attribute_parameters import NumberPoolParameters, NumberPoolRangeParameters
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.validators.attribute.number_pool import (
    AttributeNumberPoolChecker,
    AttributeNumberPoolUpdateValidatorQuery,
)
from infrahub.core.validators.enum import ConstraintIdentifier
from infrahub.core.validators.model import SchemaConstraintValidatorRequest
from infrahub.database import InfrahubDatabase
from infrahub.pools.number_pool_locker import NumberPoolLock
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.pools.schema_number_pool_synchronizer import SchemaNumberPoolSynchronizer
from infrahub.pools.schema_number_pool_upserter import SchemaNumberPoolUpserter
from infrahub.pools.scoped_number_pool_reader import ScopedNumberPoolReader
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.schema.snow import SNOW_INCIDENT, SNOW_REQUEST, SNOW_TASK


@dataclass
class DeclarationTestCase:
    name: str
    parameters: NumberPoolParameters


VALUE_OUTSIDE_OPEN_OR_EMPTY_DECLARATION_TEST_CASES: list[DeclarationTestCase] = [
    DeclarationTestCase(name="explicitly_empty_range_list", parameters=NumberPoolParameters(ranges=[])),
    DeclarationTestCase(name="start_only_shorthand_above_the_value", parameters=NumberPoolParameters(start_range=10)),
    DeclarationTestCase(
        name="open_ended_range_above_the_value",
        parameters=NumberPoolParameters(ranges=[NumberPoolRangeParameters(start=10)]),
    ),
]


async def build_snow_incident(db: InfrahubDatabase, branch: Branch) -> Node:
    schema = SchemaRoot(generics=[SNOW_TASK], nodes=[SNOW_INCIDENT, SNOW_REQUEST])
    registry.schema.register_schema(schema=schema, branch=branch.name)
    registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool

    upserter = SchemaNumberPoolUpserter(db=db, schema_manager=registry.schema, range_store_factory=NumberPoolRepository)
    snps = SchemaNumberPoolSynchronizer(
        db=db,
        scope_reader=ScopedNumberPoolReader(db=db),
        pool_locker=NumberPoolLock(db=db),
        schema_manager=registry.schema,
        upserter=upserter,
        range_store_factory=NumberPoolRepository,
    )
    await snps.run()

    incident_1 = await Node.init(db=db, schema="SnowIncident", branch=branch)
    await incident_1.new(db=db, title="The first issue")
    await incident_1.save(db=db)

    return incident_1


class TestNumberPoolConstraintQueries:
    """Read-only queries against one dataset built once for the class.

    The schema objects mutated in the tests are per-test duplicates from the registry.
    """

    @pytest.fixture(scope="class")
    async def snow_incident_01(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Node:
        return await build_snow_incident(db=db, branch=default_branch_scope_class)

    @pytest.mark.parametrize(("start_range", "end_range"), [(1, 500), (-20, 50)])
    async def test_query_numberpool_constraints_success(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        snow_incident_01: Node,
        start_range: int,
        end_range: int,
    ) -> None:
        incident_schema = registry.schema.get(name="SnowIncident")
        number = incident_schema.get_attribute(name="number")
        assert isinstance(number.parameters, NumberPoolParameters)
        number.parameters.start_range = start_range
        number.parameters.end_range = end_range

        node_schema = incident_schema
        schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="SnowIncident", field_name="number")

        query = await AttributeNumberPoolUpdateValidatorQuery.init(
            db=db, branch=default_branch_scope_class, node_schema=node_schema, schema_path=schema_path
        )

        await query.execute(db=db)

        grouped_paths = await query.get_paths()
        all_data_paths = grouped_paths.get_all_data_paths()
        assert len(all_data_paths) == 0

    async def test_query_numberpool_constraints_too_small(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, snow_incident_01: Node
    ) -> None:
        incident_schema = registry.schema.get(name="SnowIncident")
        number = incident_schema.get_attribute(name="number")
        assert isinstance(number.parameters, NumberPoolParameters)
        number.parameters.start_range = 10
        number.parameters.end_range = 20

        schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="SnowIncident", field_name="number")

        query = await AttributeNumberPoolUpdateValidatorQuery.init(
            db=db, branch=default_branch_scope_class, node_schema=incident_schema, schema_path=schema_path
        )

        await query.execute(db=db)

        grouped_paths = await query.get_paths()
        all_data_paths = grouped_paths.get_all_data_paths()
        assert len(all_data_paths) == 1
        assert (
            DataPath(
                branch=default_branch_scope_class.name,
                path_type=PathType.ATTRIBUTE,
                node_id=snow_incident_01.id,
                kind="SnowIncident",
                field_name="number",
                value=1,
            )
            in all_data_paths
        )

    async def test_query_numberpool_constraints_too_large(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, snow_incident_01: Node
    ) -> None:
        incident_schema = registry.schema.get(name="SnowIncident")
        number = incident_schema.get_attribute(name="number")
        assert isinstance(number.parameters, NumberPoolParameters)
        number.parameters.start_range = -20
        number.parameters.end_range = -10

        schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="SnowIncident", field_name="number")

        query = await AttributeNumberPoolUpdateValidatorQuery.init(
            db=db, branch=default_branch_scope_class, node_schema=incident_schema, schema_path=schema_path
        )

        await query.execute(db=db)

        grouped_paths = await query.get_paths()
        all_data_paths = grouped_paths.get_all_data_paths()
        assert len(all_data_paths) == 1
        assert (
            DataPath(
                branch=default_branch_scope_class.name,
                path_type=PathType.ATTRIBUTE,
                node_id=snow_incident_01.id,
                kind="SnowIncident",
                field_name="number",
                value=1,
            )
            in all_data_paths
        )

    @staticmethod
    async def _held_values_outside(
        db: InfrahubDatabase, branch: Branch, parameters: NumberPoolParameters
    ) -> list[DataPath]:
        incident_schema = registry.schema.get(name="SnowIncident")
        number = incident_schema.get_attribute(name="number")
        number.parameters = parameters
        schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="SnowIncident", field_name="number")

        query = await AttributeNumberPoolUpdateValidatorQuery.init(
            db=db, branch=branch, node_schema=incident_schema, schema_path=schema_path
        )
        await query.execute(db=db)
        grouped_paths = await query.get_paths()
        return grouped_paths.get_all_data_paths()

    @pytest.mark.parametrize(
        "ranges",
        [
            [(10, 20), (30, 40)],
            [(-5, 0), (2, 10)],
        ],
        ids=["below-every-range", "in-the-gap-between-ranges"],
    )
    async def test_query_numberpool_constraints_reports_a_value_outside_every_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        snow_incident_01: Node,
        ranges: list[tuple[int, int]],
    ) -> None:
        parameters = NumberPoolParameters(
            ranges=[NumberPoolRangeParameters(start=start, end=end) for start, end in ranges]
        )

        all_data_paths = await self._held_values_outside(
            db=db, branch=default_branch_scope_class, parameters=parameters
        )

        assert all_data_paths == [
            DataPath(
                branch=default_branch_scope_class.name,
                path_type=PathType.ATTRIBUTE,
                node_id=snow_incident_01.id,
                kind="SnowIncident",
                field_name="number",
                value=1,
            )
        ]

    async def test_query_numberpool_constraints_accepts_a_value_inside_any_range(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, snow_incident_01: Node
    ) -> None:
        parameters = NumberPoolParameters(
            ranges=[NumberPoolRangeParameters(start=-20, end=-10), NumberPoolRangeParameters(start=1, end=5)]
        )

        all_data_paths = await self._held_values_outside(
            db=db, branch=default_branch_scope_class, parameters=parameters
        )

        assert all_data_paths == []

    async def test_query_numberpool_constraints_accepts_every_value_when_no_range_is_declared(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, snow_incident_01: Node
    ) -> None:
        all_data_paths = await self._held_values_outside(
            db=db, branch=default_branch_scope_class, parameters=NumberPoolParameters()
        )

        assert all_data_paths == []

    @pytest.mark.parametrize(
        "test_case", [pytest.param(tc, id=tc.name) for tc in VALUE_OUTSIDE_OPEN_OR_EMPTY_DECLARATION_TEST_CASES]
    )
    async def test_query_numberpool_constraints_reports_a_value_outside_an_open_or_empty_declaration(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        snow_incident_01: Node,
        test_case: DeclarationTestCase,
    ) -> None:
        all_data_paths = await self._held_values_outside(
            db=db, branch=default_branch_scope_class, parameters=test_case.parameters
        )

        assert all_data_paths == [
            DataPath(
                branch=default_branch_scope_class.name,
                path_type=PathType.ATTRIBUTE,
                node_id=snow_incident_01.id,
                kind="SnowIncident",
                field_name="number",
                value=1,
            )
        ]

    async def test_query_numberpool_constraints_accepts_a_value_inside_a_single_bound_shorthand(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, snow_incident_01: Node
    ) -> None:
        all_data_paths = await self._held_values_outside(
            db=db, branch=default_branch_scope_class, parameters=NumberPoolParameters(end_range=5)
        )

        assert all_data_paths == []


@pytest.fixture
async def snow_incident_01(db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None) -> Node:
    return await build_snow_incident(db=db, branch=default_branch)


async def test_validator_range(
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    snow_incident_01: Node,
) -> None:
    # Mutates the registry schema branch and rebases, so it keeps function-scoped isolation.
    await rebase_branch_graph(db=db, branch=branch)

    incident_schema = registry.schema.get_node_schema(name="SnowIncident")
    number = incident_schema.get_attribute(name="number")
    assert isinstance(number.parameters, NumberPoolParameters)
    number.parameters.start_range = -5
    number.parameters.end_range = 5
    registry.schema.set(name="SnowIncident", schema=incident_schema, branch=branch.name)

    request = SchemaConstraintValidatorRequest(
        branch=branch,
        constraint_name=ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MIN_VALUE_UPDATE.value,
        node_schema=incident_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="SnowIncident", field_name="number"),
        schema_branch=SchemaBranch(cache={}, name="test"),
    )

    constraint_checker = AttributeNumberPoolChecker(db=db, branch=branch)
    grouped_data_paths = await constraint_checker.check(request)
    assert len(grouped_data_paths) == 1
    data_paths = grouped_data_paths[0].get_all_data_paths()
    assert len(data_paths) == 0

    number.parameters.start_range = 100
    number.parameters.end_range = 200
    registry.schema.set(name="SnowIncident", schema=incident_schema, branch=branch.name)

    request = SchemaConstraintValidatorRequest(
        branch=branch,
        constraint_name=ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MIN_VALUE_UPDATE.value,
        node_schema=incident_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="SnowIncident", field_name="number"),
        schema_branch=SchemaBranch(cache={}, name="test"),
    )

    constraint_checker = AttributeNumberPoolChecker(db=db, branch=branch)
    grouped_data_paths = await constraint_checker.check(request)

    assert len(grouped_data_paths) == 1
    data_paths = grouped_data_paths[0].get_all_data_paths()
    assert len(data_paths) == 1
    assert (
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=snow_incident_01.id,
            kind="SnowIncident",
            field_name="number",
            value=1,
        )
        in data_paths
    )


async def test_query_on_branch_finds_value_created_on_main_after_branch(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None
) -> None:
    branch = await create_branch(db=db, branch_name="branch-before-incident")
    incident = await build_snow_incident(db=db, branch=default_branch)

    incident_schema = registry.schema.get(name="SnowIncident")
    number = incident_schema.get_attribute(name="number")
    assert isinstance(number.parameters, NumberPoolParameters)
    number.parameters.start_range = 100
    number.parameters.end_range = 200
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="SnowIncident", field_name="number")

    query = await AttributeNumberPoolUpdateValidatorQuery.init(
        db=db, branch=branch, node_schema=incident_schema, schema_path=schema_path
    )
    await query.execute(db=db)

    assert (await query.get_paths()).get_all_data_paths() == [
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=incident.id,
            kind="SnowIncident",
            field_name="number",
            value=1,
        )
    ]
