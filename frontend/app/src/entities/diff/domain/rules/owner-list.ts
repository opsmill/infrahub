import {
  DELETED_ITEM_LABELS,
  FIELD_LIST_SUFFIXES,
  type ListColumn,
  OBJECT_LIST_FIELDS,
  type OwnerItem,
  type OwnerListPlace,
  type OwnerListType,
  type OwnerListValue,
} from "@/entities/diff/domain/model/owner-list";

const LABEL_SEPARATOR = ", ";

// Null for the name of an attribute or a relationship, which never holds a double underscore.
export function ownerListPlaceOf(fieldName: string): OwnerListPlace | null {
  const objectList = Object.hasOwn(OBJECT_LIST_FIELDS, fieldName)
    ? OBJECT_LIST_FIELDS[fieldName]
    : undefined;
  if (objectList) return { on: "object", list: objectList };

  const match = FIELD_LIST_SUFFIXES.find(
    ({ suffix }) => fieldName.endsWith(suffix) && fieldName.length > suffix.length
  );
  if (!match) return null;

  return { on: "field", field: fieldName.slice(0, -match.suffix.length), list: match.list };
}

/**
 * A list is a JSON array of sorted IDs, and null is a list that is not set. A diff stored before owners became lists
 * holds a single ID.
 */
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

/**
 * When both columns hold a list, the branch column shows its items and the items it removed, each marked against the
 * default branch, because both changes happened on the branch. The diff sends the same list at both ends only when
 * the list is no longer a copy of a template.
 */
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
    ...nextColumn.items.map(
      (item): OwnerItem => ({ ...item, change: previousIds.has(item.id) ? null : "added" })
    ),
    ...removed.map((item): OwnerItem => ({ ...item, change: "removed" })),
  ];
  return { previous: previousColumn, next: { state: "items", items: itemsByLabel(items) } };
}
