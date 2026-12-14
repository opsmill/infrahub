KIND_GRAPHQL_FIELD_NAME = "__kind__"

NODE_METADATA_TYPE = "InfrahubNodeMetadata"
RELATIONSHIP_METADATA_TYPE = "InfrahubRelationshipMetadata"

IS_PROTECTED_DEPRECATION_REASON = "Owners replace `is_protected`. Use `ownership` to read the owners of the attribute."
OWNER_DEPRECATION_REASON = (
    "Use `ownership` to read and `owners` to write the owners of the attribute. "
    "`owner` gives the own owner of the attribute when it has exactly one, else null. "
    "A write of `owner` replaces the own owners of the attribute."
)
FIELD_OWNERS_DEPRECATION_REASON = (
    "Use `owners` next to the value of an attribute. Relationships get `owners` on their input in a later release,"
    " which removes `field_owners`."
)
LINK_OWNER_DEPRECATION_REASON = (
    "Links have no owners, so `owner` is always null. Use `ownership` on the relationship to read its owners."
)
LINK_OWNER_INPUT_DEPRECATION_REASON = (
    "Links have no owners, so this value is not stored. Set the owners of the relationship."
)
SOURCE_DEPRECATION_REASON = (
    "Use `sources` to read and to write the sources of the attribute. "
    "`source` gives the source of the attribute when it has exactly one, else null. "
    "A write of `source` replaces the sources of the attribute."
)
