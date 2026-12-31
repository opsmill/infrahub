from typing import Any

from infrahub.core.branch.models import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.query import Query, QueryType
from infrahub.database import InfrahubDatabase


class ArtifactDiffQuery(Query):
    name = "get_artifact_diff"
    type = QueryType.READ

    def __init__(
        self,
        target_branch: Branch,
        target_rel_identifier: str,
        definition_rel_identifier: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.target_branch = target_branch
        self.target_rel_identifier = target_rel_identifier
        self.definition_rel_identifier = definition_rel_identifier

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        source_branch_filter, branch_params = self.branch.get_query_filter_path(at=self.at.to_string())
        self.params.update(branch_params)

        self.params.update(
            {
                "source_branch_name": self.branch.name,
                "target_branch_name": self.target_branch.name,
                "target_rel_identifier": self.target_rel_identifier,
                "definition_rel_identifier": self.definition_rel_identifier,
            }
        )
        query = """
// -----------------------
// get the active artifacts on the source branch
// -----------------------
MATCH (source_artifact:%(artifact_kind)s)-[r:IS_PART_OF]->(:Root)
WHERE r.branch IN [$source_branch_name, $target_branch_name]
CALL (source_artifact) {
    MATCH (source_artifact)-[r:IS_PART_OF]->(:Root)
    WHERE %(source_branch_filter)s
    RETURN r AS root_rel
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
}
WITH source_artifact, root_rel
WHERE root_rel.status = "active"
CALL (source_artifact) {
    // -----------------------
    // get the artifact's target node
    // -----------------------
    CALL (source_artifact) {
        OPTIONAL MATCH (source_artifact)-[rrel1:IS_RELATED]-(rel_node:Relationship)-[rrel2:IS_RELATED]-(target_node:Node)
        WHERE rel_node.name = $target_rel_identifier
        AND all(r IN [rrel1, rrel2] WHERE ( %(source_branch_filter)s ))
        WITH target_node, rrel1, rrel2
        ORDER BY rrel1.branch_level DESC, rrel2.branch_level DESC, rrel1.from DESC, rrel2.from DESC, rrel1.status ASC, rrel2.status ASC
        WITH head(collect([
            target_node,
            rrel1.status = "active" AND rrel2.status = "active",
            $source_branch_name IN [rrel1.branch, rrel2.branch]
        ])) AS latest
        RETURN latest[0] AS target_node, latest[1] AS target_is_active, latest[2] AS target_on_source_branch
    }
    // -----------------------
    // get the artifact's definition node
    // -----------------------
    CALL (source_artifact) {
        OPTIONAL MATCH (source_artifact)-[rrel1:IS_RELATED]-(rel_node:Relationship)-[rrel2:IS_RELATED]-(definition_node:Node)
        WHERE rel_node.name = $definition_rel_identifier
        AND all(r IN [rrel1, rrel2] WHERE ( %(source_branch_filter)s ))
        WITH definition_node, rrel1, rrel2
        ORDER BY rrel1.branch_level DESC, rrel2.branch_level DESC, rrel1.from DESC, rrel2.from DESC, rrel1.status ASC, rrel2.status ASC
        WITH head(collect([
            definition_node,
            rrel1.status = "active" AND rrel2.status = "active",
            $source_branch_name IN [rrel1.branch, rrel2.branch]
        ])) AS latest
        RETURN latest[0] AS definition_node, latest[1] AS definition_is_active, latest[2] AS definition_on_source_branch
    }
    // -----------------------
    // get the artifact's checksum
    // -----------------------
    CALL (source_artifact) {
        OPTIONAL MATCH (source_artifact)-[attr_rel:HAS_ATTRIBUTE]->(attr:Attribute)-[value_rel:HAS_VALUE]->(attr_val:AttributeValue)
        WHERE attr.name = "checksum"
        AND all(r IN [attr_rel, value_rel] WHERE ( %(source_branch_filter)s ))
        WITH attr_val, attr_rel, value_rel
        ORDER BY value_rel.branch_level DESC, attr_rel.branch_level DESC, value_rel.from DESC, attr_rel.from DESC,
            value_rel.status ASC, attr_rel.status ASC
        WITH head(collect([
            attr_val.value,
            attr_rel.status = "active" AND value_rel.status = "active",
            $source_branch_name IN [attr_rel.branch, value_rel.branch]
        ])) AS latest
        RETURN latest[0] AS checksum, latest[1] AS checksum_is_active, latest[2] AS checksum_on_source_branch
    }
    // -----------------------
    // get the artifact's storage_id
    // -----------------------
    CALL (source_artifact) {
        OPTIONAL MATCH (source_artifact)-[attr_rel:HAS_ATTRIBUTE]->(attr:Attribute)-[value_rel:HAS_VALUE]->(attr_val:AttributeValue)
        WHERE attr.name = "storage_id"
        AND all(r IN [attr_rel, value_rel] WHERE ( %(source_branch_filter)s ))
        WITH attr_val, attr_rel, value_rel
        ORDER BY value_rel.branch_level DESC, attr_rel.branch_level DESC, value_rel.from DESC, attr_rel.from DESC,
            value_rel.status ASC, attr_rel.status ASC
        WITH head(collect([
            attr_val.value,
            attr_rel.status = "active" AND value_rel.status = "active",
            $source_branch_name IN [attr_rel.branch, value_rel.branch]
        ])) AS latest
        RETURN latest[0] AS storage_id, latest[1] AS storage_id_is_active, latest[2] AS storage_id_on_source_branch
    }
    WITH target_node, target_is_active, target_on_source_branch,
        definition_node, definition_is_active, definition_on_source_branch,
        checksum, checksum_is_active, checksum_on_source_branch,
        storage_id, storage_id_is_active, storage_id_on_source_branch
    WHERE (target_is_active AND target_on_source_branch)
    OR (definition_is_active AND definition_on_source_branch)
    OR (checksum_is_active AND checksum_on_source_branch)
    OR (storage_id_is_active AND storage_id_on_source_branch)
    RETURN CASE
        WHEN target_is_active = TRUE THEN target_node
        ELSE NULL
    END AS target_node,
    CASE
        WHEN definition_is_active = TRUE THEN definition_node
        ELSE NULL
    END AS definition_node,
    CASE
        WHEN checksum_is_active = TRUE THEN checksum
        ELSE NULL
    END AS source_checksum,
    CASE
        WHEN storage_id_is_active = TRUE THEN storage_id
        ELSE NULL
    END AS source_storage_id
}
CALL (target_node, definition_node){
    // -----------------------
    // get the corresponding artifact on the target branch, if it exists
    // -----------------------
    CALL (target_node, definition_node) {
        OPTIONAL MATCH path = (tn_target:Node)-[trel1:IS_RELATED]-(trel_node:Relationship)-[trel2:IS_RELATED]-
        (target_artifact:%(artifact_kind)s)-[drel1:IS_RELATED]-(drel_node:Relationship)-[drel2:IS_RELATED]-(definition_node)
        WHERE tn_target.uuid = target_node.uuid
        AND trel_node.name = $target_rel_identifier
        AND drel_node.name = $definition_rel_identifier
        AND all(
            r IN relationships(path)
            WHERE r.branch = $target_branch_name
        )
        WITH target_artifact, trel1, trel2, drel1, drel2
        ORDER BY trel1.from DESC, trel2.from DESC, drel1.from DESC, drel2.from DESC,
            trel1.status ASC, trel2.status ASC, drel1.status ASC, drel2.status ASC
        WITH head(collect([
            target_artifact,
            trel1.status = "active" AND trel2.status = "active" AND drel1.status = "active" AND drel2.status = "active"
        ])) AS latest
        RETURN latest[0] AS target_artifact, latest[1] AS artifact_is_active
    }
    WITH CASE
        WHEN artifact_is_active = TRUE THEN target_artifact
        ELSE NULL
    END as target_artifact
    // -----------------------
    // get the artifact's checksum on target branch
    // -----------------------
    CALL (target_artifact) {
        OPTIONAL MATCH (target_artifact)-[attr_rel:HAS_ATTRIBUTE]->(attr:Attribute)-[value_rel:HAS_VALUE]->(attr_val:AttributeValue)
        WHERE attr.name = "checksum"
        AND attr_rel.branch = $target_branch_name
        AND value_rel.branch = $target_branch_name
        WITH attr_val, attr_rel, value_rel
        ORDER BY value_rel.from DESC, attr_rel.from DESC, value_rel.status ASC, attr_rel.status ASC
        WITH head(collect([
            attr_val.value, attr_rel.status = "active" AND value_rel.status = "active"
        ])) AS latest
        RETURN latest[0] AS checksum, latest[1] AS checksum_is_active
    }
    // -----------------------
    // get the artifact's storage_id on target branch
    // -----------------------
    CALL (target_artifact) {
        OPTIONAL MATCH (target_artifact)-[attr_rel:HAS_ATTRIBUTE]->(attr:Attribute)-[value_rel:HAS_VALUE]->(attr_val:AttributeValue)
        WHERE attr.name = "storage_id"
        AND attr_rel.branch = $target_branch_name
        AND value_rel.branch = $target_branch_name
        WITH attr_val, attr_rel, value_rel
        ORDER BY value_rel.from DESC, attr_rel.from DESC, value_rel.status ASC, attr_rel.status ASC
        WITH head(collect([
            attr_val.value, attr_rel.status = "active" AND value_rel.status = "active"
        ])) AS latest
        RETURN latest[0] AS storage_id, latest[1] AS storage_id_is_active
    }
    RETURN target_artifact,
    CASE
        WHEN checksum_is_active = TRUE THEN checksum
        ELSE NULL
    END AS target_checksum,
    CASE
        WHEN storage_id_is_active = TRUE THEN storage_id
        ELSE NULL
    END AS target_storage_id
}
        """ % {"artifact_kind": InfrahubKind.ARTIFACT, "source_branch_filter": source_branch_filter}
        self.return_labels = [
            "source_artifact",
            "target_node",
            "definition_node",
            "source_checksum",
            "source_storage_id",
            "target_checksum",
            "target_storage_id",
        ]
        self.order_by = ["source_artifact.uuid", "target_node.uuid", "definition_node.uuid"]
        self.add_to_query(query=query)
