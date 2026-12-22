import { beforeEach, describe, expect, test, vi } from "vitest";

import { getCheckDefinitionsTargetingNodeFromApi } from "@/entities/checks/api/get-check-definitions-targeting-node-from-api";
import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import { getTargetGroupKindCountsFromApi } from "@/entities/groups/api/get-target-group-kind-counts-from-api";

import {
  type GetNodeCheckDefinitionsParams,
  getNodeCheckDefinitions,
} from "./get-node-check-definitions";

vi.mock("@/entities/checks/api/get-check-definitions-targeting-node-from-api");
vi.mock("@/entities/groups/api/get-target-group-kind-counts-from-api", async (importOriginal) => ({
  ...(await importOriginal()),
  getTargetGroupKindCountsFromApi: vi.fn(),
}));

type CheckDefinitionEdge = Awaited<
  ReturnType<typeof getCheckDefinitionsTargetingNodeFromApi>
>["edges"][number];

const checkDefinition = (
  name: string,
  group: { name: string; memberCount: number } | null
): CheckDefinitionEdge => ({
  node: {
    __typename: CHECK_DEFINITION_KIND,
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

const mockCheckDefinitions = (edges: CheckDefinitionEdge[]) =>
  vi.mocked(getCheckDefinitionsTargetingNodeFromApi).mockResolvedValue({ edges });

const params: GetNodeCheckDefinitionsParams = {
  nodeId: "router-a",
  nodeKind: "InfraDevice",
  branchName: "branch-1",
  atDate: null,
};

describe("getNodeCheckDefinitions", () => {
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
    const result = await getNodeCheckDefinitions(params);

    // THEN
    expect(result).toEqual([
      {
        id: "check_device-id",
        kind: CHECK_DEFINITION_KIND,
        label: "check_device",
        groupId: "core_router-id",
        groupLabel: "core_router",
        isMember: true,
      },
    ]);
    expect(getCheckDefinitionsTargetingNodeFromApi).toHaveBeenCalledWith({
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
    const result = await getNodeCheckDefinitions(params);

    // THEN
    expect(result).toEqual([]);
    expect(getTargetGroupKindCountsFromApi).not.toHaveBeenCalled();
  });
});
