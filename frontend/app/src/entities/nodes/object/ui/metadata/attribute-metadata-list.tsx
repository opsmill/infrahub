import type { NodeAttributeWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { DataLineageRows } from "@/entities/nodes/object/ui/metadata/data-lineage-rows";
import { MetadataDateRow } from "@/entities/nodes/object/ui/metadata/metadata-date-row";
import { MetadataList } from "@/entities/nodes/object/ui/metadata/metadata-list";

export function AttributeMetadataList({ attribute }: { attribute: NodeAttributeWithMetadata }) {
  return (
    <MetadataList>
      <MetadataDateRow label="Updated" date={attribute.updated_at} account={attribute.updated_by} />
      <DataLineageRows lineage={attribute} />
    </MetadataList>
  );
}
