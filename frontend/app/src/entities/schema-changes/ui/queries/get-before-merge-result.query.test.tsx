import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type React from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { getBeforeMergeDataValidationsFromApi } from "@/entities/schema-changes/api/get-before-merge-data-validations-from-api";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getBeforeMergeStepsFromApi } from "@/entities/schema-changes/api/get-before-merge-steps-from-api";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import {
  BEFORE_MERGE_STEPS_PAGE_SIZE,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

import {
  generateBeforeMergeResultApiResult,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepsApiResult,
  generateBeforeMergeStepWire,
  generateBeforeMergeValidationWire,
} from "../../../../../tests/fake/before-merge-result";

vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-steps-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-data-validations-from-api");

const STEP_COUNT = 120;

const STEPS = Array.from({ length: STEP_COUNT }, (_, position) =>
  generateBeforeMergeStepWire({ id: `step-${position}`, position })
);

let client: QueryClient;

function wrapper({ children }: { children: React.ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function mockResult({
  resultIdAfterFirstPage = "before-merge-1",
  failAfterFirstPage = false,
} = {}) {
  const wire = generateBeforeMergeResultWire({}, STEPS.slice(0, BEFORE_MERGE_STEPS_PAGE_SIZE));
  vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
    generateBeforeMergeResultApiResult({ ...wire, steps: { ...wire.steps, count: STEP_COUNT } })
  );
  vi.mocked(getBeforeMergeStepsFromApi).mockImplementation(async ({ offset, limit }) => {
    if (failAfterFirstPage) throw new Error("The server is unavailable");
    return generateBeforeMergeStepsApiResult(
      STEPS.slice(offset, offset + limit),
      STEP_COUNT,
      resultIdAfterFirstPage
    );
  });
}

describe("useGetBeforeMergeResult", () => {
  beforeEach(() => {
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  });

  afterEach(() => {
    client.clear();
    vi.resetAllMocks();
  });

  test("adds the steps of every other page to the result, reading only steps for them", async () => {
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
    expect(getBeforeMergeResultFromApi).toHaveBeenCalledTimes(1);
    expect(vi.mocked(getBeforeMergeStepsFromApi).mock.calls.map(([{ offset }]) => offset)).toEqual([
      BEFORE_MERGE_STEPS_PAGE_SIZE,
      2 * BEFORE_MERGE_STEPS_PAGE_SIZE,
    ]);
  });

  test("drops previously loaded steps if a newer result replaces them during refresh", async () => {
    mockResult();
    const { result } = await renderHook(
      () => useGetBeforeMergeResult({ branchName: "add-serial" }, { enabled: true }),
      { wrapper }
    );
    await expect.poll(() => result.current.data?.steps.items.length).toBe(STEP_COUNT);

    mockResult({ resultIdAfterFirstPage: "before-merge-2" });
    await client.invalidateQueries();

    await expect
      .poll(() => result.current.nextStepsError?.error.message)
      .toBe(
        "The pre-merge schema checks returned a new result while this one was loading. Check again."
      );
    expect(result.current.error).toBeNull();
    expect(result.current.data?.steps.items).toHaveLength(BEFORE_MERGE_STEPS_PAGE_SIZE);
  });

  test("gives the error of a later page of steps to its section, and keeps the result", async () => {
    // GIVEN
    mockResult({ failAfterFirstPage: true });

    // WHEN
    const { result } = await renderHook(
      () => useGetBeforeMergeResult({ branchName: "add-serial" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect
      .poll(() => result.current.nextStepsError?.error.message)
      .toBe("The server is unavailable");
    expect(result.current.error).toBeNull();
    expect(result.current.nextDataValidationsError).toBeNull();
    expect(result.current.data?.steps.items).toHaveLength(BEFORE_MERGE_STEPS_PAGE_SIZE);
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
          data_validations: {
            count: validationCount,
            edges: validations.slice(0, SCHEMA_CHANGE_VALIDATIONS_LIMIT),
          },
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
    ).toEqual([SCHEMA_CHANGE_VALIDATIONS_LIMIT]);

    vi.mocked(getBeforeMergeDataValidationsFromApi).mockRejectedValue(new Error("Unavailable"));
    await client.invalidateQueries();
    await expect
      .poll(() => result.current.data?.data_validations.items.length)
      .toBe(SCHEMA_CHANGE_VALIDATIONS_LIMIT);
  });

  test("gives the error of a later page of data validations to its section only", async () => {
    // GIVEN
    const validationCount = 70;
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(
        generateBeforeMergeResultWire({
          data_validations: {
            count: validationCount,
            edges: Array.from({ length: SCHEMA_CHANGE_VALIDATIONS_LIMIT }, (_, position) => ({
              node: generateBeforeMergeValidationWire({ id: `data-${position}`, position }),
            })),
          },
        })
      )
    );
    vi.mocked(getBeforeMergeDataValidationsFromApi).mockRejectedValue(
      new Error("The server is unavailable")
    );

    // WHEN
    const { result } = await renderHook(
      () => useGetBeforeMergeResult({ branchName: "add-serial" }, { enabled: true }),
      { wrapper }
    );

    // THEN
    await expect
      .poll(() => result.current.nextDataValidationsError?.error.message)
      .toBe("The server is unavailable");
    expect(result.current.nextStepsError).toBeNull();
    expect(result.current.data?.data_validations.items).toHaveLength(
      SCHEMA_CHANGE_VALIDATIONS_LIMIT
    );
  });
});
