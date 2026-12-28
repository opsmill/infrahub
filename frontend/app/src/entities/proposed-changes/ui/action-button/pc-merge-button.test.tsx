import { afterEach, describe, expect, test, vi } from "vitest";

import { queryClient } from "@/shared/api/rest/client";

import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { MergeButton } from "@/entities/proposed-changes/ui/action-button/pc-merge-button";
import {
  PcActionsContext,
  type PcActionsContextType,
} from "@/entities/proposed-changes/ui/pc-actions-permissions-context";

import { render } from "../../../../../tests/components/render";

vi.mock("@/entities/nodes/object/domain/use-cases/update-object");

vi.mock("@/entities/proposed-changes/ui/hooks/use-proposed-change", () => ({
  useProposedChange: () => ({ id: "pc-1", source_branch: { value: "feature-1" } }),
}));

const unavailableAction = { action: "", available: false, unavailability_reason: null };

const actions: PcActionsContextType = {
  approve: unavailableAction,
  cancelApprove: unavailableAction,
  close: unavailableAction,
  merge: { action: "merge", available: true, unavailability_reason: null },
  reject: unavailableAction,
  cancelReject: unavailableAction,
  setDraft: unavailableAction,
  unsetDraft: unavailableAction,
};

const CACHED_QUERY_KEYS = [
  ["branches"],
  ["schema", "hash", { branchName: "main", atDate: null }],
  ["objects", "main", null, "InfraDevice"],
  ["diff-tree", "feature-1", undefined, "pc-1"],
];

afterEach(() => {
  vi.restoreAllMocks();
  queryClient.clear();
});

describe("MergeButton", () => {
  test("marks every cached query stale once the proposed change is merged", async () => {
    // GIVEN
    vi.mocked(updateObject).mockResolvedValue({ id: "pc-1" } as Awaited<
      ReturnType<typeof updateObject>
    >);
    for (const queryKey of CACHED_QUERY_KEYS) {
      queryClient.setQueryData(queryKey, "cached");
    }
    const component = await render(
      <PcActionsContext value={actions}>
        <MergeButton onOpenMenu={() => {}} />
      </PcActionsContext>
    );

    // WHEN
    await component.getByRole("button", { name: "Merge", exact: true }).click();

    // THEN
    await expect.element(component.getByText("Proposed change merged!")).toBeVisible();
    expect(
      CACHED_QUERY_KEYS.filter((queryKey) => queryClient.getQueryState(queryKey)?.isInvalidated)
    ).toEqual(CACHED_QUERY_KEYS);
  });
});
