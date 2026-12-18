import { Row } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import type { OwnerItem } from "@/entities/diff/domain/model/owner-list";
import type { ListColumn } from "@/entities/diff/ui/node-diff/list-columns";

const NO_LONGER_COPIED_TEXTS = {
  owners: "Same owners, no longer copied from the template",
  sources: "Same sources, no longer copied from the template",
  given_owners: "Same owners, no longer copied from the template",
};

interface OwnerListColumnProps {
  column: ListColumn;
}

export function OwnerListColumn({ column }: OwnerListColumnProps) {
  switch (column.state) {
    case "inherited":
      return <span className="text-foreground-muted">Inherited</span>;
    case "no-owner":
      return <span>No owner</span>;
    case "no-sources":
      return <span className="text-foreground-muted">No sources</span>;
    case "not-given":
      return <span>-</span>;
    case "unmatched-labels":
      return <span>{column.labels}</span>;
    case "no-longer-copied":
      return <span>{NO_LONGER_COPIED_TEXTS[column.list]}</span>;
    case "items":
      return (
        <Row className="min-w-0 flex-wrap gap-1 py-0.5">
          {column.items.map((item) => (
            <OwnerTag key={item.id} item={item} />
          ))}
        </Row>
      );
  }
}

interface OwnerTagProps {
  item: OwnerItem;
}

function OwnerTag({ item }: OwnerTagProps) {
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
