from pydantic import Field

from infrahub.message_bus import InfrahubMessage


class RefreshRegistryStagedSchema(InfrahubMessage):
    """Drops the staged schema of a branch from the cache of every process, the sending one included."""

    branch: str = Field(..., description="The branch whose staged schema is dropped")
