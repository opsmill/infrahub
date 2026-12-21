import { describe, expect, test } from "vitest";

import { generatePermission } from "../../../../../tests/fake/permission";
import type { Permission } from "../model/permission";
import { getFieldDecision } from "./get-field-decision";

const permissionWithNode: Permission = {
  ...generatePermission(),
  node: {
    update: { isAllowed: false, message: "Not your node" },
    delete: { isAllowed: true },
    fields: { member_of_groups: { isAllowed: true } },
  },
};

describe("getFieldDecision", () => {
  test("uses the decision of the field when Infrahub returned one", () => {
    expect(
      getFieldDecision({ permission: permissionWithNode, fieldName: "member_of_groups" })
    ).toEqual({ isAllowed: true });
  });

  test("uses the update decision of the node for a field without its own decision", () => {
    expect(getFieldDecision({ permission: permissionWithNode, fieldName: "profiles" })).toEqual({
      isAllowed: false,
      message: "Not your node",
    });
  });

  test("uses the update decision of the kind when there are no node decisions", () => {
    expect(
      getFieldDecision({
        permission: generatePermission({ update: false }),
        fieldName: "member_of_groups",
      })
    ).toEqual({ isAllowed: false, message: "Update not allowed" });
  });
});
