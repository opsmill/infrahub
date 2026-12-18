import {
  type ChangedMetadataListItem,
  FIELD_METADATA_SUFFIXES,
  type MetadataListEnd,
  type MetadataListItem,
  type MetadataListPlace,
  OBJECT_METADATA_FIELDS,
} from "@/entities/diff/domain/model/metadata-list";

const LABEL_SEPARATOR = ", ";

/** Null for the name of an attribute or a relationship, which never holds a double underscore. */
export function metadataListPlaceOf(fieldName: string): MetadataListPlace | null {
  const objectList = Object.hasOwn(OBJECT_METADATA_FIELDS, fieldName)
    ? OBJECT_METADATA_FIELDS[fieldName]
    : undefined;
  if (objectList) return { on: "object", list: objectList };

  const match = FIELD_METADATA_SUFFIXES.find(
    ({ suffix }) => fieldName.endsWith(suffix) && fieldName.length > suffix.length
  );
  if (!match) return null;

  return { on: "field", field: fieldName.slice(0, -match.suffix.length), list: match.list };
}

/**
 * A list is a JSON array of sorted IDs, and its label joins one label for each ID in the same order. A diff stored
 * before owners became lists holds a single ID.
 */
export function metadataListEnd({
  value,
  label,
}: {
  value: string | null | undefined;
  label?: string | null;
}): MetadataListEnd {
  if (value === null || value === undefined || value === "NULL") return { state: "unset" };

  const parsed: unknown = value.startsWith("[") ? JSON.parse(value) : [value];
  const ids = isIdList(parsed) ? parsed : [value];
  if (ids.length === 0) return { state: "empty" };

  if (!label) return { state: "items", items: ids.map((id) => ({ id, label: null })) };

  const labels = ids.length === 1 ? [label] : label.split(LABEL_SEPARATOR);
  if (labels.length !== ids.length) return { state: "unmatched-labels", ids, labels: label };

  return { state: "items", items: ids.map((id, index) => ({ id, label: labels[index] ?? null })) };
}

function isIdList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((id) => typeof id === "string");
}

export function itemsByLabel<T extends MetadataListItem>(items: T[]): T[] {
  return [...items].sort((a, b) => {
    if (a.label === null || b.label === null)
      return Number(a.label === null) - Number(b.label === null);
    return a.label.localeCompare(b.label);
  });
}

/**
 * The branch end of a list that is a list at both ends: its items and the items it removed, each marked against the
 * other end, because both changes happened on the branch.
 */
export function branchListItems({
  previous,
  next,
}: {
  previous: MetadataListItem[];
  next: MetadataListItem[];
}): ChangedMetadataListItem[] {
  const previousIds = new Set(previous.map(({ id }) => id));
  const nextIds = new Set(next.map(({ id }) => id));

  const kept = next.map(
    (item): ChangedMetadataListItem => ({
      ...item,
      change: previousIds.has(item.id) ? null : "added",
    })
  );
  const removed = previous
    .filter(({ id }) => !nextIds.has(id))
    .map((item): ChangedMetadataListItem => ({ ...item, change: "removed" }));

  return itemsByLabel([...kept, ...removed]);
}

/** An update that keeps the same items changes what the list does not show: it is no longer a copy of a template. */
export function hasSameItems({
  previous,
  next,
}: {
  previous: MetadataListEnd;
  next: MetadataListEnd;
}): boolean {
  if (previous.state !== "items" || next.state !== "items") return false;
  if (previous.items.length !== next.items.length) return false;

  const previousIds = new Set(previous.items.map(({ id }) => id));
  return next.items.every(({ id }) => previousIds.has(id));
}
