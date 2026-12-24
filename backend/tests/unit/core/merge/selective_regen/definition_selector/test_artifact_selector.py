from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.git.models import RequestArtifactDefinitionGenerate
from infrahub.message_bus.types import ProposedChangeArtifactDefinition

if TYPE_CHECKING:
    import pytest

    from infrahub.core.merge.selective_regen.definition_selector.artifact_selector import ArtifactSelector

TARGET_BRANCH = "main"


def _generate(artifact_definition_id: str, members: list[str] | None = None) -> RequestArtifactDefinitionGenerate:
    return RequestArtifactDefinitionGenerate(
        branch=TARGET_BRANCH,
        artifact_definition_id=artifact_definition_id,
        artifact_definition_name=artifact_definition_id,
        members=members or [],
    )


def _artifact_definition() -> ProposedChangeArtifactDefinition:
    return ProposedChangeArtifactDefinition(
        definition_id="def-1",
        definition_name="art",
        artifact_name="artifact",
        query_name="q",
        query_id="q-1",
        query_payload="query {}",
        repository_id="repo-1",
        transform_kind="CoreTransformJinja2",
        content_type="text/plain",
        timeout=10,
    )


def test_build_request_carries_definition_identity_repository_and_members(artifact_selector: ArtifactSelector) -> None:
    definition = _artifact_definition()

    request = artifact_selector._build_request(definition=definition, target_branch=TARGET_BRANCH, members=["m1", "m2"])

    assert request.branch == TARGET_BRANCH
    assert request.artifact_definition_id == "def-1"
    assert request.artifact_definition_name == "art"
    assert request.repository_id == "repo-1"
    assert request.members == ["m1", "m2"]


def test_consolidate_merges_requests_for_the_same_definition(artifact_selector: ArtifactSelector) -> None:
    """A definition selected more than once collapses to one request; member filters union, empty wins."""
    consolidated = artifact_selector.consolidate(
        [_generate("ad1", ["m1"]), _generate("ad2"), _generate("ad1", ["m2"]), _generate("ad2", ["m3"])]
    )

    by_def = {request.artifact_definition_id: request for request in consolidated}
    assert len(consolidated) == 2
    assert sorted(by_def["ad1"].members) == ["m1", "m2"]
    assert by_def["ad2"].members == []


async def test_subscribers_are_loaded_without_their_groups(
    artifact_selector: ArtifactSelector, monkeypatch: pytest.MonkeyPatch
) -> None:
    filter_calls: list[dict[str, Any]] = []

    async def record_filters(**kwargs: Any) -> list[Any]:
        filter_calls.append(kwargs)
        return []

    monkeypatch.setattr(artifact_selector.client, "filters", record_filters)

    await artifact_selector._map_subscribers_by_member(definition=_artifact_definition(), target_branch=TARGET_BRANCH)

    assert [call["include"] for call in filter_calls] == [["object"]]
