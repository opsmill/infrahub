from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.git.models import RequestArtifactDefinitionGenerate

EXISTING_MEMBER = "member-with-artifact"
NEW_MEMBER = "member-without-artifact"
EXISTING_ARTIFACT = "artifact-1"


def _request(
    *, members: list[str] | None = None, limit: list[str] | None = None, cleanup_only: bool = False
) -> RequestArtifactDefinitionGenerate:
    return RequestArtifactDefinitionGenerate(
        artifact_definition_id="ad1",
        artifact_definition_name="device-config",
        branch="main",
        members=members or [],
        limit=limit or [],
        cleanup_only=cleanup_only,
    )


@dataclass(frozen=True, kw_only=True)
class SelectCase:
    name: str
    members: list[str]
    limit: list[str]
    member_id: str
    artifact_id: str | None
    expected: bool


SELECT_CASES = [
    SelectCase(
        name="no_filters_selects_everyone",
        members=[],
        limit=[],
        member_id=NEW_MEMBER,
        artifact_id=None,
        expected=True,
    ),
    SelectCase(
        name="members_selects_listed_new_member",
        members=[EXISTING_MEMBER, NEW_MEMBER],
        limit=[],
        member_id=NEW_MEMBER,
        artifact_id=None,
        expected=True,
    ),
    SelectCase(
        name="members_selects_listed_existing_member",
        members=[EXISTING_MEMBER, NEW_MEMBER],
        limit=[],
        member_id=EXISTING_MEMBER,
        artifact_id=EXISTING_ARTIFACT,
        expected=True,
    ),
    SelectCase(
        name="members_skips_unlisted_member",
        members=[EXISTING_MEMBER],
        limit=[],
        member_id=NEW_MEMBER,
        artifact_id=None,
        expected=False,
    ),
    SelectCase(
        name="limit_trap_skips_new_member_without_artifact",
        members=[],
        limit=[EXISTING_ARTIFACT],
        member_id=NEW_MEMBER,
        artifact_id=None,
        expected=False,
    ),
    SelectCase(
        name="limit_selects_member_with_listed_artifact",
        members=[],
        limit=[EXISTING_ARTIFACT],
        member_id=EXISTING_MEMBER,
        artifact_id=EXISTING_ARTIFACT,
        expected=True,
    ),
    # No caller populates both filters at once, so these pin the conjunction against a later reading
    # of the two as alternatives.
    SelectCase(
        name="both_filters_select_member_satisfying_both",
        members=[EXISTING_MEMBER],
        limit=[EXISTING_ARTIFACT],
        member_id=EXISTING_MEMBER,
        artifact_id=EXISTING_ARTIFACT,
        expected=True,
    ),
    SelectCase(
        name="both_filters_skip_new_member_the_limit_excludes",
        members=[EXISTING_MEMBER, NEW_MEMBER],
        limit=[EXISTING_ARTIFACT],
        member_id=NEW_MEMBER,
        artifact_id=None,
        expected=False,
    ),
    SelectCase(
        name="both_filters_skip_member_the_members_filter_excludes",
        members=[EXISTING_MEMBER],
        limit=[EXISTING_ARTIFACT],
        member_id=NEW_MEMBER,
        artifact_id=EXISTING_ARTIFACT,
        expected=False,
    ),
]


@pytest.mark.parametrize("case", SELECT_CASES, ids=lambda case: case.name)
def test_selects_member(case: SelectCase) -> None:
    request = _request(members=case.members, limit=case.limit)
    assert request.get_member_filter().selects(member_id=case.member_id, artifact_id=case.artifact_id) is case.expected


@pytest.mark.parametrize("artifact_id", [EXISTING_ARTIFACT, None], ids=["existing_member", "new_member"])
def test_a_cleanup_only_request_selects_no_member(artifact_id: str | None) -> None:
    member_filter = _request(cleanup_only=True).get_member_filter()

    assert member_filter.selects(member_id=EXISTING_MEMBER, artifact_id=artifact_id) is False


@dataclass(frozen=True, kw_only=True)
class StaleDeletionCase:
    name: str
    members: list[str]
    limit: list[str]
    cleanup_only: bool
    expected: bool


STALE_DELETION_CASES = [
    StaleDeletionCase(name="no_filter_deletes", members=[], limit=[], cleanup_only=False, expected=True),
    StaleDeletionCase(name="cleanup_only_deletes", members=[], limit=[], cleanup_only=True, expected=True),
    StaleDeletionCase(
        name="members_filter_deletes", members=[EXISTING_MEMBER], limit=[], cleanup_only=False, expected=True
    ),
    StaleDeletionCase(
        name="limit_filter_does_not", members=[], limit=[EXISTING_ARTIFACT], cleanup_only=False, expected=False
    ),
    StaleDeletionCase(
        name="both_filters_do_not",
        members=[EXISTING_MEMBER],
        limit=[EXISTING_ARTIFACT],
        cleanup_only=False,
        expected=False,
    ),
]


@pytest.mark.parametrize("case", STALE_DELETION_CASES, ids=lambda case: case.name)
def test_deletes_stale_artifacts(case: StaleDeletionCase) -> None:
    """Only a request limited to given artifacts leaves the artifacts of former members in place."""
    request = _request(members=case.members, limit=case.limit, cleanup_only=case.cleanup_only)

    assert request.deletes_stale_artifacts is case.expected


def test_members_filter_processes_a_new_member_the_limit_filter_would_drop() -> None:
    # The safety-critical contrast: a group with one existing-artifact member and one artifact-less
    # new member. members=[both] processes both; the limit filter alone would silently drop the new
    # member because it keys on the (absent) artifact id.
    both = _request(members=[EXISTING_MEMBER, NEW_MEMBER])
    assert both.get_member_filter().selects(member_id=EXISTING_MEMBER, artifact_id=EXISTING_ARTIFACT) is True
    assert both.get_member_filter().selects(member_id=NEW_MEMBER, artifact_id=None) is True

    limit_only = _request(limit=[EXISTING_ARTIFACT])
    assert limit_only.get_member_filter().selects(member_id=NEW_MEMBER, artifact_id=None) is False


def test_member_filter_of_a_copy_uses_the_filters_of_the_copy() -> None:
    request = _request(members=[EXISTING_MEMBER])
    assert request.get_member_filter().selects(member_id=EXISTING_MEMBER, artifact_id=None) is True

    narrowed = request.model_copy(update={"members": [NEW_MEMBER]})
    member_filter = narrowed.get_member_filter()
    assert member_filter.selects(member_id=NEW_MEMBER, artifact_id=None) is True
    assert member_filter.selects(member_id=EXISTING_MEMBER, artifact_id=None) is False
