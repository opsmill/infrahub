import type {
  DiffLineageMetadataChange,
  DiffLineageMetadataValue,
  LineageMetadataProperty,
} from "@/entities/diff/domain/model/diff-lineage-metadata";
import {
  type ComparedLineageMetadataItem,
  compareLineageMetadataItems,
} from "@/entities/diff/domain/rules/compare-lineage-metadata-items";

type EmptyState = "no-owner" | "no-sources";
export type DiffLineageMetadataColumn =
  | { state: "inherited" | "not-given" | EmptyState | "no-longer-copied" }
  | { state: "items"; items: ComparedLineageMetadataItem[]; emptyState?: EmptyState }
  | Extract<DiffLineageMetadataValue, { state: "unmatched-labels" | "unavailable" }>;

function byLabel(a: ComparedLineageMetadataItem, b: ComparedLineageMetadataItem) {
  return Number(a.isDeleted) - Number(b.isDeleted) || a.label.localeCompare(b.label);
}

function emptyStateFor(lineageMetadataProperty: LineageMetadataProperty): EmptyState {
  return lineageMetadataProperty === "sources" || lineageMetadataProperty === "target_sources"
    ? "no-sources"
    : "no-owner";
}

export function buildLineageMetadataColumn(
  lineageMetadataProperty: LineageMetadataProperty,
  value: DiffLineageMetadataValue
): DiffLineageMetadataColumn {
  if (value.state === "unset") {
    if (lineageMetadataProperty === "owners") return { state: "inherited" };
    if (lineageMetadataProperty === "sources") return { state: "no-sources" };
    return { state: "not-given" };
  }
  if (value.state !== "items") return value;
  if (!value.items.length) return { state: emptyStateFor(lineageMetadataProperty) };
  return {
    state: "items",
    items: value.items.map((item) => ({ ...item, change: null })).sort(byLabel),
  };
}

export function buildLineageMetadataColumns({
  lineageMetadataProperty,
  previous,
  next,
}: Pick<DiffLineageMetadataChange, "lineageMetadataProperty" | "previous" | "next">): {
  previous: DiffLineageMetadataColumn;
  next: DiffLineageMetadataColumn;
} {
  const before = buildLineageMetadataColumn(lineageMetadataProperty, previous);
  const comparison = compareLineageMetadataItems(previous, next);
  switch (comparison.kind) {
    case "equal":
      // Only direct owners carry the template copy marker. Losing it leaves the IDs unchanged.
      return {
        previous: before,
        next:
          lineageMetadataProperty === "owners"
            ? { state: "no-longer-copied" }
            : buildLineageMetadataColumn(lineageMetadataProperty, next),
      };
    case "incomparable":
      return { previous: before, next: buildLineageMetadataColumn(lineageMetadataProperty, next) };
    case "changed": {
      const emptyState =
        next.state === "items" && next.items.length === 0
          ? emptyStateFor(lineageMetadataProperty)
          : undefined;
      return {
        previous: before,
        next: { state: "items", items: comparison.items.sort(byLabel), emptyState },
      };
    }
  }
}
