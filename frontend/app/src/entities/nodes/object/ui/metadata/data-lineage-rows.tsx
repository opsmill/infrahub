import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";
import { OwnersRow } from "@/entities/nodes/object/ui/metadata/owners-row";
import { SourcesRow } from "@/entities/nodes/object/ui/metadata/sources-row";

export function DataLineageRows({ lineage }: { lineage: DataLineage }) {
  if (!lineage.ownership) return null;

  return (
    <>
      <OwnersRow ownership={lineage.ownership} />
      <SourcesRow sources={lineage.sources} />
    </>
  );
}
