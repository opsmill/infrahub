import { Provider } from "jotai";
import type React from "react";
import { afterEach, describe, expect, test } from "vitest";
import { renderHook } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { branchesState } from "@/entities/branches/stores";
import { useBranchExists } from "@/entities/branches/ui/hooks/use-branch-exists";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";

import { generateBranch } from "../../../../../tests/fake/branch";

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <Provider store={store}>{children}</Provider>
);

describe("useBranchExists", () => {
  afterEach(() => {
    store.set(branchesState, []);
    store.set(deletingBranchIdsState, []);
  });

  test.each([
    { state: "is listed", deletingIds: [], expected: true },
    { state: "is being deleted", deletingIds: ["id-1"], expected: false },
  ])("returns $expected when the branch $state", async ({ deletingIds, expected }) => {
    // GIVEN
    store.set(branchesState, [generateBranch({ id: "id-1", name: "feature-1" })]);
    store.set(deletingBranchIdsState, deletingIds);

    // WHEN
    const { result } = await renderHook(() => useBranchExists("feature-1"), { wrapper });

    // THEN
    expect(result.current).toBe(expected);
  });
});
