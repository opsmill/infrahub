import type { NodeAttributeWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { LineageMetadataRows } from "@/entities/nodes/object/ui/metadata/lineage-metadata-rows";
import { MetadataDateRow } from "@/entities/nodes/object/ui/metadata/metadata-date-row";
import { MetadataList } from "@/entities/nodes/object/ui/metadata/metadata-list";

export function AttributeMetadataList({ attribute }: { attribute: NodeAttributeWithMetadata }) {
  return (
    <MetadataList>
      <MetadataDateRow label="Updated" date={attribute.updated_at} account={attribute.updated_by} />
      <LineageMetadataRows lineageMetadata={attribute} />
    </MetadataList>
  );
}
