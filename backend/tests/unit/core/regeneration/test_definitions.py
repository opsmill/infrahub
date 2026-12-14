from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from graphql import OperationDefinitionNode, parse

from infrahub.checks.models import CheckDefinitionModel, QuerylessCheckDefinition
from infrahub.core.constants import InfrahubKind
from infrahub.core.regeneration.definitions import (
    GATHER_CHECK_DEFINITIONS,
    GATHER_CHECK_DEFINITIONS_NOT_REBASED,
    parse_artifact_definitions,
    parse_check_definitions,
    selects_repository,
)

QUERY_PAYLOAD = "query { TestingCar { edges { node { name { value } } } } }"


def _attribute(value: Any) -> dict[str, Any]:
    """Wrap a value the way an attribute resolves in a GraphQL response.

    An unset optional attribute still resolves as an object; only its ``value`` is null.
    """
    return {"value": value}


def _artifact_definition_edge(
    *,
    transform_typename: str = InfrahubKind.TRANSFORMJINJA2,
    dependencies: list[str] | None = None,
    dependencies_complete: bool | None = None,
    fingerprint: str | None = None,
) -> dict[str, Any]:
    """Build one edge of the artifact-definition gathering query's response."""
    transformation: dict[str, Any] = {
        "__typename": transform_typename,
        "timeout": _attribute(30),
        "dependencies": _attribute(dependencies),
        "dependencies_complete": _attribute(dependencies_complete),
        "query": {
            "node": {
                "id": "query-1",
                "name": _attribute("GetCars"),
                "query": _attribute(QUERY_PAYLOAD),
            }
        },
        "repository": {"node": {"id": "repo-1"}},
    }
    if transform_typename == InfrahubKind.TRANSFORMJINJA2:
        transformation["template_path"] = _attribute("templates/config.j2")
    elif transform_typename == InfrahubKind.TRANSFORMPYTHON:
        transformation["class_name"] = _attribute("CarTransform")
        transformation["file_path"] = _attribute("transforms/car.py")
        transformation["convert_query_response"] = _attribute(True)

    return {
        "node": {
            "id": "def-1",
            "name": _attribute("car-config"),
            "artifact_name": _attribute("config"),
            "content_type": _attribute("text/plain"),
            "fingerprint": _attribute(fingerprint),
            "targets": {"node": {"id": "group-1"}},
            "transformation": {"node": transformation},
        }
    }


def test_transform_without_a_computed_closure_parses() -> None:
    """A transform whose closure and fingerprint were never computed parses with those left unset.

    This is the state of every transform imported before closures existed, so it has to survive
    parsing: the untrusted-closure classification downstream is what turns it into a full
    regeneration, and it can only run on a parsed definition.
    """
    parsed = parse_artifact_definitions([_artifact_definition_edge()])

    assert len(parsed) == 1
    definition = parsed[0]
    assert definition.dependencies is None
    assert definition.dependencies_complete is None
    assert definition.fingerprint is None


def test_computed_closure_is_carried_through() -> None:
    parsed = parse_artifact_definitions(
        [
            _artifact_definition_edge(
                dependencies=["partials/header.j2", "templates/config.j2"],
                dependencies_complete=True,
                fingerprint="abc123",
            )
        ]
    )

    definition = parsed[0]
    assert definition.dependencies == ["partials/header.j2", "templates/config.j2"]
    assert definition.dependencies_complete is True
    assert definition.fingerprint == "abc123"


def test_jinja2_transform_carries_its_template_path() -> None:
    parsed = parse_artifact_definitions([_artifact_definition_edge(transform_typename=InfrahubKind.TRANSFORMJINJA2)])

    definition = parsed[0]
    assert definition.transform_kind == InfrahubKind.TRANSFORMJINJA2
    assert (definition.template_path, definition.class_name, definition.file_path) == (
        "templates/config.j2",
        "",
        "",
    )


def test_python_transform_carries_its_entry_point() -> None:
    parsed = parse_artifact_definitions([_artifact_definition_edge(transform_typename=InfrahubKind.TRANSFORMPYTHON)])

    definition = parsed[0]
    assert definition.transform_kind == InfrahubKind.TRANSFORMPYTHON
    assert (definition.class_name, definition.file_path, definition.template_path) == (
        "CarTransform",
        "transforms/car.py",
        "",
    )
    assert definition.convert_query_response is True


@dataclass(frozen=True, kw_only=True)
class RepositoryFilterCase:
    name: str
    exclude_repository_ids: list[str] | None
    include_repository_ids: list[str] | None
    expected: bool


REPOSITORY_FILTER_CASES = [
    RepositoryFilterCase(
        name="empty_include_list_keeps_the_definition",
        exclude_repository_ids=None,
        include_repository_ids=[],
        expected=True,
    ),
    RepositoryFilterCase(
        name="exclusion_wins_over_inclusion",
        exclude_repository_ids=["repo-1"],
        include_repository_ids=["repo-1"],
        expected=False,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REPOSITORY_FILTER_CASES])
