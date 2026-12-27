import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from pytest_codspeed import BenchmarkFixture

from infrahub.checks.instances import CheckInstanceSet, StoredCheckInstance
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind, ValidatorConclusion
from infrahub.core.initialization import create_default_branch, create_global_branch, create_root_node
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase
from infrahub.proposed_change.constants import UNRESOLVED_CHECK_CONCLUSIONS
from infrahub.proposed_change.user_check_retry import UserCheckResultState, UserCheckRunPlanner

NBR_WARMUP = int(os.getenv("INFRAHUB_BENCHMARK_NBR_WARMUP", "5"))
RESULT_COUNT = 1000
FAILED_RESULT_COUNT = 10
UNFINISHED_RESULT_COUNT = 2
SECOND_VALIDATOR_RESULT_COUNT = 200
SECOND_VALIDATOR_FAILED_COUNT = 5
OTHER_FAILED_RESULT_COUNT = 200
"""Failed results of another proposed change on the same check definition."""

PLANNED_MEMBER_COUNT = 2000
PLANNED_UNRESOLVED_COUNT = 20


@dataclass
class UserCheckData:
    validator_ids: list[str]


@pytest.fixture(scope="module")
async def reset_environment(db: InfrahubDatabase) -> None:
    registry.delete_all()
    await delete_all_nodes(db=db)
    await create_root_node(db=db)


@pytest.fixture(scope="module")
async def default_branch(reset_environment: None, db: InfrahubDatabase) -> Branch:
    branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema = SchemaManager()
    return branch


@pytest.fixture(scope="module")
async def core_schema(db: InfrahubDatabase, default_branch: Branch) -> SchemaBranch:
    schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.process()
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
    return schema_branch


async def _create_proposed_change(db: InfrahubDatabase, name: str) -> Node:
    proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    await proposed_change.new(db=db, name=name, source_branch=f"{name}-branch", destination_branch="main")
    await proposed_change.save(db=db)
    return proposed_change


async def _create_validator(
    db: InfrahubDatabase, definition: Node, repository: Node, proposed_change: Node, name: str
) -> Node:
    validator = await Node.init(db=db, schema=InfrahubKind.USERVALIDATOR)
    await validator.new(
        db=db,
        label=f"Check: {name}",
        proposed_change=proposed_change,
        repository=repository,
        check_definition=definition,
    )
    await validator.save(db=db)
    return validator


async def _create_results(
    db: InfrahubDatabase, validator: Node, origin: str, conclusions: list[ValidatorConclusion]
) -> None:
    for index, conclusion in enumerate(conclusions):
        result = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
        await result.new(
            db=db,
            name=f"device-{index}",
            origin=origin,
            kind="CheckDefinition",
            validator=validator,
            conclusion=conclusion.value,
            check_instance_id=f"instance-{index}",
        )
        await result.save(db=db)


@pytest.fixture(scope="module")
async def user_check_data(db: InfrahubDatabase, default_branch: Branch, core_schema: SchemaBranch) -> UserCheckData:
    """Two validators of one proposed change with few unresolved results, and a validator of another one with many."""
    repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
    await repository.new(db=db, name="checks", location="https://github.com/test/checks.git")
    await repository.save(db=db)
    definition = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
    await definition.new(db=db, name="naming", file_path="checks/naming.py", class_name="Naming", repository=repository)
    await definition.save(db=db)

    proposed_change = await _create_proposed_change(db=db, name="retried")
    validator = await _create_validator(
        db=db, definition=definition, repository=repository, proposed_change=proposed_change, name="retried"
    )
    successful_count = RESULT_COUNT - FAILED_RESULT_COUNT - UNFINISHED_RESULT_COUNT
    await _create_results(
        db=db,
        validator=validator,
        origin=repository.id,
        conclusions=[ValidatorConclusion.FAILURE] * FAILED_RESULT_COUNT
        + [ValidatorConclusion.UNKNOWN] * UNFINISHED_RESULT_COUNT
        + [ValidatorConclusion.SUCCESS] * successful_count,
    )
    second_validator = await _create_validator(
        db=db, definition=definition, repository=repository, proposed_change=proposed_change, name="second"
    )
    await _create_results(
        db=db,
        validator=second_validator,
        origin=repository.id,
        conclusions=[ValidatorConclusion.FAILURE] * SECOND_VALIDATOR_FAILED_COUNT
        + [ValidatorConclusion.SUCCESS] * (SECOND_VALIDATOR_RESULT_COUNT - SECOND_VALIDATOR_FAILED_COUNT),
    )
    other_validator = await _create_validator(
        db=db,
        definition=definition,
        repository=repository,
        proposed_change=await _create_proposed_change(db=db, name="other"),
        name="other",
    )
    await _create_results(
        db=db,
        validator=other_validator,
        origin=repository.id,
        conclusions=[ValidatorConclusion.FAILURE] * OTHER_FAILED_RESULT_COUNT,
    )
    return UserCheckData(validator_ids=[validator.id, second_validator.id])


@pytest.mark.parametrize(
    ("validator_count", "expected"),
    [
        (1, FAILED_RESULT_COUNT + UNFINISHED_RESULT_COUNT),
        (2, FAILED_RESULT_COUNT + UNFINISHED_RESULT_COUNT + SECOND_VALIDATOR_FAILED_COUNT),
    ],
    ids=["one_validator", "every_validator_of_the_proposed_change"],
)
def test_unresolved_results_of_the_validators(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    user_check_data: UserCheckData,
    validator_count: int,
    expected: int,
) -> None:
    """Read the failed and unfinished results of one or of every user validator, as a retry of failed checks does."""
    filters = {
        "validator__ids": user_check_data.validator_ids[:validator_count],
        "conclusion__values": list(UNRESOLVED_CHECK_CONCLUSIONS),
    }
    result = exec_async(
        NodeManager.query, db=db, schema=InfrahubKind.STANDARDCHECK, filters=filters, branch=default_branch
    )
    assert len(result) == expected

    for _ in range(NBR_WARMUP):
        exec_async(NodeManager.query, db=db, schema=InfrahubKind.STANDARDCHECK, filters=filters, branch=default_branch)

    aio_benchmark(NodeManager.query, db=db, schema=InfrahubKind.STANDARDCHECK, filters=filters, branch=default_branch)


def test_plan_failed_retry_of_a_large_definition(benchmark: BenchmarkFixture) -> None:
    """Match unresolved results to the members of a large definition through their check instances."""
    member_ids = [f"device-{index}" for index in range(PLANNED_MEMBER_COUNT)]
    instances = CheckInstanceSet(
        kept={
            member_id: StoredCheckInstance(
                instance_id=f"instance-{index}",
                definition_id="naming",
                member_id=member_id,
                subscribed=True,
                updated_at=None,
            )
            for index, member_id in enumerate(member_ids)
        }
    )
    results = [
        UserCheckResultState(
            result_id=f"result-{index}",
            check_instance_id=f"instance-{index}",
            conclusion=ValidatorConclusion.FAILURE.value
            if index < PLANNED_UNRESOLVED_COUNT
            else ValidatorConclusion.SUCCESS.value,
        )
        for index in range(PLANNED_MEMBER_COUNT)
    ]

    def plan() -> list[str]:
        planner = UserCheckRunPlanner(
            definition_name="naming",
            targeted=True,
            member_ids=member_ids,
            instances=instances,
            results=results,
            validator_failed=False,
        )
        return [decision.member_id for decision in planner.plan_failed().decisions]

    assert len(benchmark(plan)) == PLANNED_UNRESOLVED_COUNT
