from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from infrahub_sdk.schema.repository import InfrahubWatchConfig

from infrahub.git.fingerprint.composer import CheckDefinitionFingerprintInput
from infrahub.git.fingerprint.registry import FingerprintKind, FingerprintRegistry
from tests.unit.git.fingerprint.conftest import (
    NON_CANONICAL_PATH_CASES,
    NonCanonicalPathCase,
    build_composer,
    expected_rejection,
)

QUERY_NAME = "q"
BLOBS = {"checks/interfaces.py": "sha-check"}


def _input(**overrides: Any) -> CheckDefinitionFingerprintInput:
    defaults: dict[str, Any] = {
        "name": "interfaces",
        "query_name": QUERY_NAME,
        "dependencies": ("checks/interfaces.py",),
        "dependencies_complete": True,
        "watch": InfrahubWatchConfig(files=[]),
        "parameters": {"name": "name__value"},
        "file_path": "checks/interfaces.py",
        "class_name": "Check",
        "target_group_id": "group-1",
        "timeout": 10,
    }
    defaults.update(overrides)
    return CheckDefinitionFingerprintInput(**defaults)


def _digest(
    *,
    query_fingerprint: str | None = "query-fp",
    commit: str = "commit-1",
    blobs: dict[str, str] | None = None,
    **overrides: Any,
) -> str:
    registry = FingerprintRegistry()
    if query_fingerprint is not None:
        registry.register(kind=FingerprintKind.QUERY, name=QUERY_NAME, fingerprint=query_fingerprint)
    composer = build_composer(blob_shas=blobs or BLOBS, commit=commit, registry=registry)
    return composer.compose_check_definition(_input(**overrides))


@dataclass
class HashedInputCase:
    name: str
    overrides: dict[str, Any] = field(default_factory=dict)


HASHED_INPUT_CASES = [
    HashedInputCase(name="query_fingerprint", overrides={"query_fingerprint": "other-query-fp"}),
    HashedInputCase(name="dependency_blob_sha", overrides={"blobs": {"checks/interfaces.py": "sha-check-edited"}}),
    HashedInputCase(name="dependencies_complete", overrides={"dependencies_complete": False}),
    HashedInputCase(name="watch", overrides={"watch": None}),
    HashedInputCase(name="parameters", overrides={"parameters": {"name": "other__value"}}),
    HashedInputCase(name="parameters_absent", overrides={"parameters": None}),
    HashedInputCase(name="file_path", overrides={"file_path": "checks/other.py"}),
    HashedInputCase(name="class_name", overrides={"class_name": "Other"}),
    HashedInputCase(name="target_group_id", overrides={"target_group_id": "group-2"}),
    HashedInputCase(name="global_check", overrides={"target_group_id": None}),
    HashedInputCase(name="timeout", overrides={"timeout": 60}),
]


@pytest.mark.parametrize("case", HASHED_INPUT_CASES, ids=lambda case: case.name)
def test_a_change_to_a_hashed_input_changes_the_fingerprint(case: HashedInputCase) -> None:
    assert _digest(**case.overrides) != _digest()


def test_name_is_the_registry_key_and_not_hashed() -> None:
    registry = FingerprintRegistry()
    registry.register(kind=FingerprintKind.QUERY, name=QUERY_NAME, fingerprint="query-fp")
    composer = build_composer(blob_shas=BLOBS, commit="commit-1", registry=registry)

    first = composer.compose_check_definition(_input(name="interfaces"))
    renamed = composer.compose_check_definition(_input(name="renamed"))

    assert first == renamed
    assert registry.get(kind=FingerprintKind.CHECK_DEFINITION, name="interfaces") == first
    assert registry.get(kind=FingerprintKind.CHECK_DEFINITION, name="renamed") == renamed


def test_changes_on_file_path_within_an_unchanged_closure() -> None:
    """Moving the entry point between two files already in the closure moves the fingerprint."""
    blobs = {**BLOBS, "checks/sibling.py": "sha-sibling"}
    closure = ("checks/interfaces.py", "checks/sibling.py")

    base = _digest(blobs=blobs, dependencies=closure, file_path="checks/interfaces.py")
    repointed = _digest(blobs=blobs, dependencies=closure, file_path="checks/sibling.py")

    assert base != repointed


@dataclass
class CommitFoldCase:
    name: str
    overrides: dict[str, Any]
    folds_commit_id: bool


COMMIT_FOLD_CASES = [
    CommitFoldCase(name="watch_declared_and_everything_resolved", overrides={}, folds_commit_id=False),
    CommitFoldCase(
        name="watch_naming_extra_files", overrides={"watch": InfrahubWatchConfig(files=["lib/"])}, folds_commit_id=False
    ),
    CommitFoldCase(name="no_watch_block", overrides={"watch": None}, folds_commit_id=True),
    CommitFoldCase(name="incomplete_closure", overrides={"dependencies_complete": False}, folds_commit_id=True),
    CommitFoldCase(name="query_fingerprint_not_resolved", overrides={"query_fingerprint": None}, folds_commit_id=True),
    CommitFoldCase(name="no_query", overrides={"query_name": None}, folds_commit_id=True),
]


@pytest.mark.parametrize("case", COMMIT_FOLD_CASES, ids=lambda case: case.name)
def test_folds_the_commit_id_only_when_the_inputs_cannot_be_trusted(case: CommitFoldCase) -> None:
    on_first_commit = _digest(commit="commit-1", **case.overrides)
    on_second_commit = _digest(commit="commit-2", **case.overrides)

    assert (on_first_commit != on_second_commit) is case.folds_commit_id


@pytest.mark.parametrize("case", NON_CANONICAL_PATH_CASES, ids=lambda case: case.name)
def test_rejects_a_non_canonical_file_path(case: NonCanonicalPathCase) -> None:
    with pytest.raises(ValueError, match=expected_rejection(field="file_path", value=case.value)):
        _input(file_path=case.value)
