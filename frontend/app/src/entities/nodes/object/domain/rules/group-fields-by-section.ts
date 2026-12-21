import {
  DETAILS_SECTION,
  DETAILS_SECTION_ORDER_WEIGHT,
  type FieldSection,
} from "@/entities/nodes/object/domain/model/field-section";
import type { SectionSchema } from "@/entities/schema/domain/model/schema";

function orderSections(sections: SectionSchema[]): SectionSchema[] {
  const weightOf = (section: SectionSchema) => section.order_weight ?? Number.MAX_SAFE_INTEGER;

  return [...sections].sort((a, b) => weightOf(a) - weightOf(b));
}

function isAboveDetails(section: SectionSchema): boolean {
  return section.order_weight != null && section.order_weight < DETAILS_SECTION_ORDER_WEIGHT;
}

export function groupFieldsBySection<T>(
  sections: SectionSchema[] | null | undefined,
  items: T[],
  getSection: (item: T) => string | null | undefined
): FieldSection<T>[] {
  const declaredSections = orderSections(
    (sections ?? []).filter((section) => section.name !== DETAILS_SECTION.name)
  );
  const itemsBySection = new Map<string, T[]>();
  const declaredNames = new Set(declaredSections.map((section) => section.name));
  const detailsItems: T[] = [];

  for (const item of items) {
    const sectionName = getSection(item);

    if (sectionName && declaredNames.has(sectionName)) {
      const sectionItems = itemsBySection.get(sectionName) ?? [];
      sectionItems.push(item);
      itemsBySection.set(sectionName, sectionItems);
    } else {
      detailsItems.push(item);
    }
  }

  const toSection = (section: SectionSchema): FieldSection<T> => ({
    section,
    items: itemsBySection.get(section.name) ?? [],
  });

  const grouped: FieldSection<T>[] = [
    ...declaredSections.filter(isAboveDetails).map(toSection),
    { section: DETAILS_SECTION, items: detailsItems },
    ...declaredSections.filter((section) => !isAboveDetails(section)).map(toSection),
  ];

  return grouped.filter((group) => group.items.length > 0);
}
