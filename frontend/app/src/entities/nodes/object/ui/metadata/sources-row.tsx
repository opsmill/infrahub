import { pluralize } from "@/shared/utils/string";

import type { MetadataNodes } from "@/entities/nodes/object/domain/model/ownership";
import {
  MetadataRow,
  MetadataRowPanel,
  MetadataRowTrigger,
  MetadataRowValue,
} from "@/entities/nodes/object/ui/metadata/metadata-list";
import {
  MetadataNodeLink,
  MetadataNodeLinks,
} from "@/entities/nodes/object/ui/metadata/metadata-node-link";

export function SourcesRow({ sources }: { sources: MetadataNodes }) {
  const count = sources.nodes.length + sources.deletedCount;
  const [source] = sources.nodes;

  if (count === 0) {
    return (
      <MetadataRow label="Source">
        <MetadataRowValue>-</MetadataRowValue>
      </MetadataRow>
    );
  }

  if (count === 1 && source) {
    return (
      <MetadataRow label="Source">
        <MetadataRowValue>
          <MetadataNodeLink node={source} />
        </MetadataRowValue>
      </MetadataRow>
    );
  }

  if (count === 1) {
    return (
      <MetadataRow label="Source">
        <MetadataRowValue>
          <span className="text-foreground-muted">Deleted source</span>
        </MetadataRowValue>
      </MetadataRow>
    );
  }

  return (
    <MetadataRow label="Sources">
      <MetadataRowTrigger>{pluralize(count, "source")}</MetadataRowTrigger>
      <MetadataRowPanel>
        <MetadataNodeLinks nodes={sources} deletedLabel="deleted source" />
      </MetadataRowPanel>
    </MetadataRow>
  );
}
