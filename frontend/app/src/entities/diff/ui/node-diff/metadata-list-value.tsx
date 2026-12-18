import { Row } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import {
  type ChangedMetadataListItem,
  DELETED_ITEM_LABELS,
  type MetadataListEnd,
  type MetadataListType,
} from "@/entities/diff/domain/model/metadata-list";
import { itemsByLabel } from "@/entities/diff/domain/rules/metadata-list";

interface MetadataListValueProps {
  end: MetadataListEnd;
  list: MetadataListType;
  changedItems?: ChangedMetadataListItem[];
}

export function MetadataListValue({ end, list, changedItems }: MetadataListValueProps) {
  switch (end.state) {
    case "unset": {
      return <UnsetList list={list} />;
    }
    case "empty": {
      if (list === "sources") return <span className="text-foreground-muted">No sources</span>;
      return <span>No owner</span>;
    }
    case "unmatched-labels": {
      return <span>{end.labels}</span>;
    }
    case "items": {
      const items =
        changedItems ?? itemsByLabel(end.items).map((item) => ({ ...item, change: null }));
      return (
        <Row className="min-w-0 flex-wrap gap-1 py-0.5">
          {items.map((item) => (
            <MetadataItemTag key={item.id} item={item} list={list} />
          ))}
        </Row>
      );
    }
  }
}

interface UnsetListProps {
  list: MetadataListType;
}

function UnsetList({ list }: UnsetListProps) {
  switch (list) {
    case "owners": {
      return <span className="text-foreground-muted">Inherited</span>;
    }
    case "sources": {
      return <span className="text-foreground-muted">No sources</span>;
    }
    case "given_owners": {
      return <span>-</span>;
    }
  }
}

interface MetadataItemTagProps {
  item: ChangedMetadataListItem;
  list: MetadataListType;
}

function MetadataItemTag({ item, list }: MetadataItemTagProps) {
  const deletedLabel = DELETED_ITEM_LABELS[list];
  const label = item.label ?? deletedLabel;
  const isDeleted = label === deletedLabel;

  switch (item.change) {
    case "added": {
      return (
        <Badge variant="green" className="min-w-0 font-medium">
          <span className="truncate">{label}</span>
          <span className="sr-only">(added)</span>
        </Badge>
      );
    }
    case "removed": {
      return (
        <Badge variant="red" className="min-w-0 font-normal line-through">
          <span className="truncate">{label}</span>
          <span className="sr-only">(removed)</span>
        </Badge>
      );
    }
    case null: {
      return (
        <Badge
          variant="white"
          className={classNames("min-w-0 font-normal", isDeleted && "text-foreground-muted")}
        >
          <span className="truncate">{label}</span>
        </Badge>
      );
    }
  }
}
