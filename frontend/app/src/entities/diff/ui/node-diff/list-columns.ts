import {
  DELETED_ITEM_LABELS,
  type OwnerItem,
  type OwnerListType,
  type OwnerListValue,
} from "@/entities/diff/domain/model/owner-list";

// What one column of a list row shows.
export type ListColumn =
  | { state: "inherited" }
  | { state: "no-owner" }
  | { state: "no-sources" }
  | { state: "not-given" }
  | { state: "items"; items: OwnerItem[] }
  // The diff gives labels that cannot be matched to the items, such as a label that holds the separator.
  | { state: "unmatched-labels"; labels: string }
  // An update that keeps the same items changes what the list does not show: it is no longer a copy of a template.
  | { state: "no-longer-copied"; list: OwnerListType };

const LABEL_SEPARATOR = ", ";

// A diff stored before owners became lists holds a single ID instead of a JSON array.
function listIds(value: OwnerListValue["value"]): string[] | null {
  if (value === null || value === undefined || value === "NULL") return null;
  if (!value.startsWith("[")) return [value];

  const parsed: unknown = JSON.parse(value);
  return isIdList(parsed) ? parsed : [value];
}

function hasSameIds({
  previous,
  next,
}: {
  previous: string[] | null;
  next: string[] | null;
}): boolean {
  if (previous === null || next === null || previous.length !== next.length) return false;

  const previousIds = new Set(previous);
  return next.every((id) => previousIds.has(id));
}

function isIdList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((id) => typeof id === "string");
}

// The label of a list joins one label for each ID, in the order of the IDs; null when they cannot be matched.
function itemLabels({ ids, label }: { ids: string[]; label: string }): string[] | null {
  if (ids.length === 1) return [label];

  const labels = label.split(LABEL_SEPARATOR);
  return labels.length === ids.length ? labels : null;
}

function ownerItem({
  list,
  id,
  label,
}: {
  list: OwnerListType;
  id: string;
  label: string | null;
}): OwnerItem {
  const deletedLabel = DELETED_ITEM_LABELS[list];
  return {
    id,
    label: label ?? deletedLabel,
    isDeleted: label === null || label === deletedLabel,
    change: null,
  };
}

function itemsByLabel(items: OwnerItem[]): OwnerItem[] {
  return [...items].sort((a, b) => {
    if (a.isDeleted !== b.isDeleted) return a.isDeleted ? 1 : -1;
    return a.label.localeCompare(b.label);
  });
}

function unsetColumn(list: OwnerListType): ListColumn {
  switch (list) {
    case "owners":
      return { state: "inherited" };
    case "sources":
      return { state: "no-sources" };
    case "given_owners":
      return { state: "not-given" };
  }
}

function emptyColumn(list: OwnerListType): ListColumn {
  if (list === "sources") return { state: "no-sources" };
  return { state: "no-owner" };
}

export function listColumn({
  list,
  value,
  label,
}: OwnerListValue & { list: OwnerListType }): ListColumn {
  const ids = listIds(value);
  if (ids === null) return unsetColumn(list);
  if (ids.length === 0) return emptyColumn(list);

  if (!label) {
    return {
      state: "items",
      items: itemsByLabel(ids.map((id) => ownerItem({ list, id, label: null }))),
    };
  }

  const labels = itemLabels({ ids, label });
  if (!labels) return { state: "unmatched-labels", labels: label };

  return {
    state: "items",
    items: itemsByLabel(
      ids.map((id, index) => ownerItem({ list, id, label: labels[index] ?? null }))
    ),
  };
}

// The branch column also shows the items it removed, because the branch removed them, not the default branch.
export function listColumns({
  list,
  previous,
  next,
}: {
  list: OwnerListType;
  previous: OwnerListValue;
  next: OwnerListValue;
}): { previous: ListColumn; next: ListColumn } {
  const previousColumn = listColumn({ list, ...previous });
  const previousValueIds = listIds(previous.value);
  const nextValueIds = listIds(next.value);
  if (hasSameIds({ previous: previousValueIds, next: nextValueIds })) {
    return { previous: previousColumn, next: { state: "no-longer-copied", list } };
  }

  const nextColumn = listColumn({ list, ...next });
  if (previousColumn.state !== "items" || nextColumn.state !== "items") {
    return { previous: previousColumn, next: nextColumn };
  }

  const previousIds = new Set(previousColumn.items.map(({ id }) => id));
  const nextIds = new Set(nextColumn.items.map(({ id }) => id));
  const removed = previousColumn.items.filter(({ id }) => !nextIds.has(id));
  const items = [
    ...nextColumn.items.map((item): OwnerItem => {
      const isAdded = !previousIds.has(item.id);
      if (isAdded) return { ...item, change: "added" };
      return item;
    }),
    ...removed.map((item): OwnerItem => ({ ...item, change: "removed" })),
  ];
  return { previous: previousColumn, next: { state: "items", items: itemsByLabel(items) } };
}
