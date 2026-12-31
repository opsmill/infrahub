from dataclasses import dataclass

import pytest

from infrahub.core.constants import CheckType
from infrahub.exceptions import ValidationError
from infrahub.proposed_change.check_scope import user_check_scope, validate_check_scope
from infrahub.proposed_change.models import UserCheckScope


@dataclass(frozen=True)
class RejectedScope:
    name: str
    check_type: CheckType
    retry_failed_only: bool
    validator_id: str | None
    check_ids: list[str] | None
    message: str


REJECTED_SCOPES = [
    RejectedScope(
        name="retry_of_data_checks",
        check_type=CheckType.DATA,
        retry_failed_only=True,
        validator_id=None,
        check_ids=None,
        message="retry_failed_only requires check_type ARTIFACT or USER",
    ),
    RejectedScope(
        name="validator_of_repository_checks",
        check_type=CheckType.REPOSITORY,
        retry_failed_only=False,
        validator_id="validator-1",
        check_ids=None,
        message="validator_id and check_ids require check_type ARTIFACT or USER",
    ),
    RejectedScope(
        name="checks_of_all_checks",
        check_type=CheckType.ALL,
        retry_failed_only=False,
        validator_id="validator-1",
        check_ids=["check-1"],
        message="validator_id and check_ids require check_type ARTIFACT or USER",
    ),
    RejectedScope(
        name="blank_validator",
        check_type=CheckType.USER,
        retry_failed_only=False,
        validator_id=" ",
        check_ids=None,
        message="validator_id must not be blank",
    ),
    RejectedScope(
        name="checks_without_validator",
        check_type=CheckType.USER,
        retry_failed_only=False,
        validator_id=None,
        check_ids=["check-1"],
        message="check_ids requires validator_id",
    ),
    RejectedScope(
        name="empty_checks",
        check_type=CheckType.ARTIFACT,
        retry_failed_only=False,
        validator_id="validator-1",
        check_ids=[],
        message="check_ids must not be empty or contain blank IDs",
    ),
    RejectedScope(
        name="blank_check",
        check_type=CheckType.USER,
        retry_failed_only=False,
        validator_id="validator-1",
        check_ids=["check-1", "  "],
        message="check_ids must not be empty or contain blank IDs",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REJECTED_SCOPES])
def test_a_scope_that_the_check_type_does_not_support_or_that_is_malformed_is_refused(case: RejectedScope) -> None:
    with pytest.raises(ValidationError, match=rf"^{case.message}$"):
        validate_check_scope(
            check_type=case.check_type,
            retry_failed_only=case.retry_failed_only,
            validator_id=case.validator_id,
            check_ids=case.check_ids,
        )


@pytest.mark.parametrize("check_type", [CheckType.ARTIFACT, CheckType.USER])
def test_the_scoped_check_types_accept_every_scope_input_and_drop_duplicate_check_ids(check_type: CheckType) -> None:
    check_ids = validate_check_scope(
        check_type=check_type,
        retry_failed_only=True,
        validator_id="validator-1",
        check_ids=["check-2", "check-1", "check-2"],
    )

    assert check_ids == ["check-2", "check-1"]


def test_a_run_without_scope_inputs_is_accepted_for_every_check_type() -> None:
    for check_type in CheckType:
        assert (
            validate_check_scope(check_type=check_type, retry_failed_only=False, validator_id=None, check_ids=None)
            is None
        )


@dataclass(frozen=True)
class UserScopeCase:
    name: str
    check_type: CheckType
    retry_failed_only: bool
    validator_id: str | None
    check_ids: list[str] | None
    expected: UserCheckScope | None


USER_SCOPE_CASES = [
    UserScopeCase(
        name="full_run",
        check_type=CheckType.USER,
        retry_failed_only=False,
        validator_id=None,
        check_ids=None,
        expected=None,
    ),
    UserScopeCase(
        name="artifact_run_has_no_user_scope",
        check_type=CheckType.ARTIFACT,
        retry_failed_only=True,
        validator_id="validator-1",
        check_ids=None,
        expected=None,
    ),
    UserScopeCase(
        name="failed_only",
        check_type=CheckType.USER,
        retry_failed_only=True,
        validator_id=None,
        check_ids=None,
        expected=UserCheckScope(retry_failed_only=True),
    ),
    UserScopeCase(
        name="validator",
        check_type=CheckType.USER,
        retry_failed_only=False,
        validator_id="validator-1",
        check_ids=None,
        expected=UserCheckScope(validator_id="validator-1"),
    ),
    UserScopeCase(
        name="results_of_a_validator",
        check_type=CheckType.USER,
        retry_failed_only=False,
        validator_id="validator-1",
        check_ids=["check-1"],
        expected=UserCheckScope(validator_id="validator-1", check_ids=["check-1"]),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in USER_SCOPE_CASES])
def test_the_scope_of_a_run_of_user_checks(case: UserScopeCase) -> None:
    assert (
        user_check_scope(
            check_type=case.check_type,
            retry_failed_only=case.retry_failed_only,
            validator_id=case.validator_id,
            check_ids=case.check_ids,
        )
        == case.expected
    )
