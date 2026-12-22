import { describe, expect, it } from "vitest";

import { getLineageMetadataNodeCount } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-node-count";

import { generateNodeCore } from "../../../../../../tests/fake/node";

describe("getLineageMetadataNodeCount", () => {
  it("counts deleted owners and sources with the ones that still exist", () => {
    // GIVEN
    const nodes = { nodes: [generateNodeCore(), generateNodeCore()], deletedIds: ["deleted-1"] };

    // WHEN
    const count = getLineageMetadataNodeCount(nodes);

    // THEN
    expect(count).toBe(3);
  });
});
