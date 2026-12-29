import { QueryClientProvider } from "@tanstack/react-query";
import { Provider } from "jotai";
import React from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { graphqlClient } from "@/shared/api/graphql/client";
import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { useGetBranchesCount } from "@/entities/branches/ui/queries/get-branches-count.query";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";

import { generateBranch } from "../../../../../tests/fake/branch";

const wrapper = ({ children }: { children: React.ReactNode }) =>
  React.createElement(
    Provider,
    { store },
    React.createElement(QueryClientProvider, { client: queryClient }, children)
  );

const feature1 = generateBranch({ id: "id-1", name: "feature-1" });
const feature2 = generateBranch({ id: "id-2", name: "feature-2" });

interface CountVariables {
  nameValue?: string;
  deletingIds?: string[];
  hasDeletingIds?: boolean;
}

// Like the server, reads an empty list of ids as no filter on the id.
const serveBranches = (branches: BranchListItem[]) =>
  vi.spyOn(graphqlClient, "query").mockImplementation(async ({ variables }) => {
    const { nameValue = "", deletingIds = [], hasDeletingIds } = variables as CountVariables;
    const matching = branches.filter(({ name }) => name.includes(nameValue));
    const deleting = matching.filter(
      ({ id }) => deletingIds.length === 0 || deletingIds.includes(id)
    );

    return {
      data: {
        InfrahubBranch: { count: matching.length },
        ...(hasDeletingIds && { deleting: { count: deleting.length } }),
      },
    } as never;
  });

describe("useGetBranchesCount", () => {
  afterEach(() => {
    store.set(deletingBranchIdsState, []);
    vi.restoreAllMocks();
    queryClient.clear();
  });

  test("counts every branch when none is being deleted", async () => {
    // GIVEN
    serveBranches([feature1, feature2]);

    // WHEN
    const { result } = await renderHook(() => useGetBranchesCount(), { wrapper });

    // THEN
    await expect.poll(() => result.current.data).toBe(2);
  });

  test.each([
    { server: "still lists it", listed: [feature1, feature2] },
    { server: "stopped listing it", listed: [feature2] },
  ])("leaves out a branch being deleted when the server $server", async ({ listed }) => {
    // GIVEN
    serveBranches(listed);
    store.set(deletingBranchIdsState, [feature1.id]);

    // WHEN
    const { result } = await renderHook(() => useGetBranchesCount(), { wrapper });

    // THEN
    await expect.poll(() => result.current.data).toBe(1);
  });

  test("leaves out nothing when the filters do not match the branch being deleted", async () => {
    // GIVEN
    serveBranches([feature1, feature2]);
    store.set(deletingBranchIdsState, [feature1.id]);

    // WHEN
    const { result } = await renderHook(
      () => useGetBranchesCount([{ name: "any__value", value: "feature-2" }]),
      { wrapper }
    );

    // THEN
    await expect.poll(() => result.current.data).toBe(1);
  });

  test("counts a branch again once its deletion failed", async () => {
    // GIVEN
    serveBranches([feature1, feature2]);
    store.set(deletingBranchIdsState, [feature1.id]);
    const { result } = await renderHook(() => useGetBranchesCount(), { wrapper });
    await expect.poll(() => result.current.data).toBe(1);

    // WHEN
    store.set(deletingBranchIdsState, []);

    // THEN
    await expect.poll(() => result.current.data).toBe(2);
  });
});
