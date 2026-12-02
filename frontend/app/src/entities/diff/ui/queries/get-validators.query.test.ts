import { describe, expect, it } from "vitest";

import { getValidatorsQueryOptions } from "@/entities/diff/ui/queries/get-validators.query";

describe("getValidatorsQueryOptions", () => {
  it("fetches the checks again every time the list is opened", () => {
    // WHEN
    const options = getValidatorsQueryOptions({ proposedChangeId: "pc-1" });

    // THEN
    expect(options.staleTime).toBe(0);
  });
});
