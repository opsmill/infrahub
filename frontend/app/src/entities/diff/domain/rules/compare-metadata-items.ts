import type { MetadataItem, MetadataValue } from "../model/diff-metadata";

export interface ComparedMetadataItem extends MetadataItem {
  change: "added" | "removed" | null;
}

function getIds(value: MetadataValue) {
  if (value.state === "items") return value.items.map((item) => item.id);
  if (value.state === "unmatched-labels") return value.ids;
  return null;
}

export function compareMetadataItems(previous: MetadataValue, next: MetadataValue) {
  const before = getIds(previous);
  const after = getIds(next);
  if (!before || !after) return null;
  const previousIds = new Set(before);
  const nextIds = new Set(after);
  if (previousIds.size === nextIds.size && after.every((id) => previousIds.has(id))) return "equal";
  if (previous.state !== "items" || next.state !== "items") return null;
  const items: ComparedMetadataItem[] = next.items.map((item) => ({
    ...item,
    change: previousIds.has(item.id) ? null : "added",
  }));
  for (const item of previous.items) {
    if (!nextIds.has(item.id)) items.push({ ...item, change: "removed" });
  }
  return items;
}
