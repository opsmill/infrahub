from pydantic import Field

from infrahub.message_bus import InfrahubMessage


class RefreshRegistryStagedSchema(InfrahubMessage):
    """Sent so that every process drops the staged schema of a branch from its cache.

    It is sent when the schema change staged on the branch is replaced, discarded or applied, and when the branch is
    deleted.
    """

    branch: str = Field(..., description="The branch whose staged schema is dropped")
