import { describe, expect, it } from "vitest";

import { DEFAULT_FORM_FIELD_VALUE } from "@/shared/components/form/constants";
import { getFormFieldFromRelationship } from "@/shared/components/form/utils/getFormFieldFromRelationship";

import { generateFieldMetadata } from "../../../../../tests/fake/node";
import { generateNodeSchema, generateRelationshipSchema } from "../../../../../tests/fake/schema";

describe("getFormFieldFromRelationship", () => {
  const schema = generateNodeSchema();

  it("returns no fields that are read only", () => {
    // GIVEN
    const relationshipSchema = generateRelationshipSchema({ read_only: true });

    // WHEN
    const fields = getFormFieldFromRelationship({
      relationshipSchema,
      objectData: undefined,
      objectTemplate: undefined,
      isDefaultBranch: true,
      isFilterForm: false,
      schema,
      parentSchema: null,
      parentData: undefined,
      isBulkUpdate: false,
    });

    // THEN
    expect(fields).toMatchObject({
      defaultValue: DEFAULT_FORM_FIELD_VALUE,
      description: undefined,
      disabled: true,
      label: "Relationship test",
      name: "test_relationship",
      parent: undefined,
      relationship: relationshipSchema,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it.each([
    { decision: "DENY", isDefaultBranch: true, disabled: true },
    { decision: "ALLOW_OTHER", isDefaultBranch: true, disabled: true },
    { decision: "ALLOW_OTHER", isDefaultBranch: false, disabled: false },
    { decision: "ALLOW_DEFAULT", isDefaultBranch: false, disabled: true },
  ] as const)(
    "disables the field when $decision refuses the edit (default branch: $isDefaultBranch)",
    ({ decision, isDefaultBranch, disabled }) => {
      // GIVEN
      const relationshipSchema = generateRelationshipSchema({ name: "site", cardinality: "one" });
      const objectData = {
        site: {
          node: null,
          properties: { updated_at: null, source: null, owner: null },
          ...generateFieldMetadata({ permissions: { edit: decision } }),
        },
      };

      // WHEN
      const field = getFormFieldFromRelationship({
        relationshipSchema,
        objectData,
        objectTemplate: undefined,
        isFilterForm: false,
        isDefaultBranch,
        schema,
        parentSchema: null,
        parentData: undefined,
        isBulkUpdate: false,
      });

      // THEN
      expect(field.disabled).toBe(disabled);
    }
  );
});
