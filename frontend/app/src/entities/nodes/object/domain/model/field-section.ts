import type { SectionSchema } from "@/entities/schema/domain/model/schema";

export const DETAILS_SECTION = {
  name: "details",
  label: "Details",
  collapsible: false,
  collapsed: false,
} as const;

export const DETAILS_SECTION_ORDER_WEIGHT = 0;

export type FieldSection<T> = {
  section: Pick<SectionSchema, "name" | "label" | "collapsible" | "collapsed"> &
    Partial<Pick<SectionSchema, "description" | "order_weight">>;
  items: T[];
};
