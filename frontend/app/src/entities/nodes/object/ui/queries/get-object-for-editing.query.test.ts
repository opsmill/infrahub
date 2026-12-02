import { describe, expect, it } from "vitest";

import { getObjectForEditingQueryOptions } from "@/entities/nodes/object/ui/queries/get-object-for-editing.query";

import { generateNodeSchema } from "../../../../../../tests/fake/schema";

describe("getObjectForEditingQueryOptions", () => {
  it("fetches the object again every time an edit form opens", () => {
    // WHEN
    const options = getObjectForEditingQueryOptions({
      schema: generateNodeSchema(),
      objectKind: "InfraDevice",
      objectId: "device-1",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(options.staleTime).toBe(0);
  });
});
