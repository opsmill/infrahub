import { describe, expect, test } from "vitest";

import type { PermissionDecisionData } from "../model/permission";
import { allowsEditInOtherBranches } from "./allows-edit-in-other-branches";

describe("allowsEditInOtherBranches", () => {
  test("allows editing in other branches only for ALLOW and ALLOW_OTHER", () => {
    const decisions: PermissionDecisionData[] = ["ALLOW", "ALLOW_DEFAULT", "ALLOW_OTHER", "DENY"];

    expect(decisions.map(allowsEditInOtherBranches)).toEqual([true, false, true, false]);
  });
});
