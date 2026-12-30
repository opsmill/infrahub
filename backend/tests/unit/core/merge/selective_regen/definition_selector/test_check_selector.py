from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk import Config, InfrahubClient

from infrahub.checks.members import CheckMemberLoader
from infrahub.checks.models import CheckDefinitionModel, CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.core.merge.selective_regen.definition_selector.check_selector import CheckSelector
from infrahub.core.merge.selective_regen.fallbacks import repositories_forcing_full_regeneration
from infrahub.core.merge.selective_regen.gate import DefinitionGate
from infrahub.core.merge.selective_regen.models import GateResult, LoadedDefinition
from infrahub.core.regeneration.models import MemberSubscriber, RegenerationReason, RegenerationTrigger
from infrahub.generators.models import ProposedChangeGeneratorDefinition
from infrahub.message_bus.types import ProposedChangeArtifactDefinition
from tests.helpers.selective_regen import NoImpactResolver

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub_sdk.diff import NodeDiff

    from infrahub.checks.members import GroupMember
    from infrahub.core.merge.selective_regen.models import DefinitionModel

TARGET_BRANCH = "main"
REPOSITORY_ID = "repo-1"
GROUP_ID = "grp-1"
NOT_SELECTED = GateResult(regenerate_all_members=False, selected=False)
SELECTED_FOR_IMPACTED = GateResult(regenerate_all_members=False, selected=True)


def _check_definition(*, group_id: str | None = GROUP_ID, fingerprint: str | None = "fp-1") -> CheckDefinitionModel:
    return CheckDefinitionModel(
        definition_id="cd-1",
        definition_name="check",
        query_id="q-1",
        query_name="q",
        query_payload="query {}",
        repository_id=REPOSITORY_ID,
        group_id=group_id,
        file_path="checks/check.py",
        class_name="Check",
        timeout=10,
        fingerprint=fingerprint,
        dependencies=["checks/check.py"],
        dependencies_complete=True,
    )


def _check_run(*, members: list[str], definition_id: str = "cd-1") -> RequestCheckDefinitionRun:
    return RequestCheckDefinitionRun(
        branch=TARGET_BRANCH,
        check_definition_id=definition_id,
        repository_id=REPOSITORY_ID,
        target_members=members,
        source=CheckDefinitionRunSource.MERGE,
    )


class _FixedGate(DefinitionGate):
    """A gate that returns the same verdict for every definition."""

    def __init__(self, result: GateResult) -> None:
        self.result = result

    def evaluate(
        self,
        *,
        definition: object,
        diff_summary: list[NodeDiff],
        modified_kinds: list[str],
        read_kinds: Collection[str],
        group_id: str | None,
    ) -> GateResult:
        return self.result


class _CannedCheckSelector(CheckSelector):
    """The check selector with canned group members and check instances in place of the API reads."""

    def __init__(
        self, *, gate_result: GateResult, member_ids: list[str], subscriber_by_member: dict[str, MemberSubscriber]
    ) -> None:
        super().__init__(
            client=InfrahubClient(config=Config(address="http://mock")),
            gate=_FixedGate(gate_result),
            impacted_resolver=NoImpactResolver(),
            log=logging.getLogger("test"),
        )
        self.member_ids = member_ids
        self.subscriber_by_member = subscriber_by_member

    async def _fetch_member_ids(self, *, definition: CheckDefinitionModel, target_branch: str) -> list[str]:
        return self.member_ids

    async def _map_subscribers_by_member(
        self, *, definition: CheckDefinitionModel, target_branch: str
    ) -> dict[str, MemberSubscriber]:
        return self.subscriber_by_member


SUBSCRIBED = {
    "m1": MemberSubscriber(subscriber_id="ci-1", subscribed=True),
    "m2": MemberSubscriber(subscriber_id="ci-2", subscribed=True),
}


@dataclass
class SelectTestCase:
    name: str
    definition: CheckDefinitionModel
    gate_result: GateResult
    expected: list[RequestCheckDefinitionRun]
    subscriber_by_member: dict[str, MemberSubscriber] = field(default_factory=lambda: dict(SUBSCRIBED))
    forcing_definitions: list[DefinitionModel] = field(default_factory=list)


