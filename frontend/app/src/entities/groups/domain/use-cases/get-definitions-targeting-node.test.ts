import { beforeEach, describe, expect, test, vi } from "vitest";

import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import { getDefinitionsTargetingNodeFromApi } from "@/entities/groups/api/get-definitions-targeting-node-from-api";
import { getTargetGroupKindCountsFromApi } from "@/entities/groups/api/get-target-group-kind-counts-from-api";

import {
  type GetDefinitionsTargetingNodeParams,
  getDefinitionsTargetingNode,
} from "./get-definitions-targeting-node";

vi.mock("@/entities/groups/api/get-definitions-targeting-node-from-api");
vi.mock("@/entities/groups/api/get-target-group-kind-counts-from-api", async (importOriginal) => ({
  ...(await importOriginal()),
  getTargetGroupKindCountsFromApi: vi.fn(),
}));

const checkDefinition = (name: string, group: { name: string; memberCount: number } | null) => ({
  node: {
    id: `${name}-id`,
    display_label: name,
    targets: {
      node: group
        ? {
            id: `${group.name}-id`,
            display_label: group.name,
            members: { count: group.memberCount },
          }
        : null,
    },
  },
});

const mockCheckDefinitions = (edges: ReturnType<typeof checkDefinition>[]) =>
  vi.mocked(getDefinitionsTargetingNodeFromApi).mockResolvedValue({ edges } as any);

const params: GetDefinitionsTargetingNodeParams = {
  definitionKind: CHECK_DEFINITION_KIND,
  nodeId: "router-a",
  nodeKind: "InfraDevice",
  branchName: "branch-1",
  atDate: null,
};

describe("getDefinitionsTargetingNode for check definitions", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  test("leaves out a check definition without a target group", async () => {
    // GIVEN
    mockCheckDefinitions([
      checkDefinition("check_device", { name: "core_router", memberCount: 1 }),
      checkDefinition("backbone_link_redundancy", null),
    ]);
    vi.mocked(getTargetGroupKindCountsFromApi).mockResolvedValue({
      data: { group0: { count: 4 } },
    } as any);

    // WHEN
    const result = await getDefinitionsTargetingNode(params);

    // THEN
    expect(result).toEqual([
      {
        id: "check_device-id",
        label: "check_device",
        groupId: "core_router-id",
        groupLabel: "core_router",
        isMember: true,
      },
    ]);
    expect(getDefinitionsTargetingNodeFromApi).toHaveBeenCalledWith({
      definitionKind: CHECK_DEFINITION_KIND,
      nodeId: "router-a",
      branchName: "branch-1",
      atDate: null,
    });
    expect(getTargetGroupKindCountsFromApi).toHaveBeenCalledWith({
      definitionKind: CHECK_DEFINITION_KIND,
      nodeKind: "InfraDevice",
      groupIds: ["core_router-id"],
      branchName: "branch-1",
      atDate: null,
    });
  });

  test("sends no kind count request when no check definition has a target group", async () => {
    // GIVEN
    mockCheckDefinitions([checkDefinition("backbone_link_redundancy", null)]);

    // WHEN
    const result = await getDefinitionsTargetingNode(params);

    // THEN
    expect(result).toEqual([]);
    expect(getTargetGroupKindCountsFromApi).not.toHaveBeenCalled();
  });
});
