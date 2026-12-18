from typing import ClassVar

from pydantic import Field

from infrahub.message_bus import InfrahubMessage, Meta
from infrahub.message_bus.messages.refresh_registry_staged_schema import RefreshRegistryStagedSchema

from .constants import EVENT_NAMESPACE
from .models import InfrahubEvent


class SchemaChangeActionEvent(InfrahubEvent):
    """An event of the schema change that is staged on a branch."""

    branch_name: str = Field(..., description="The name of the branch")
    schema_change_id: str = Field(..., description="The ID of the schema change")

    def get_resource(self) -> dict[str, str]:
        return {
            "prefect.resource.id": f"infrahub.schema_change.{self.schema_change_id}",
            "infrahub.branch.name": self.branch_name,
            "infrahub.schema_change.id": self.schema_change_id,
        }

    def get_messages(self) -> list[InfrahubMessage]:
        return [RefreshRegistryStagedSchema(branch=self.branch_name, meta=Meta(initiator_id=self.meta.initiator_id))]


class SchemaChangeStagedEvent(SchemaChangeActionEvent):
    """Event generated when a schema change has been staged on a branch."""

    event_name: ClassVar[str] = f"{EVENT_NAMESPACE}.schema_change.staged"


class SchemaChangeDiscardedEvent(SchemaChangeActionEvent):
    """Event generated when the schema change staged on a branch has been discarded."""

    event_name: ClassVar[str] = f"{EVENT_NAMESPACE}.schema_change.discarded"


class SchemaChangeAppliedEvent(SchemaChangeActionEvent):
    """Event generated when the schema change staged on a branch has been applied."""

    event_name: ClassVar[str] = f"{EVENT_NAMESPACE}.schema_change.applied"

    version: int = Field(..., description="The version of the schema change in the history of the branch")
    schema_hash: str = Field(..., description="Schema hash of the branch after the apply")
