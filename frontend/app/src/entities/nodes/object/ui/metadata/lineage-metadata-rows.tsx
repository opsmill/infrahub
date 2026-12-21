import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import { OwnersRow } from "@/entities/nodes/object/ui/metadata/owners-row";
import { SourcesRow } from "@/entities/nodes/object/ui/metadata/sources-row";

export function LineageMetadataRows({ lineageMetadata }: { lineageMetadata: LineageMetadata }) {
  if (!lineageMetadata.ownership) return null;

  return (
    <>
      <OwnersRow ownership={lineageMetadata.ownership} />
      <SourcesRow sources={lineageMetadata.sources} />
    </>
  );
}
