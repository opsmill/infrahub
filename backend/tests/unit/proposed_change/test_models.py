from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest
from pydantic import TypeAdapter

from infrahub.checks.models import CheckDefinitionModel, QuerylessCheckDefinition
from infrahub.core.regeneration.models import RegenerationReason, RegenerationTrigger
from infrahub.message_bus.types import ProposedChangeBranchDiff
from infrahub.proposed_change.models import (
    RequestUserCheckDefinitionCheck,
    RequestUserCheckValidatorDeletion,
    UserCheckDefinitionRequest,
)

PIPELINE_ID = uuid.UUID("6f1c2a52-6a37-4f9d-9a6e-3f3b1f0d2c11")


def _definition_check(
    check_definition: CheckDefinitionModel | QuerylessCheckDefinition,
) -> RequestUserCheckDefinitionCheck:
    return RequestUserCheckDefinitionCheck(
        proposed_change="pc-1",
        source_branch="feature",
        source_branch_sync_with_git=True,
        destination_branch="main",
        branch_diff=ProposedChangeBranchDiff(pipeline_id=PIPELINE_ID),
        check_definition=check_definition,
        selection_reasons=[
            RegenerationTrigger(code=RegenerationReason.QUERY_CHANGED, detail="the query of the check changed")
        ],
    )


@dataclass(frozen=True, kw_only=True)
class RoundTripCase:
    name: str
    request: RequestUserCheckDefinitionCheck | RequestUserCheckValidatorDeletion


ROUND_TRIP_CASES = [
    RoundTripCase(
        name="definition_with_a_query",
        request=_definition_check(
            CheckDefinitionModel(
                definition_id="cd-1",
                definition_name="interface-description",
                query_id="q-1",
                query_name="interfaces",
                query_payload="query { InfraInterface { edges { node { id } } } }",
                repository_id="repo-1",
                group_id="grp-1",
                file_path="checks/interface.py",
                class_name="InterfaceCheck",
                parameters={"device": "name__value"},
                timeout=10,
                fingerprint="fp-1",
                dependencies=["checks/interface.py"],
                dependencies_complete=True,
            )
        ),
    ),
    RoundTripCase(
        name="definition_without_a_query",
        request=_definition_check(
            QuerylessCheckDefinition(
                definition_id="cd-2", definition_name="manual", repository_id="repo-1", group_id=None
            )
        ),
    ),
    RoundTripCase(
        name="validator_deletion",
        request=RequestUserCheckValidatorDeletion(
            check_definition_id="cd-3", validator_id="val-1", proposed_change="pc-1", source_branch="feature"
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in ROUND_TRIP_CASES])
def test_user_check_definition_request_survives_a_json_round_trip(case: RoundTripCase) -> None:
    decoded = TypeAdapter(UserCheckDefinitionRequest).validate_json(case.request.model_dump_json())

    assert type(decoded) is type(case.request)
    assert decoded == case.request
