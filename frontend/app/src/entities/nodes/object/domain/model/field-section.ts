import type { SectionSchema } from "@/entities/schema/domain/model/schema";

export type FieldSection<T> = {
  section: SectionSchema;
  items: T[];
};
