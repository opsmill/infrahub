from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import BaseModel

from infrahub.checks.models import (
    CheckDefinitionModel,
    CheckDefinitionRunSource,
    ProposedChangeCheckDefinition,
    QuerylessCheckDefinition,
    RequestCheckDefinitionRun,
)


@dataclass
class EveryMemberTestCase:
    name: str
    target_members: list[str]
    expected: bool


EVERY_MEMBER_TEST_CASES = [
    EveryMemberTestCase(name="no-target-members", target_members=[], expected=True),
    EveryMemberTestCase(name="one-target-member", target_members=["member-1"], expected=False),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in EVERY_MEMBER_TEST_CASES])
def test_a_run_evaluates_every_member_only_without_target_members(test_case: EveryMemberTestCase) -> None:
    request = RequestCheckDefinitionRun(
        branch="main",
        check_definition_id="definition-1",
        repository_id="repository-1",
        target_members=test_case.target_members,
        source=CheckDefinitionRunSource.USER,
    )

    assert request.evaluates_every_member is test_case.expected


class DefinitionParameter(BaseModel):
    """A flow parameter that holds either kind of check definition, as the proposed change flow takes it."""

    check_definition: ProposedChangeCheckDefinition


CHECK_DEFINITION = CheckDefinitionModel(
    definition_id="definition-1",
    definition_name="check-interfaces",
    query_id="query-1",
    query_name="interfaces",
    query_payload="query interfaces { InfraInterface { edges { node { id } } } }",
    repository_id="repository-1",
    group_id="group-1",
    file_path="checks/interfaces.py",
    class_name="CheckInterfaces",
    parameters={"device": "name__value"},
    timeout=10,
    fingerprint="fingerprint-1",
    dependencies=["checks/interfaces.py"],
    dependencies_complete=True,
)

QUERYLESS_DEFINITION = QuerylessCheckDefinition(
    definition_id="definition-2",
    definition_name="check-without-query",
    repository_id="repository-1",
    group_id="group-1",
)


@dataclass
class RoundTripTestCase:
    name: str
    definition: CheckDefinitionModel | QuerylessCheckDefinition


ROUND_TRIP_TEST_CASES = [
    RoundTripTestCase(name="with-query", definition=CHECK_DEFINITION),
    RoundTripTestCase(name="without-query", definition=QUERYLESS_DEFINITION),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ROUND_TRIP_TEST_CASES])
def test_a_check_definition_decoded_from_json_keeps_its_type(test_case: RoundTripTestCase) -> None:
    encoded = DefinitionParameter(check_definition=test_case.definition).model_dump_json()

    decoded = DefinitionParameter.model_validate_json(encoded)

    assert type(decoded.check_definition) is type(test_case.definition)
    assert decoded.check_definition == test_case.definition
