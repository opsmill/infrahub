import { describe, expect, test } from "vitest";

import { generateNodeAttributeWithMetadata } from "../../../../../tests/fake/node";
import { generateAttributeSchema } from "../../../../../tests/fake/schema";
import type { PermissionDecisionData } from "../model/permission";
import { canEditField } from "./can-edit-field";

describe("canEditField", () => {
  const editableField = generateAttributeSchema({ read_only: false });
  const readOnlyField = generateAttributeSchema({ read_only: true });

  test.each(["MERGING", "MERGE_FAILED"] as const)(
    "blocks field writes while the branch is %s",
    (branchStatus) => {
      expect(
        canEditField({
          fieldSchema: editableField,
          fieldData: generateNodeAttributeWithMetadata({ permissions: { edit: "ALLOW" } }),
          isDefaultBranch: false,
          branchStatus,
        })
      ).toBe(false);
    }
  );
  test("never lets the user edit a field that is read only in the schema", () => {
    const fieldData = generateNodeAttributeWithMetadata({ permissions: { edit: "ALLOW" } });

    expect(canEditField({ fieldSchema: readOnlyField, fieldData, isDefaultBranch: true })).toBe(
      false
    );
  });

  test("lets the user edit a field Infrahub sent no permissions for", () => {
    const fieldData = generateNodeAttributeWithMetadata({ permissions: null });

    expect(canEditField({ fieldSchema: editableField, fieldData, isDefaultBranch: true })).toBe(
      true
    );
  });

  test("lets the user fill a field of an object that does not exist yet", () => {
    expect(
      canEditField({ fieldSchema: editableField, fieldData: undefined, isDefaultBranch: true })
    ).toBe(true);
  });

  test.each<[PermissionDecisionData, boolean, boolean]>([
    ["ALLOW", true, true],
    ["ALLOW", false, true],
    ["ALLOW_DEFAULT", true, true],
    ["ALLOW_DEFAULT", false, false],
    ["ALLOW_OTHER", true, false],
    ["ALLOW_OTHER", false, true],
    ["DENY", true, false],
    ["DENY", false, false],
  ])(
    "follows %s for the current branch (default branch: %s)",
    (decision, isDefaultBranch, expected) => {
      const fieldData = generateNodeAttributeWithMetadata({ permissions: { edit: decision } });

      expect(canEditField({ fieldSchema: editableField, fieldData, isDefaultBranch })).toBe(
        expected
      );
    }
  );
});
