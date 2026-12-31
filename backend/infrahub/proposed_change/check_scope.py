"""The inputs of a run of the checks of a proposed change that limit it to some validators or some checks."""

from __future__ import annotations

from dataclasses import dataclass

from infrahub.core.constants import CheckType, InfrahubKind
from infrahub.exceptions import ValidationError
from infrahub.proposed_change.models import UserCheckScope

SCOPED_CHECK_TYPES = (CheckType.ARTIFACT, CheckType.USER)
SCOPED_CHECK_TYPES_TEXT = " or ".join(check_type.name for check_type in SCOPED_CHECK_TYPES)


@dataclass(frozen=True)
class ScopedKinds:
    """The kinds of the validator and of the checks that a scoped run of one check type limits itself to."""

    validator: str
    check: str
    validator_label: str
    """How an error names the validator, with its article."""

    checks_label: str
    """How an error names the checks."""


SCOPED_KINDS = {
    CheckType.ARTIFACT: ScopedKinds(
        validator=InfrahubKind.ARTIFACTVALIDATOR,
        check=InfrahubKind.ARTIFACTCHECK,
        validator_label="an artifact validator",
        checks_label="artifact checks",
    ),
    CheckType.USER: ScopedKinds(
        validator=InfrahubKind.USERVALIDATOR,
        check=InfrahubKind.STANDARDCHECK,
        validator_label="a user validator",
        checks_label="user checks",
    ),
}


def validate_scope_shape(*, validator_id: str | None, check_ids: list[str] | None) -> None:
    """Refuse a blank validator ID, a check ID without a validator ID, and an empty or blank list of check IDs.

    Raises:
        ValidationError: when one of those holds.

    """
    if validator_id is not None and not validator_id.strip():
        raise ValidationError("validator_id must not be blank")
    if check_ids is not None:
        if validator_id is None:
            raise ValidationError("check_ids requires validator_id")
        if not check_ids or any(not check_id.strip() for check_id in check_ids):
            raise ValidationError("check_ids must not be empty or contain blank IDs")


def validate_check_scope(
    *, check_type: CheckType, retry_failed_only: bool, validator_id: str | None, check_ids: list[str] | None
) -> list[str] | None:
    """Refuse a scope that the check type does not support, and return the check IDs without duplicates.

    Raises:
        ValidationError: when a scope input is given for a check type other than the scoped ones, or is malformed.

    """
    if retry_failed_only and check_type not in SCOPED_CHECK_TYPES:
        raise ValidationError(f"retry_failed_only requires check_type {SCOPED_CHECK_TYPES_TEXT}")
    if (validator_id is not None or check_ids is not None) and check_type not in SCOPED_CHECK_TYPES:
        raise ValidationError(f"validator_id and check_ids require check_type {SCOPED_CHECK_TYPES_TEXT}")
    validate_scope_shape(validator_id=validator_id, check_ids=check_ids)
    return None if check_ids is None else list(dict.fromkeys(check_ids))


def user_check_scope(
    *, check_type: CheckType, retry_failed_only: bool, validator_id: str | None, check_ids: list[str] | None
) -> UserCheckScope | None:
    """Return the scope of a run of user checks, or None when the run covers every check definition."""
    if check_type is not CheckType.USER or not (retry_failed_only or validator_id is not None):
        return None
    return UserCheckScope(retry_failed_only=retry_failed_only, validator_id=validator_id, check_ids=check_ids)
