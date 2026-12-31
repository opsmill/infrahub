import type { FieldSchema } from "@/entities/schema/domain/model/schema";

/**
 * Orders the fields the way a table with a fixed column order shows them: the named fields first,
 * in the given order, then the other fields in their original order.
 */
export const orderExportFields = (
  fields: FieldSchema[],
  columnOrder: ReadonlyArray<string>
): FieldSchema[] => {
  const namedFields = columnOrder.flatMap((name) => fields.filter((field) => field.name === name));
  const otherFields = fields.filter((field) => !columnOrder.includes(field.name));

  return [...namedFields, ...otherFields];
};
