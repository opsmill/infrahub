import type {
  DiffLineageMetadataItem,
  DiffLineageMetadataValue,
} from "../model/diff-lineage-metadata";

export interface ComparedLineageMetadataItem extends DiffLineageMetadataItem {
  change: "added" | "removed" | null;
}

type LineageMetadataComparison =
  | { kind: "equal" }
  | { kind: "changed"; items: ComparedLineageMetadataItem[] }
  | { kind: "incomparable" };

function getIds(value: DiffLineageMetadataValue) {
  if (value.state === "items") return value.items.map((item) => item.id);
  if (value.state === "unmatched-labels") return value.ids;
  return null;
}

export function compareLineageMetadataItems(
  previous: DiffLineageMetadataValue,
  next: DiffLineageMetadataValue
): LineageMetadataComparison {
  const before = getIds(previous);
  const after = getIds(next);
  if (!before || !after) return { kind: "incomparable" };
  const previousIds = new Set(before);
  const nextIds = new Set(after);
  if (previousIds.size === nextIds.size && after.every((id) => previousIds.has(id)))
    return { kind: "equal" };
  if (previous.state !== "items" || next.state !== "items") return { kind: "incomparable" };
  const items: ComparedLineageMetadataItem[] = next.items.map((item) => ({
    ...item,
    change: previousIds.has(item.id) ? null : "added",
  }));
  for (const item of previous.items) {
    if (!nextIds.has(item.id)) items.push({ ...item, change: "removed" });
  }
  return { kind: "changed", items };
}
