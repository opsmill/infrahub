import type {
  MetadataListChange,
  MetadataListKind,
  MetadataValue,
} from "@/entities/diff/domain/model/diff-metadata";
import {
  type ComparedMetadataItem,
  compareMetadataItems,
} from "@/entities/diff/domain/rules/compare-metadata-items";

type EmptyState = "no-owner" | "no-sources";
export type MetadataColumn =
  | { state: "inherited" | "not-given" | EmptyState | "no-longer-copied" }
  | { state: "items"; items: ComparedMetadataItem[]; emptyState?: EmptyState }
  | Extract<MetadataValue, { state: "unmatched-labels" | "unavailable" }>;

function byLabel(a: ComparedMetadataItem, b: ComparedMetadataItem) {
  return Number(a.isDeleted) - Number(b.isDeleted) || a.label.localeCompare(b.label);
}

export function buildMetadataColumn(kind: MetadataListKind, value: MetadataValue): MetadataColumn {
  if (value.state === "unset") {
    if (kind === "owners") return { state: "inherited" };
    if (kind === "sources") return { state: "no-sources" };
    return { state: "not-given" };
  }
  if (value.state !== "items") return value;
  if (!value.items.length)
    return { state: kind === "sources" || kind === "target_sources" ? "no-sources" : "no-owner" };
  return {
    state: "items",
    items: value.items.map((item) => ({ ...item, change: null })).sort(byLabel),
  };
}

export function buildMetadataColumns({
  kind,
  previous,
  next,
}: Pick<MetadataListChange, "kind" | "previous" | "next">): {
  previous: MetadataColumn;
  next: MetadataColumn;
} {
  const before = buildMetadataColumn(kind, previous);
  const comparison = compareMetadataItems(previous, next);
  if (comparison === "equal" && kind === "owners")
    return { previous: before, next: { state: "no-longer-copied" } };
  const after = buildMetadataColumn(kind, next);
  if (!Array.isArray(comparison)) return { previous: before, next: after };
  const emptyState =
    after.state === "no-owner" || after.state === "no-sources" ? after.state : undefined;
  return {
    previous: before,
    next: { state: "items", items: comparison.sort(byLabel), emptyState },
  };
}
