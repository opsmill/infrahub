import { afterEach, describe, expect, test, vi } from "vitest";

import { getSchemaChangeOperationCountsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";
import { getSchemaChangeOperationCounts } from "@/entities/schema-changes/domain/use-cases/get-schema-change-operation-counts";

vi.mock("@/entities/schema-changes/api/get-schema-change-operation-counts-from-api");

const BRANCH = "branch-1";
const PAGE_SIZE = 50;
const SCHEMA_CHANGE_COUNT = 120;

describe("reading the operation counts of the schema changes of a branch", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("asks for at most one page of schema changes per request and counts every one", async () => {
    // GIVEN
    const ids = Array.from({ length: SCHEMA_CHANGE_COUNT }, (_, index) => `change-${index}`);
    vi.mocked(getSchemaChangeOperationCountsFromApi).mockImplementation(
      async ({ schemaChangeIds }) => ({
        data: {
          InfrahubSchemaChange: {
            edges: schemaChangeIds.map((id) => ({
              node: { id, operations: { count: Number(id.split("-")[1]) } },
            })),
          },
        },
      })
    );

    // WHEN
    const counts = await getSchemaChangeOperationCounts({
      branchName: BRANCH,
      schemaChangeIds: ids,
      pageSize: PAGE_SIZE,
    });

    // THEN
    const requested = vi
      .mocked(getSchemaChangeOperationCountsFromApi)
      .mock.calls.map(([{ schemaChangeIds }]) => schemaChangeIds.length);
    expect(requested).toEqual([50, 50, 20]);
    expect(counts.size).toBe(SCHEMA_CHANGE_COUNT);
    expect(counts.get("change-119")).toBe(119);
  });

  test("fails when a request fails, so the counts are never too low", async () => {
    // GIVEN
    const ids = Array.from({ length: SCHEMA_CHANGE_COUNT }, (_, index) => `change-${index}`);
    vi.mocked(getSchemaChangeOperationCountsFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
      errors: [{ message: "limit must be <= 50" }],
    });

    // WHEN
    const counts = getSchemaChangeOperationCounts({
      branchName: BRANCH,
      schemaChangeIds: ids,
      pageSize: PAGE_SIZE,
    });

    // THEN
    await expect(counts).rejects.toThrow("limit must be <= 50");
  });
});
