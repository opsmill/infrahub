import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import { getLineageMetadataNodeCount } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-node-count";
import { OwnersRow } from "@/entities/nodes/object/ui/metadata/owners-row";
import { SourcesRow } from "@/entities/nodes/object/ui/metadata/sources-row";

export function LineageMetadataRows({ lineageMetadata }: { lineageMetadata: LineageMetadata }) {
  const { ownership, sources } = lineageMetadata;
  if (!ownership && getLineageMetadataNodeCount(sources) === 0) return null;

  return (
    <>
      {ownership && <OwnersRow ownership={ownership} />}
      <SourcesRow sources={sources} />
    </>
  );
}
