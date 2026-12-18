KIND_GRAPHQL_FIELD_NAME = "__kind__"

NODE_METADATA_TYPE = "InfrahubNodeMetadata"
RELATIONSHIP_METADATA_TYPE = "InfrahubRelationshipMetadata"

IS_PROTECTED_DEPRECATION_REASON = "Owners replace `is_protected`. Use `ownership` to read the owners of the attribute."
# No replacement is named, because a filter on a peer attribute has no owner filter of the same peer.
IS_PROTECTED_FILTER_DEPRECATION_REASON = "Owners replace `is_protected`."
IS_PROTECTED_INPUT_DEPRECATION_REASON = (
    "Owners replace `is_protected`. Use `owners` to set the owners of the attribute."
)
LINK_IS_PROTECTED_DEPRECATION_REASON = (
    "Owners replace `is_protected`. Use `ownership` on the relationship to read its owners."
)
LINK_IS_PROTECTED_INPUT_DEPRECATION_REASON = "Owners replace `is_protected`. Set the owners of the relationship."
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
    "`source` gives the number pool that tracks the value, else the source of the attribute when it has exactly one, "
    "else null. A write of `source` replaces the sources of the attribute."
)
