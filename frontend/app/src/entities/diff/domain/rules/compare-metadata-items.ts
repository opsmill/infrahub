import type { MetadataItem, MetadataValue } from "../model/diff-metadata";

export interface ComparedMetadataItem extends MetadataItem {
  change: "added" | "removed" | null;
}

type MetadataComparison =
  | { kind: "equal" }
  | { kind: "changed"; items: ComparedMetadataItem[] }
  | { kind: "incomparable" };

function getIds(value: MetadataValue) {
  if (value.state === "items") return value.items.map((item) => item.id);
  if (value.state === "unmatched-labels") return value.ids;
  return null;
}

export function compareMetadataItems(
  previous: MetadataValue,
  next: MetadataValue
): MetadataComparison {
  const before = getIds(previous);
  const after = getIds(next);
  if (!before || !after) return { kind: "incomparable" };
  const previousIds = new Set(before);
  const nextIds = new Set(after);
  if (previousIds.size === nextIds.size && after.every((id) => previousIds.has(id)))
    return { kind: "equal" };
  if (previous.state !== "items" || next.state !== "items") return { kind: "incomparable" };
  const items: ComparedMetadataItem[] = next.items.map((item) => ({
    ...item,
    change: previousIds.has(item.id) ? null : "added",
  }));
  for (const item of previous.items) {
    if (!nextIds.has(item.id)) items.push({ ...item, change: "removed" });
  }
  return { kind: "changed", items };
}
