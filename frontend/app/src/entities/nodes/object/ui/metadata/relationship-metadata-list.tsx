import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import { LineageMetadataRows } from "@/entities/nodes/object/ui/metadata/lineage-metadata-rows";
import { MetadataList } from "@/entities/nodes/object/ui/metadata/metadata-list";

export function RelationshipMetadataList({
  lineageMetadata,
}: {
  lineageMetadata: LineageMetadata;
}) {
  return (
    <MetadataList>
      <LineageMetadataRows lineageMetadata={lineageMetadata} />
    </MetadataList>
  );
}
