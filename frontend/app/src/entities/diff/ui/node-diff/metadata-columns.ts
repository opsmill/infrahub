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

function emptyStateFor(kind: MetadataListKind): EmptyState {
  return kind === "sources" || kind === "target_sources" ? "no-sources" : "no-owner";
}

export function buildMetadataColumn(kind: MetadataListKind, value: MetadataValue): MetadataColumn {
  if (value.state === "unset") {
    if (kind === "owners") return { state: "inherited" };
    if (kind === "sources") return { state: "no-sources" };
    return { state: "not-given" };
  }
  if (value.state !== "items") return value;
  if (!value.items.length) return { state: emptyStateFor(kind) };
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
  switch (comparison.kind) {
    case "equal":
      // Only direct owners carry the template copy marker. Losing it leaves the IDs unchanged.
      return {
        previous: before,
        next: kind === "owners" ? { state: "no-longer-copied" } : buildMetadataColumn(kind, next),
      };
    case "incomparable":
      return { previous: before, next: buildMetadataColumn(kind, next) };
    case "changed": {
      const emptyState =
        next.state === "items" && next.items.length === 0 ? emptyStateFor(kind) : undefined;
      return {
        previous: before,
        next: { state: "items", items: comparison.items.sort(byLabel), emptyState },
      };
    }
  }
}