SELECT_TEST_CASES: list[SelectTestCase] = [
    SelectTestCase(
        name="a_definition_without_fingerprint_runs_every_member",
        definition=_check_definition(fingerprint=None),
        gate_result=NOT_SELECTED,
        expected=[_check_run(members=[])],
    ),
    SelectTestCase(
        name="an_artifact_definition_without_fingerprint_does_not_force_the_checks_of_its_repository",
        definition=_check_definition(),
        gate_result=NOT_SELECTED,
        forcing_definitions=[
            ProposedChangeArtifactDefinition(
                definition_id="ad-1",
                definition_name="artifact",
                artifact_name="artifact",
                query_name="q",
                query_id="q-1",
                query_payload="query {}",
                content_type="text/plain",
                timeout=10,
                transform_kind="CoreTransformPython",
                repository_id=REPOSITORY_ID,
                fingerprint=None,
            )
        ],
        expected=[],
    ),
    SelectTestCase(
        name="a_generator_without_fingerprint_does_not_force_the_checks_of_its_repository",
        definition=_check_definition(),
        gate_result=NOT_SELECTED,
        forcing_definitions=[
            ProposedChangeGeneratorDefinition(
                definition_id="gd-1",
                definition_name="generator",
                query_name="q",
                convert_query_response=False,
                class_name="Generator",
                file_path="generator.py",
                group_id=GROUP_ID,
                parameters={},
                execute_in_proposed_change=False,
                execute_after_merge=True,
                query_id="q-1",
                query_payload="query {}",
                repository_id=REPOSITORY_ID,
                fingerprint=None,
            )
        ],
        expected=[],
    ),
    SelectTestCase(
        name="a_global_definition_selected_by_the_gate_runs_with_no_members",
        definition=_check_definition(group_id=None),
        gate_result=SELECTED_FOR_IMPACTED,
        expected=[_check_run(members=[])],
    ),
    SelectTestCase(
        name="a_global_definition_forced_by_a_missing_fingerprint_runs_with_no_members",
        definition=_check_definition(group_id=None, fingerprint=None),
        gate_result=NOT_SELECTED,
        expected=[_check_run(members=[])],
    ),
    SelectTestCase(
        name="a_global_definition_that_is_not_selected_does_not_run",
        definition=_check_definition(group_id=None),
        gate_result=NOT_SELECTED,
        expected=[],
    ),
    SelectTestCase(
        name="an_unsubscribed_member_of_a_selected_definition_runs",
        definition=_check_definition(),
        gate_result=SELECTED_FOR_IMPACTED,
        subscriber_by_member={
            "m1": MemberSubscriber(subscriber_id="ci-1", subscribed=True),
            "m2": MemberSubscriber(subscriber_id="ci-2", subscribed=False),
        },
        expected=[_check_run(members=["m2"])],
    ),
    SelectTestCase(
        name="a_definition_without_check_instances_that_is_not_selected_does_not_run",
        definition=_check_definition(),
        gate_result=NOT_SELECTED,
        subscriber_by_member={},
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SELECT_TEST_CASES])
async def test_select(test_case: SelectTestCase) -> None:
    selector = _CannedCheckSelector(
        gate_result=test_case.gate_result,
        member_ids=["m1", "m2"],
        subscriber_by_member=test_case.subscriber_by_member,
    )

    requests = await selector.select(
        loaded_definitions=[LoadedDefinition(definition=test_case.definition, group_id=test_case.definition.group_id)],
        forced_repositories=repositories_forcing_full_regeneration(definitions=test_case.forcing_definitions),
        diff_summary=[],
        target_branch=TARGET_BRANCH,
        modified_kinds=[],
    )

    assert requests == test_case.expected


def test_a_definition_without_fingerprint_names_its_reason() -> None:
    selector = _CannedCheckSelector(gate_result=NOT_SELECTED, member_ids=[], subscriber_by_member={})

    triggers = selector._definition_triggers(_check_definition(fingerprint=None))

    assert triggers == (
        RegenerationTrigger(
            code=RegenerationReason.DEFINITION_MISSING_FINGERPRINT,
            detail="check: the check definition has no fingerprint; running every member of this definition",
        ),
    )


