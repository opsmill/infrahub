from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.git.graphql_queries import GitRepositoryNodeQuery, StoredUserCheckQuery
from infrahub.git.models import GitRepoNode


class TestGitRepositoryNodeQuery:
    def test_render_query_contains_kind_and_fields(self) -> None:
        q = GitRepositoryNodeQuery()
        rendered = q.render_query()
        assert "CoreRepository" in rendered
        assert "id" in rendered
        assert "name" in rendered
        assert "location" in rendered

    def test_render_query_correct_structure(self) -> None:
        q = GitRepositoryNodeQuery()
        rendered = q.render_query()
        assert "GitFetchRepositories" in rendered
        assert "edges" in rendered
        assert "node" in rendered

    def test_parse_response_returns_repo_nodes(self) -> None:
        q = GitRepositoryNodeQuery()
        response = {
            "CoreRepository": {
                "edges": [
                    {
                        "node": {
                            "id": "abc-123",
                            "name": {"value": "repo-a"},
                            "location": {"value": "git@github.com:a/a.git"},
                        }
                    },
                    {
                        "node": {
                            "id": "def-456",
                            "name": {"value": "repo-b"},
                            "location": {"value": "git@github.com:b/b.git"},
                        }
                    },
                ]
            }
        }
        result = q.parse_response(response=response)
        assert result == [
            GitRepoNode(id="abc-123", name="repo-a", location="git@github.com:a/a.git"),
            GitRepoNode(id="def-456", name="repo-b", location="git@github.com:b/b.git"),
        ]

    def test_parse_response_empty_edges(self) -> None:
        q = GitRepositoryNodeQuery()
        assert q.parse_response(response={"CoreRepository": {"edges": []}}) == []

    def test_parse_response_missing_kind_key(self) -> None:
        q = GitRepositoryNodeQuery()
        assert q.parse_response(response={}) == []

    def test_parse_response_skips_nodes_with_missing_fields(self) -> None:
        q = GitRepositoryNodeQuery()
        response = {
            "CoreRepository": {
                "edges": [
                    {
                        "node": {
                            "id": "abc-123",
                            "name": {"value": "repo-a"},
                            "location": {"value": "git@github.com:a/a.git"},
                        }
                    },
                    {"node": {"id": "def-456"}},
                ]
            }
        }
        result = q.parse_response(response=response)
        assert result == [GitRepoNode(id="abc-123", name="repo-a", location="git@github.com:a/a.git")]


@dataclass(frozen=True)
class StoredCheckResponseCase:
    name: str
    response: dict[str, Any]
    expected: str | None


class TestStoredUserCheckQuery:
    def test_name_starting_with_dollar_is_sent_as_a_variable(self) -> None:
        q = StoredUserCheckQuery(validator_id="validator-1", name="$critical", check_instance_id="instance-1")
        assert "$critical" not in q.render_query()
        assert q.variables() == {"validator_id": "validator-1", "name": "$critical", "check_instance_id": "instance-1"}

    def test_without_check_instance_only_looks_up_by_name(self) -> None:
        q = StoredUserCheckQuery(validator_id="validator-1", name="device-1")
        assert "by_check_instance" not in q.render_query()
        assert "by_name" in q.render_query()
        assert q.variables() == {"validator_id": "validator-1", "name": "device-1"}

    @pytest.mark.parametrize(
        "case",
        [
            StoredCheckResponseCase(
                name="check-of-the-instance-wins",
                response={
                    "by_check_instance": {"edges": [{"node": {"id": "check-1"}}]},
                    "by_name": {"edges": [{"node": {"id": "check-2"}}]},
                },
                expected="check-1",
            ),
            StoredCheckResponseCase(
                name="falls-back-to-name",
                response={
                    "by_check_instance": {"edges": []},
                    "by_name": {"edges": [{"node": {"id": "check-2"}}]},
                },
                expected="check-2",
            ),
            StoredCheckResponseCase(
                name="name-only-query",
                response={"by_name": {"edges": [{"node": {"id": "check-2"}}]}},
                expected="check-2",
            ),
            StoredCheckResponseCase(
                name="no-stored-check",
                response={"by_check_instance": {"edges": []}, "by_name": {"edges": []}},
                expected=None,
            ),
        ],
        ids=lambda case: case.name,
    )
    def test_parse_response(self, case: StoredCheckResponseCase) -> None:
        q = StoredUserCheckQuery(validator_id="validator-1", name="device-1", check_instance_id="instance-1")
        assert q.parse_response(response=case.response) == case.expected
