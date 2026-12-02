import { QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";

import { updateProposedChangeReview } from "@/entities/proposed-changes/domain/use-cases/update-proposed-change-review";
import { useUpdateProposedChangeReview } from "@/entities/proposed-changes/ui/queries/update-review.mutation";

vi.mock("@/entities/proposed-changes/domain/use-cases/update-proposed-change-review");

const wrapper = ({ children }: { children: React.ReactNode }) =>
  React.createElement(QueryClientProvider, { client: queryClient }, children);

const PROPOSED_CHANGES_LIST_KEY = ["objects", "CoreProposedChange", undefined, undefined];
const PROPOSED_CHANGE_DETAIL_KEY = ["objects", "CoreProposedChange", "pc-1"];
const DEVICE_LIST_KEY = ["objects", "main", null, "InfraDevice"];

afterEach(() => {
  vi.restoreAllMocks();
  queryClient.clear();
});

describe("useUpdateProposedChangeReview", () => {
  test("marks the proposed change queries stale before it calls the caller's success handler", async () => {
    // GIVEN
    vi.mocked(updateProposedChangeReview).mockResolvedValue(undefined);
    for (const queryKey of [
      PROPOSED_CHANGES_LIST_KEY,
      PROPOSED_CHANGE_DETAIL_KEY,
      DEVICE_LIST_KEY,
    ]) {
      queryClient.setQueryData(queryKey, "cached");
    }
    const isListStaleOnSuccess = vi.fn(
      () => queryClient.getQueryState(PROPOSED_CHANGES_LIST_KEY)?.isInvalidated
    );
    const { result } = await renderHook(
      () => useUpdateProposedChangeReview({ onSuccess: isListStaleOnSuccess }),
      { wrapper }
    );

    // WHEN
    await result.current.mutateAsync({ proposedChangeId: "pc-1", decision: "APPROVE" });

    // THEN
    expect(isListStaleOnSuccess).toHaveReturnedWith(true);
    expect(queryClient.getQueryState(PROPOSED_CHANGE_DETAIL_KEY)?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(DEVICE_LIST_KEY)?.isInvalidated).toBe(false);
  });
});