@dataclass
class ConsolidateTestCase:
    name: str
    requests: list[RequestCheckDefinitionRun]
    expected: list[RequestCheckDefinitionRun]


CONSOLIDATE_TEST_CASES: list[ConsolidateTestCase] = [
    ConsolidateTestCase(
        name="named_members_of_one_definition_are_joined",
        requests=[_check_run(members=["m2"]), _check_run(members=["m1", "m2"])],
        expected=[_check_run(members=["m1", "m2"])],
    ),
    ConsolidateTestCase(
        name="a_run_of_every_member_covers_named_members",
        requests=[_check_run(members=["m1"]), _check_run(members=[])],
        expected=[_check_run(members=[])],
    ),
    ConsolidateTestCase(
        name="runs_of_different_definitions_stay_apart",
        requests=[_check_run(members=["m1"]), _check_run(members=["m2"], definition_id="cd-2")],
        expected=[_check_run(members=["m1"]), _check_run(members=["m2"], definition_id="cd-2")],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in CONSOLIDATE_TEST_CASES])
def test_consolidate(test_case: ConsolidateTestCase) -> None:
    selector = _CannedCheckSelector(gate_result=NOT_SELECTED, member_ids=[], subscriber_by_member={})

    assert selector.consolidate(test_case.requests) == test_case.expected


def test_full_regeneration_parameters_carry_the_merge_source() -> None:
    selector = _CannedCheckSelector(gate_result=NOT_SELECTED, member_ids=[], subscriber_by_member={})

    assert selector.full_regeneration_parameters(target_branch=TARGET_BRANCH) == {
        "branch": TARGET_BRANCH,
        "source": CheckDefinitionRunSource.MERGE,
    }


class _CheckSelectorWithoutInstances(CheckSelector):
    """The check selector that reads the group members through the member loader, with no check instance."""

    def __init__(self, *, gate_result: GateResult) -> None:
        super().__init__(
            client=InfrahubClient(config=Config(address="http://mock")),
            gate=_FixedGate(gate_result),
            impacted_resolver=NoImpactResolver(),
            log=logging.getLogger("test.check_selector"),
        )

    async def _map_subscribers_by_member(
        self, *, definition: CheckDefinitionModel, target_branch: str
    ) -> dict[str, MemberSubscriber]:
        return {}


async def test_a_selected_definition_whose_target_group_is_gone_logs_it_and_runs_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def no_group(loader: CheckMemberLoader, *, group_ids: Collection[str]) -> dict[str, list[GroupMember]]:
        return {}

    monkeypatch.setattr(CheckMemberLoader, "load_group_members", no_group)
    selector = _CheckSelectorWithoutInstances(gate_result=SELECTED_FOR_IMPACTED)
    definition = _check_definition()

    with caplog.at_level(logging.WARNING, logger="test.check_selector"):
        requests = await selector.select(
            loaded_definitions=[LoadedDefinition(definition=definition, group_id=definition.group_id)],
            forced_repositories={},
            diff_summary=[],
            target_branch=TARGET_BRANCH,
            modified_kinds=[],
        )

    assert requests == []
    assert [record.getMessage() for record in caplog.records] == [
        f"check: the target group {GROUP_ID} does not exist on branch {TARGET_BRANCH}; "
        "no member of this check definition runs"
    ]


async def test_check_instances_are_loaded_with_their_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    selector = CheckSelector(
        client=InfrahubClient(config=Config(address="http://mock")),
        gate=_FixedGate(SELECTED_FOR_IMPACTED),
        impacted_resolver=NoImpactResolver(),
        log=logging.getLogger("test.check_selector"),
    )
    filter_calls: list[dict[str, Any]] = []

    async def record_filters(**kwargs: Any) -> list[Any]:
        filter_calls.append(kwargs)
        return []

    monkeypatch.setattr(selector.client, "filters", record_filters)

    await selector._map_subscribers_by_member(definition=_check_definition(), target_branch=TARGET_BRANCH)

    assert [call["include"] for call in filter_calls] == [["object", "subscriber_of_groups"]]
