import { Row } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import type { ComparedMetadataItem } from "@/entities/diff/domain/rules/compare-metadata-items";

import type { MetadataColumn } from "./metadata-columns";

interface MetadataListColumnProps {
  column: MetadataColumn;
}

export function MetadataListColumn({ column }: MetadataListColumnProps) {
  switch (column.state) {
    case "inherited":
      return <span className="text-foreground-muted">Inherited</span>;
    case "no-owner":
      return <span>No owner</span>;
    case "no-sources":
      return <span className="text-foreground-muted">No sources</span>;
    case "not-given":
      return <span>-</span>;
    case "unavailable":
      return <span>{column.label || "Metadata unavailable. Refresh the diff."}</span>;
    case "unmatched-labels":
      return <span>{column.labels}</span>;
    case "no-longer-copied":
      return <span>Same owners, no longer copied from the template</span>;
    case "items":
      return (
        <Row className="min-w-0 flex-wrap gap-1 py-0.5">
          {column.emptyState && <MetadataListColumn column={{ state: column.emptyState }} />}
          {column.items.map((item) => (
            <MetadataTag key={item.id} item={item} />
          ))}
        </Row>
      );
  }
}

interface MetadataTagProps {
  item: ComparedMetadataItem;
}

function MetadataTag({ item }: MetadataTagProps) {
  switch (item.change) {
    case "added":
      return (
        <Badge variant="green" className="min-w-0 font-medium">
          <span className="truncate">{item.label}</span>
          <span className="sr-only">(added)</span>
        </Badge>
      );
    case "removed":
      return (
        <Badge variant="red" className="min-w-0 font-normal line-through">
          <span className="truncate">{item.label}</span>
          <span className="sr-only">(removed)</span>
        </Badge>
      );
    case null:
      return (
        <Badge
          variant="white"
          className={classNames("min-w-0 font-normal", item.isDeleted && "text-foreground-muted")}
        >
          <span className="truncate">{item.label}</span>
        </Badge>
      );
  }
}
