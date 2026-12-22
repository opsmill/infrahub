import { describe, expect, test } from "vitest";

import type { PermissionDecisionData } from "../model/permission";
import { allowsEditInDefaultBranch } from "./allows-edit-in-default-branch";

describe("allowsEditInDefaultBranch", () => {
  test("allows editing in the default branch only for ALLOW and ALLOW_DEFAULT", () => {
    const decisions: PermissionDecisionData[] = ["ALLOW", "ALLOW_DEFAULT", "ALLOW_OTHER", "DENY"];

    expect(decisions.map(allowsEditInDefaultBranch)).toEqual([true, true, false, false]);
  });
});
