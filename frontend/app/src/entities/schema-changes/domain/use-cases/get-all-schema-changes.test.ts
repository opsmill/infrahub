import { afterEach, describe, expect, test, vi } from "vitest";

import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getAllSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-all-schema-changes";

import {
  generateSchemaChangesApiResult,
  generateSummaryWire,
} from "../../../../../tests/fake/schema-change";

vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");

const listApiMock = vi.mocked(getSchemaChangesFromApi);

const summary = (version: number) =>
  generateSummaryWire({ id: `change-${version}`, name: `0000${version}_change`, version });

describe("reading every schema change of a branch", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("reads the pages one after the other until it has every schema change", async () => {
    // GIVEN
    listApiMock
      .mockResolvedValueOnce(generateSchemaChangesApiResult([summary(5), summary(4)], 5))
      .mockResolvedValueOnce(generateSchemaChangesApiResult([summary(3), summary(2)], 5))
      .mockResolvedValueOnce(generateSchemaChangesApiResult([summary(1)], 5));

    // WHEN
    const changes = await getAllSchemaChanges({ branchName: "branch-1", pageSize: 2 });

    // THEN
    expect(changes.map(({ id }) => id)).toEqual([
      "change-5",
      "change-4",
      "change-3",
      "change-2",
      "change-1",
    ]);
    expect(listApiMock.mock.calls.map(([params]) => params.offset)).toEqual([0, 2, 4]);
    expect(listApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ branchName: "branch-1", limit: 2, includeStaged: false })
    );
  });

  test("stops at an empty page even when the count says more", async () => {
    // GIVEN
    listApiMock
      .mockResolvedValueOnce(generateSchemaChangesApiResult([summary(2)], 3))
      .mockResolvedValueOnce(generateSchemaChangesApiResult([], 3));

    // WHEN
    const changes = await getAllSchemaChanges({ branchName: "branch-1", pageSize: 1 });

    // THEN
    expect(changes).toHaveLength(1);
    expect(listApiMock).toHaveBeenCalledTimes(2);
  });

  test("fails with the error of the page that could not be read", async () => {
    // GIVEN
    listApiMock
      .mockResolvedValueOnce(generateSchemaChangesApiResult([summary(2)], 2))
      .mockResolvedValueOnce({
        data: undefined,
        errors: [{ message: "Too many requests" }],
      } as never);

    // WHEN / THEN
    await expect(getAllSchemaChanges({ branchName: "branch-1", pageSize: 1 })).rejects.toThrow(
      "Too many requests"
    );
  });
});
