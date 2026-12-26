import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type React from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { useGetMergeApplication } from "@/entities/schema-changes/ui/queries/get-merge-application.query";

import {
  generateMergeApplicationApiResult,
  generateMergeApplicationWire,
  generateMergeStepWire,
} from "../../../../../tests/fake/merge-application";

vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");

const STEP_COUNT = 120;
const PAGE_SIZE = 50;

const STEPS = Array.from({ length: STEP_COUNT }, (_, index) =>
  generateMergeStepWire({ id: `merge-step-${index}` })
);

function wrapper({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      {children}
    </QueryClientProvider>
  );
}

function mockMerge({ idAfterFirstPage = "merge-1", failAfterFirstPage = false } = {}) {
  let latestId = "merge-1";
  vi.mocked(getMergeApplicationFromApi).mockImplementation(async ({ stepsOffset, stepsLimit }) => {
    if (failAfterFirstPage && stepsOffset > 0) throw new Error("The server is unavailable");
    if (stepsOffset > 0) latestId = idAfterFirstPage;
    const wire = generateMergeApplicationWire(
      { id: latestId },
      STEPS.slice(stepsOffset, stepsOffset + stepsLimit)
    );
    return generateMergeApplicationApiResult({
      ...wire,
      steps: { ...wire.steps, count: STEP_COUNT },
    });
  });
}

describe("useGetMergeApplication", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  test("adds the steps of every other page to the last merge", async () => {
    // GIVEN
    mockMerge();

    // WHEN
    const { result } = await renderHook(
      () => useGetMergeApplication({ branchName: "asset-tag-unique" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect.poll(() => result.current.data?.steps.items.length).toBe(STEP_COUNT);
    expect(result.current.data?.steps.items.map(({ id }) => id)).toEqual(STEPS.map(({ id }) => id));
    expect(
      vi.mocked(getMergeApplicationFromApi).mock.calls.map(([{ stepsOffset }]) => stepsOffset)
    ).toEqual([0, PAGE_SIZE, 2 * PAGE_SIZE]);
  });

  test("restarts from the newest merge when it replaces an attempt between pages", async () => {
    // GIVEN
    mockMerge({ idAfterFirstPage: "merge-2" });

    // WHEN
    const { result } = await renderHook(
      () => useGetMergeApplication({ branchName: "asset-tag-unique" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect.poll(() => result.current.data?.id).toBe("merge-2");
    expect(result.current.data?.steps.items).toHaveLength(STEP_COUNT);
    expect(vi.mocked(getMergeApplicationFromApi).mock.calls.map(([p]) => p.stepsOffset)).toEqual([
      0,
      PAGE_SIZE,
      0,
      PAGE_SIZE,
      2 * PAGE_SIZE,
    ]);
  });
  test("fails the read of the last merge when a later page of its steps fails", async () => {
    // GIVEN
    mockMerge({ failAfterFirstPage: true });

    // WHEN
    const { result } = await renderHook(
      () => useGetMergeApplication({ branchName: "asset-tag-unique" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect.poll(() => result.current.error?.message).toBe("The server is unavailable");
    expect(result.current.data).toBeUndefined();
  });
});
