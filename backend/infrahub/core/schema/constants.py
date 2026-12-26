from enum import Enum

from pydantic import BaseModel

from . import internal_schema

INTERNAL_SCHEMA_NODE_KINDS = [node["namespace"] + node["name"] for node in internal_schema["nodes"]]

SUPPORTED_SCHEMA_EXTENSION_TYPE = ["NodeExtensionSchema"]

IGNORE_FOR_NODE = {"id", "state", "filters", "relationships", "attributes"}


class SchemaNamespace(BaseModel):
    name: str
    user_editable: bool


class StoredSchemaProcessing(Enum):
    """What the read of a stored schema does with the kinds that it read from the database."""

    VALIDATED = "validated"
    """Derive the values and the kinds that the database does not hold, and validate the result."""

    NOT_VALIDATED = "not_validated"
    """Derive the same values and kinds, and validate nothing. A path that names a missing field can still raise."""

    NONE = "none"
    """Return the kinds with their stored values: no generated kind and no inherited field is added."""
