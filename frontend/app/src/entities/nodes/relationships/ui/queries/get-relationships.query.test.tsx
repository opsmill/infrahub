import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type React from "react";
import { describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import {
  getRelationshipsInfiniteQueryOptions,
  useRelationships,
} from "@/entities/nodes/relationships/ui/queries/get-relationships.query";

import { generateBranch } from "../../../../../../tests/fake/branch";

vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query");

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <CurrentBranchProvider value={{ currentBranch: generateBranch(), setCurrentBranch: () => {} }}>
      {children}
    </CurrentBranchProvider>
  </QueryClientProvider>
);

describe("useRelationships", () => {
  const useObjectsCountMock = vi.mocked(useObjectsCount);
  const getRelationshipsMock = vi.mocked(getRelationships);

  test("searches for the text without its surrounding whitespace", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({
      data: 1,
      isSuccess: true,
      isError: false,
    } as ReturnType<typeof useObjectsCount>);
    getRelationshipsMock.mockResolvedValue([]);

    // WHEN
    await renderHook(() => useRelationships({ peer: "InfraDevice", search: "  spine1 " }), {
      wrapper,
    });

    // THEN
    expect(useObjectsCountMock.mock.calls.at(-1)?.[0]).toEqual({
      objectKind: "InfraDevice",
      filters: [{ name: "any__value", value: "spine1" }],
    });
    await expect
      .poll(() => getRelationshipsMock.mock.calls.at(-1)?.[0])
      .toMatchObject({ peer: "InfraDevice", search: "spine1" });
  });
});

describe("getRelationshipsInfiniteQueryOptions", () => {
  test("is marked stale when the objects are invalidated", async () => {
    // GIVEN
    const queryClient = new QueryClient();
    const { queryKey } = getRelationshipsInfiniteQueryOptions({
      peer: "InfraDevice",
      branchName: "main",
      atDate: null,
    });
    queryClient.setQueryData(queryKey, { pages: [[]], pageParams: [{ offset: 0, limit: 10 }] });

    // WHEN
    await queryClient.invalidateQueries({ queryKey: ["objects"] });

    // THEN
    expect(queryClient.getQueryState(queryKey)?.isInvalidated).toBe(true);
  });

  test("keeps one entry per peer kind, search, filter and requested fields", () => {
    // GIVEN
    const params = {
      peer: "InfraDevice",
      search: "spine1",
      filterQuery: { ids: ["device-1"] },
      additionalFields: { role: { value: true } },
      branchName: "main",
      atDate: null,
    };

    // WHEN
    const { queryKey } = getRelationshipsInfiniteQueryOptions(params);

    // THEN
    expect(queryKey).toEqual([
      "objects",
      "main",
      null,
      "relationships",
      {
        peer: "InfraDevice",
        search: "spine1",
        filterQuery: { ids: ["device-1"] },
        additionalFields: { role: { value: true } },
      },
    ]);
  });
});
