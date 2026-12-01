import { describe, expect, it } from "vitest";

import { generateBranch } from "../../../../tests/fake/branch";
import { branchesToSelectOptions } from "./branches-to-select-options";

describe("branchesToSelectOptions", () => {
  it("lists the default branch first when it is not named main", () => {
    // GIVEN
    const branches = [
      generateBranch({ id: "branch-alpha", name: "alpha" }),
      generateBranch({ id: "branch-primary", name: "primary", is_default: true }),
      generateBranch({ id: "branch-beta", name: "beta" }),
    ];

    // WHEN
    const result = branchesToSelectOptions(branches);

    // THEN
    expect(result.map((option) => option.name)).toEqual(["primary", "alpha", "beta"]);
  });

  it("sorts a non-default branch named main among the other non-default branches", () => {
    // GIVEN
    const branches = [
      generateBranch({ id: "branch-main", name: "main" }),
      generateBranch({ id: "branch-alpha", name: "alpha" }),
      generateBranch({ id: "branch-primary", name: "primary", is_default: true }),
    ];

    // WHEN
    const result = branchesToSelectOptions(branches);

    // THEN
    expect(result.map((option) => option.name)).toEqual(["primary", "alpha", "main"]);
  });
});
