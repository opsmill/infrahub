import type { DynamicFieldProps } from "../../src/shared/components/form/type";
import { generateRelationshipSchema } from "./schema";

const RELATIONSHIP_FIELD_TYPES = ["relationship", "relationship-add", "relationship-remove"];

export const buildFormField = (override?: Partial<DynamicFieldProps>): DynamicFieldProps => {
  const isRelationship = RELATIONSHIP_FIELD_TYPES.includes(override?.type ?? "");

  return {
    name: "field1",
    label: "Field 1",
    defaultValue: null,
    disabled: false,
    type: "Text",
    rules: {
      required: true,
    },
    unique: true,
    ...(isRelationship && { relationship: generateRelationshipSchema({ cardinality: "one" }) }),
    ...override,
  } as DynamicFieldProps;
};
