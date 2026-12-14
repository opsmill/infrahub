from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator

from infrahub.core.branch import Branch
from infrahub.core.models import SchemaUpdateConstraintInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.validators.model import SchemaViolation
from infrahub.message_bus import InfrahubResponseData


class SchemaValidateMigrationData(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    branch: Branch
    schema_branch: SchemaBranch
    constraints: list[SchemaUpdateConstraintInfo]
    is_isolated: bool = Field(
        ...,
        description=(
            "Whether to read the default branch as it was when the branch was created or last rebased; False reads its "
            "current data, which a merge or a rebase produces"
        ),
    )

    @model_serializer()
    def serialize_model(self) -> dict[str, Any]:
        return {
            "branch": self.branch.model_dump(),
            "schema_branch": self.schema_branch.to_dict_schema_object(),
            # The validation workflow reads no cause, so its payload leaves them out.
            "constraints": [constraint.model_dump(exclude={"causes"}) for constraint in self.constraints],
            "is_isolated": self.is_isolated,
        }

    @field_validator("schema_branch", mode="before")
    @classmethod
    def validate_schema_branch(cls, value: Any) -> SchemaBranch:
        return SchemaBranch.validate(data=value)


VALIDATION_ERROR_NODE_ID = "unknown"
"""The node ID that stands for a validation that raised, where each failure is reported with a node."""


class SchemaValidatorPathResponseData(InfrahubResponseData):
    violations: list[SchemaViolation] = Field(default_factory=list)
    constraint_name: str
    schema_path: SchemaPath
    error: str | None = None
    """The text of the exception that a checker raised; the validation then holds no violation."""

    @model_validator(mode="after")
    def validate_error_excludes_violations(self) -> Self:
        """Require a validation that raised to hold no violation.

        Raises:
            ValueError: If the response holds both an error and violations.

        """
        if self.error is not None and self.violations:
            raise ValueError("A validation response holds an error or violations, not both")
        return self

    @property
    def has_failed(self) -> bool:
        """Whether a node violates the constraint or the validation raised."""
        return self.error is not None or bool(self.violations)

    def get_messages(self) -> list[str]:
        """Return the error of a validation that raised, or the message of each violation."""
        if self.error is not None:
            return [self.error]
        return [violation.message for violation in self.violations]
