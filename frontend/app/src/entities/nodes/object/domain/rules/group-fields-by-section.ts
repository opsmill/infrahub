import type { FieldSection } from "@/entities/nodes/object/domain/model/field-section";
import type { SectionSchema } from "@/entities/schema/domain/model/schema";
import { DETAILS_SECTION_NAME } from "@/entities/schema/domain/model/section";

function compareSections(a: SectionSchema, b: SectionSchema): number {
  const weightA = a.order_weight ?? Number.POSITIVE_INFINITY;
  const weightB = b.order_weight ?? Number.POSITIVE_INFINITY;

  if (weightA !== weightB) return weightA < weightB ? -1 : 1;

  // Details comes first among equal weights because no declaration order places it.
  return Number(b.name === DETAILS_SECTION_NAME) - Number(a.name === DETAILS_SECTION_NAME);
}

/**
 * Group items into the sections of a schema, ordered by `order_weight`, and drop the sections left without an item.
 *
 * An item whose section is not one of `sections` goes to Details. Returns no group when `sections` has no Details.
 */
export function groupFieldsBySection<T>(
  sections: SectionSchema[] | null | undefined,
  items: T[],
  getSectionName: (item: T) => string | null | undefined
): FieldSection<T>[] {
  const orderedSections = [...(sections ?? [])].sort(compareSections);
  const sectionNames = new Set(orderedSections.map((section) => section.name));
  if (!sectionNames.has(DETAILS_SECTION_NAME)) return [];

  const itemsBySection = new Map<string, T[]>();
  for (const item of items) {
    const requestedName = getSectionName(item);
    const sectionName =
      requestedName && sectionNames.has(requestedName) ? requestedName : DETAILS_SECTION_NAME;
    const sectionItems = itemsBySection.get(sectionName);
    if (sectionItems) sectionItems.push(item);
    else itemsBySection.set(sectionName, [item]);
  }

  return orderedSections.flatMap((section) => {
    const sectionItems = itemsBySection.get(section.name);
    return sectionItems ? [{ section, items: sectionItems }] : [];
  });
}