def test_selects_repository(case: RepositoryFilterCase) -> None:
    selected = selects_repository(
        repository_id="repo-1",
        exclude_repository_ids=case.exclude_repository_ids,
        include_repository_ids=case.include_repository_ids,
    )

    assert selected is case.expected


def _check_definition_edge(
    *, with_query: bool = True, group_id: str | None = "group-1", with_closure: bool = True
) -> dict[str, Any]:
    """Build one edge of a check definition query's response."""
    node: dict[str, Any] = {
        "id": "check-def-1",
        "name": _attribute("interface-description"),
        "file_path": _attribute("checks/interface.py"),
        "class_name": _attribute("InterfaceCheck"),
        "timeout": _attribute(10),
        "parameters": _attribute(None),
        "targets": {"node": {"id": group_id} if group_id else None},
        "repository": {"node": {"id": "repo-1"}},
        "query": {
            "node": {"id": "query-1", "name": _attribute("GetCars"), "query": _attribute(QUERY_PAYLOAD)}
            if with_query
            else None
        },
    }
    if with_closure:
        node["fingerprint"] = _attribute("fp-1")
        node["dependencies"] = _attribute(["checks/interface.py"])
        node["dependencies_complete"] = _attribute(True)
    return {"node": node}


def _expected_check_definition(
    *, fingerprint: str | None, dependencies: list[str] | None, dependencies_complete: bool | None
) -> CheckDefinitionModel:
    return CheckDefinitionModel(
        definition_id="check-def-1",
        definition_name="interface-description",
        query_id="query-1",
        query_name="GetCars",
        query_payload=QUERY_PAYLOAD,
        repository_id="repo-1",
        group_id="group-1",
        file_path="checks/interface.py",
        class_name="InterfaceCheck",
        parameters={},
        timeout=10,
        fingerprint=fingerprint,
        dependencies=dependencies,
        dependencies_complete=dependencies_complete,
    )


@dataclass(frozen=True, kw_only=True)
class CheckDefinitionParseCase:
    name: str
    edge: dict[str, Any]
    expected: CheckDefinitionModel | QuerylessCheckDefinition


CHECK_DEFINITION_PARSE_CASES = [
    CheckDefinitionParseCase(
        name="definition_with_a_query",
        edge=_check_definition_edge(),
        expected=_expected_check_definition(
            fingerprint="fp-1", dependencies=["checks/interface.py"], dependencies_complete=True
        ),
    ),
    CheckDefinitionParseCase(
        name="definition_without_a_query",
        edge=_check_definition_edge(with_query=False),
        expected=QuerylessCheckDefinition(
            definition_id="check-def-1",
            definition_name="interface-description",
            repository_id="repo-1",
            group_id="group-1",
        ),
    ),
    CheckDefinitionParseCase(
        name="global_definition_without_a_query",
        edge=_check_definition_edge(with_query=False, group_id=None),
        expected=QuerylessCheckDefinition(
            definition_id="check-def-1",
            definition_name="interface-description",
            repository_id="repo-1",
            group_id=None,
        ),
    ),
    CheckDefinitionParseCase(
        name="branch_not_rebased_leaves_the_closure_unset",
        edge=_check_definition_edge(with_closure=False),
        expected=_expected_check_definition(fingerprint=None, dependencies=None, dependencies_complete=None),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CHECK_DEFINITION_PARSE_CASES])
def test_parse_check_definitions(case: CheckDefinitionParseCase) -> None:
    assert parse_check_definitions([case.edge]) == [case.expected]


@dataclass(frozen=True, kw_only=True)
class CheckDefinitionQueryCase:
    name: str
    query: str
    expected_closure_attributes: set[str]


CHECK_DEFINITION_QUERY_CASES = [
    CheckDefinitionQueryCase(
        name="rebased_branch",
        query=GATHER_CHECK_DEFINITIONS,
        expected_closure_attributes={"fingerprint", "dependencies", "dependencies_complete"},
    ),
    CheckDefinitionQueryCase(
        name="branch_not_rebased", query=GATHER_CHECK_DEFINITIONS_NOT_REBASED, expected_closure_attributes=set()
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CHECK_DEFINITION_QUERY_CASES])
def test_check_definition_query_reads_the_closure_only_on_a_rebased_branch(case: CheckDefinitionQueryCase) -> None:
    document = parse(case.query)
    operation = document.definitions[0]
    assert isinstance(operation, OperationDefinitionNode)
    node_field = operation.selection_set.selections[0].selection_set.selections[0].selection_set.selections[0]
    field_names = {selection.name.value for selection in node_field.selection_set.selections}

    assert field_names & {"fingerprint", "dependencies", "dependencies_complete"} == case.expected_closure_attributes
