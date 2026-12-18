import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type React from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { getBeforeMergeDataValidationsFromApi } from "@/entities/schema-changes/api/get-before-merge-data-validations-from-api";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";

import {
  generateBeforeMergeResultApiResult,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
  generateBeforeMergeValidationWire,
} from "../../../../../tests/fake/before-merge-result";

vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-data-validations-from-api");

const STEP_COUNT = 120;
const PAGE_SIZE = 50;

const STEPS = Array.from({ length: STEP_COUNT }, (_, position) =>
  generateBeforeMergeStepWire({ id: `step-${position}`, position })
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

function mockResult({
  resultIdAfterFirstPage = "before-merge-1",
  failAfterFirstPage = false,
} = {}) {
  vi.mocked(getBeforeMergeResultFromApi).mockImplementation(async ({ stepsOffset, stepsLimit }) => {
    if (failAfterFirstPage && stepsOffset > 0) throw new Error("The server is unavailable");
    const wire = generateBeforeMergeResultWire(
      { id: stepsOffset === 0 ? "before-merge-1" : resultIdAfterFirstPage },
      STEPS.slice(stepsOffset, stepsOffset + stepsLimit)
    );
    return generateBeforeMergeResultApiResult({
      ...wire,
      steps: { ...wire.steps, count: STEP_COUNT },
    });
  });
}

describe("useGetBeforeMergeResult", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("adds the steps of every other page to the result", async () => {
    // GIVEN
    mockResult();

    // WHEN
    const { result } = await renderHook(
      () => useGetBeforeMergeResult({ branchName: "add-serial" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect.poll(() => result.current.data?.steps.items.length).toBe(STEP_COUNT);
    expect(result.current.data?.steps.items.map(({ id }) => id)).toEqual(STEPS.map(({ id }) => id));
    expect(
      vi.mocked(getBeforeMergeResultFromApi).mock.calls.map(([{ stepsOffset }]) => stepsOffset)
    ).toEqual([0, PAGE_SIZE, 2 * PAGE_SIZE]);
  });

  test("keeps the first page when a later page belongs to a result that replaced it", async () => {
    // GIVEN
    mockResult({ resultIdAfterFirstPage: "before-merge-2" });

    // WHEN
    const { result } = await renderHook(
      () => useGetBeforeMergeResult({ branchName: "add-serial" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect.poll(() => getBeforeMergeResultFromApi).toHaveBeenCalledTimes(3);
    expect(result.current.data?.steps).toMatchObject({ count: STEP_COUNT });
    expect(result.current.data?.steps.items).toHaveLength(PAGE_SIZE);
  });
  test("fails the read of the result when a later page of its steps fails", async () => {
    // GIVEN
    mockResult({ failAfterFirstPage: true });

    // WHEN
    const { result } = await renderHook(
      () => useGetBeforeMergeResult({ branchName: "add-serial" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect.poll(() => result.current.error?.message).toBe("The server is unavailable");
    expect(result.current.data?.steps.items).toHaveLength(PAGE_SIZE);
  });

  test("adds the data validations of every other page to the result", async () => {
    // GIVEN
    const validationCount = 70;
    const validations = Array.from({ length: validationCount }, (_, position) => ({
      node: generateBeforeMergeValidationWire({ id: `data-${position}`, position, causes: [] }),
    }));
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(
        generateBeforeMergeResultWire({
          data_validations: { count: validationCount, edges: validations.slice(0, PAGE_SIZE) },
        })
      )
    );
    vi.mocked(getBeforeMergeDataValidationsFromApi).mockImplementation(
      async ({ offset, limit }) => ({
        data: {
          InfrahubSchemaChangeBeforeMergeResult: {
            id: "before-merge-1",
            data_validations: {
              count: validationCount,
              edges: validations.slice(offset, offset + limit),
            },
          },
        },
      })
    );

    // WHEN
    const { result } = await renderHook(
      () => useGetBeforeMergeResult({ branchName: "add-serial" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect
      .poll(() => result.current.data?.data_validations.items.length)
      .toBe(validationCount);
    expect(
      vi.mocked(getBeforeMergeDataValidationsFromApi).mock.calls.map(([{ offset }]) => offset)
    ).toEqual([PAGE_SIZE]);
  });
});
