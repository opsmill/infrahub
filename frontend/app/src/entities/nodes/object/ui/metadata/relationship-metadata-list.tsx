import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";
import { DataLineageRows } from "@/entities/nodes/object/ui/metadata/data-lineage-rows";
import { MetadataList } from "@/entities/nodes/object/ui/metadata/metadata-list";

export function RelationshipMetadataList({ lineage }: { lineage: DataLineage }) {
  return (
    <MetadataList>
      <DataLineageRows lineage={lineage} />
    </MetadataList>
  );
}
