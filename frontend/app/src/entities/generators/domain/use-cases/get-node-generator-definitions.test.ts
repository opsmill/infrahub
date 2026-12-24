import { beforeEach, describe, expect, test, vi } from "vitest";

import { getGeneratorDefinitionsForNodeFromApi } from "@/entities/generators/api/get-generator-definitions-for-node-from-api";
import { GENERATOR_DEFINITION_KIND } from "@/entities/generators/domain/model/generator";
import { getTargetGroupKindCountsFromApi } from "@/entities/groups/api/get-target-group-kind-counts-from-api";

import { getNodeGeneratorDefinitions } from "./get-node-generator-definitions";

vi.mock("@/entities/generators/api/get-generator-definitions-for-node-from-api");
vi.mock("@/entities/groups/api/get-target-group-kind-counts-from-api", async (importOriginal) => ({
  ...(await importOriginal()),
  getTargetGroupKindCountsFromApi: vi.fn(),
}));

describe("getNodeGeneratorDefinitions", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  test("counts the node's kind in each target group under the generator definition kind", async () => {
    // GIVEN
    vi.mocked(getGeneratorDefinitionsForNodeFromApi).mockResolvedValue({
      edges: [
        {
          node: {
            id: "generate_config-id",
            display_label: "generate_config",
            targets: {
              node: { id: "core_router-id", display_label: "core_router", members: { count: 0 } },
            },
          },
        },
      ],
    });
    vi.mocked(getTargetGroupKindCountsFromApi).mockResolvedValue({
      data: { group0: { count: 2 } },
    } as any);

    // WHEN
    const result = await getNodeGeneratorDefinitions({
      nodeId: "router-a",
      nodeKind: "InfraDevice",
      branchName: "branch-1",
      atDate: null,
    });

    // THEN
    expect(result).toEqual([
      {
        id: "generate_config-id",
        label: "generate_config",
        groupId: "core_router-id",
        groupLabel: "core_router",
        isMember: false,
      },
    ]);
    expect(getTargetGroupKindCountsFromApi).toHaveBeenCalledWith({
      definitionKind: GENERATOR_DEFINITION_KIND,
      nodeKind: "InfraDevice",
      groupIds: ["core_router-id"],
      branchName: "branch-1",
      atDate: null,
    });
  });
});
