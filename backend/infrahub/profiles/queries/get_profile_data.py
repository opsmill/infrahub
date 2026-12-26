from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import NULL_VALUE, RelationshipDirection
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from infrahub.core.schema import RelationshipSchema
    from infrahub.database import InfrahubDatabase


@dataclass
class RelationshipFilter:
    relationship_identifier: str
    direction: RelationshipDirection

    def __hash__(self) -> int:
        return hash((self.relationship_identifier, self.direction))

    @classmethod
    def for_relationship(cls, relationship: RelationshipSchema) -> RelationshipFilter:
        """Return the filter that selects, on a profile, the peers it holds for the relationship."""
        return cls(relationship_identifier=f"profile_{relationship.get_identifier()}", direction=relationship.direction)


@dataclass
class ProfileData:
    uuid: str
    priority: float | int
    attribute_values: dict[str, Any]
    relationship_peers: dict[RelationshipFilter, list[str]]

    def peers_of(self, relationship: RelationshipSchema) -> list[str]:
        """Return the ids of the peers the profile holds for the relationship, empty when it holds none."""
        return self.relationship_peers.get(RelationshipFilter.for_relationship(relationship=relationship), [])


class GetProfileDataQuery(Query):
    name = "profile_get_data"
    type: QueryType = QueryType.READ
    insert_return: bool = False

    def __init__(
        self,
        *args: Any,
        profile_ids: list[str],
        attr_names: list[str],
        include_relationships: list[RelationshipFilter] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.profile_ids = profile_ids
        self.attr_names = attr_names
        self.include_relationships = include_relationships or []

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        branch_filter, branch_params = self.branch.get_query_filter_path(at=self.at)
        self.params.update(branch_params)
        self.params["profile_ids"] = self.profile_ids
        self.params["attr_names"] = self.attr_names + ["profile_priority"]

        # Prepare relationship filters
        outbound_identifiers = []
        inbound_identifiers = []
        bidirectional_identifiers = []
        for rf in self.include_relationships:
            if rf.direction == RelationshipDirection.OUTBOUND:
                outbound_identifiers.append(rf.relationship_identifier)
            elif rf.direction == RelationshipDirection.INBOUND:
                inbound_identifiers.append(rf.relationship_identifier)
            elif rf.direction == RelationshipDirection.BIDIR:
                bidirectional_identifiers.append(rf.relationship_identifier)

        self.params["outbound_identifiers"] = outbound_identifiers
        self.params["inbound_identifiers"] = inbound_identifiers
        self.params["bidirectional_identifiers"] = bidirectional_identifiers
        self.params["relationship_names"] = outbound_identifiers + bidirectional_identifiers + inbound_identifiers

        profiles_query = """
// --------------
// get the Profile nodes
// --------------
MATCH (profile:Node)
WHERE profile.uuid IN $profile_ids
// --------------
// make sure we only use the active ones
// --------------
CALL (profile) {
    MATCH (profile)-[r:IS_PART_OF]->(:Root)
    WHERE %(branch_filter)s
    WITH r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    RETURN r.status = "active" AS is_active
    LIMIT 1
}
WITH profile
WHERE is_active = TRUE
// --------------
// get the attributes that we care about
// --------------
OPTIONAL MATCH (profile)-[:HAS_ATTRIBUTE]-(attr:Attribute)
WHERE attr.name IN $attr_names
WITH DISTINCT profile, attr
CALL (profile, attr) {
    OPTIONAL MATCH (profile)-[r:HAS_ATTRIBUTE]->(attr)
    WHERE %(branch_filter)s
    WITH r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    RETURN r.status = "active" AS r1_is_active
}
// --------------
// get the attribute values
// --------------
CALL (attr) {
    OPTIONAL MATCH (attr)-[r:HAS_VALUE]->(av)
    WHERE %(branch_filter)s
    WITH r, av
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    RETURN av, r.status = "active" AS r2_is_active
    LIMIT 1
}
// --------------
// filter out null and inactive attributes
// --------------
WITH profile, CASE
    WHEN attr IS NOT NULL AND av IS NOT NULL AND r1_is_active = TRUE AND r2_is_active = TRUE THEN [attr.name, av.value]
    ELSE NULL
END AS attribute_details
WITH profile, collect(attribute_details) AS attributes
        """ % {"branch_filter": branch_filter}
        self.add_to_query(profiles_query)
        self.return_labels = ["profile_uuid", "attributes", "relationships"]

        if not self.include_relationships:
            self.add_to_query("RETURN profile.uuid AS profile_uuid, attributes, [] AS relationships")
            return

        relationships_query = """
// --------------
// get the relationships that we want for this profile
// start from their names, because the profile also links to each node and template that uses it
// --------------
OPTIONAL MATCH (profile)-[r:IS_RELATED]-(rel:Relationship)
%(index_hint)s
WHERE rel.name IN $relationship_names
AND %(branch_filter)s
WITH DISTINCT profile, attributes, rel
// --------------
// filter to active near-side relationships with names and directions we want
// --------------
CALL (profile, rel) {
    OPTIONAL MATCH (profile)-[r:IS_RELATED]-(rel)
    WHERE (
        (rel.name IN $outbound_identifiers AND startNode(r) = profile)
        OR (rel.name IN $bidirectional_identifiers AND startNode(r) = profile)
        OR (rel.name IN $inbound_identifiers AND startNode(r) = rel)
    )
    AND %(branch_filter)s
    RETURN r AS r1
    ORDER BY r1.branch_level DESC, r1.from DESC, r1.status ASC
    LIMIT 1
}
WITH profile, attributes, r1, rel
// --------------
// filter to active far-side relationships with names and directions we want
// --------------
CALL (profile, rel) {
    OPTIONAL MATCH (rel)-[r:IS_RELATED]-(peer)
    WHERE peer <> profile
    AND (
        (rel.name IN $outbound_identifiers AND startNode(r) = rel)
        OR (rel.name IN $bidirectional_identifiers AND startNode(r) = peer)
        OR (rel.name IN $inbound_identifiers AND startNode(r) = peer)
    )
    AND %(branch_filter)s
    RETURN r AS r2, peer
    ORDER BY r2.branch_level DESC, r2.from DESC, r2.status ASC
    LIMIT 1
}
WITH profile, attributes, r1, rel, r2, peer
// --------------
// save the direction of the relationship
// --------------
WITH *, CASE
    WHEN r1 IS NULL OR r2 IS NULL THEN NULL
    WHEN startNode(r1) = profile AND startNode(r2) = rel THEN "outbound"
    WHEN startNode(r1) = rel AND startNode(r2) = peer THEN "inbound"
    ELSE "bidirectional"
END AS direction
// --------------
// filter out null and inactive relationships
// --------------
WITH profile, attributes, CASE
    WHEN rel IS NOT NULL AND peer IS NOT NULL AND r1.status = "active" AND r2.status = "active" THEN [rel.name, direction, peer.uuid]
    ELSE NULL
END AS relationship_details
WITH profile, attributes, collect(relationship_details) AS relationships
RETURN profile.uuid AS profile_uuid, attributes, relationships
        """ % {
            "branch_filter": branch_filter,
            "index_hint": db.dialect.index_hint(variable="rel", label="Relationship", prop="name"),
        }
        self.add_to_query(relationships_query)

    def get_profile_data(self) -> list[ProfileData]:
        profile_data_list: list[ProfileData] = []
        for result in self.results:
            profile_uuid = result.get_as_type(label="profile_uuid", return_type=str)

            profile_data = ProfileData(
                uuid=profile_uuid, priority=float("inf"), attribute_values={}, relationship_peers={}
            )

            for attr_pair in result.get_list(label="attributes"):
                match attr_pair:
                    case [str() as attr_name, attr_value]:
                        if attr_value == NULL_VALUE:
                            attr_value = None
                        if attr_name == "profile_priority":
                            # A null priority keeps the default, which ranks the profile below every profile with one.
                            if isinstance(attr_value, int | float | str):
                                profile_data.priority = int(attr_value)
                        else:
                            profile_data.attribute_values[attr_name] = attr_value

            # Parse relationships
            for rel_tuple in result.get_list(label="relationships"):
                match rel_tuple:
                    case [str() as rel_name, str() as direction_str, str() as peer_uuid]:
                        direction = RelationshipDirection(direction_str)
                        rel_filter = RelationshipFilter(relationship_identifier=rel_name, direction=direction)
                        if rel_filter not in profile_data.relationship_peers:
                            profile_data.relationship_peers[rel_filter] = []
                        profile_data.relationship_peers[rel_filter].append(peer_uuid)

            profile_data_list.append(profile_data)
        return profile_data_list
