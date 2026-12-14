import { afterEach, describe, expect, test, vi } from "vitest";

import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { SchemaChangeHistoryMovedError } from "@/entities/schema-changes/domain/model/schema-change-history-moved-error";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { readSchemaChangeAt } from "@/entities/schema-changes/domain/use-cases/read-schema-change-at";

import {
  generateSchemaChangesApiResult,
  generateSummaryWire,
} from "../../../../../tests/fake/schema-change";

vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");

const listApiMock = vi.mocked(getSchemaChangesFromApi);

type ListApiResult = Awaited<ReturnType<typeof getSchemaChangesFromApi>>;

const LOCATION = {
  branchName: "branch-1",
  schemaChangeId: "change-b",
  offsetHint: 0,
  lookupLimit: 2,
};

function historyReader(history: string[]) {
  return vi.fn(async (offset: number) => {
    const schemaChangeId = history[offset];
    return schemaChangeId
      ? { schemaChangeId, readValue: () => `value of ${schemaChangeId}` }
      : null;
  });
}

function mockHistoryPages(history: string[]) {
  listApiMock.mockImplementation(async ({ limit, offset }) => {
    const start = offset ?? 0;
    const ids = history.slice(start, start + (limit ?? history.length));
    const result: ListApiResult = generateSchemaChangesApiResult(
      ids.map((id) => generateSummaryWire({ id })),
      history.length
    );
    return result;
  });
}

describe("readSchemaChangeAt", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("reads the schema change at the offset hint without searching the history", async () => {
    // GIVEN
    const read = historyReader(["change-b"]);

    // WHEN
    const located = await readSchemaChangeAt(LOCATION, read);

    // THEN
    expect(located).toEqual({ offset: 0, value: "value of change-b" });
    expect(listApiMock).not.toHaveBeenCalled();
  });

  test("finds a schema change that newer ones moved past the offset hint", async () => {
    // GIVEN
    const history = ["change-new-1", "change-new-2", "change-new-3", "change-b"];
    mockHistoryPages(history);

    // WHEN
    const located = await readSchemaChangeAt(LOCATION, historyReader(history));

    // THEN
    expect(located).toEqual({ offset: 3, value: "value of change-b" });
  });

  test("raises SchemaChangeNotFoundError when the branch has no schema change with the ID", async () => {
    // GIVEN
    const history = ["change-a", "change-c", "change-d"];
    mockHistoryPages(history);

    // WHEN
    const reading = readSchemaChangeAt(LOCATION, historyReader(history));

    // THEN
    await expect(reading).rejects.toBeInstanceOf(SchemaChangeNotFoundError);
  });

  test("does not read the value of another schema change found at the offset hint", async () => {
    // GIVEN
    const history = ["change-new", "change-b"];
    mockHistoryPages(history);
    const readValue = vi.fn(() => {
      throw new Error("The schema change has no step step-1 at offset 0");
    });
    const read = vi.fn(async (offset: number) =>
      offset === 0
        ? { schemaChangeId: "change-new", readValue }
        : { schemaChangeId: "change-b", readValue: () => "value of change-b" }
    );

    // WHEN
    const located = await readSchemaChangeAt(LOCATION, read);

    // THEN
    expect(located).toEqual({ offset: 1, value: "value of change-b" });
    expect(readValue).not.toHaveBeenCalled();
  });

  test("searches again when a schema change created after the search moves the one found", async () => {
    // GIVEN
    let history = ["change-new-1", "change-b"];
    listApiMock.mockImplementation(async () => {
      const result: ListApiResult = generateSchemaChangesApiResult(
        history.map((id) => generateSummaryWire({ id }))
      );
      history = ["change-new-2", "change-new-1", "change-b"];
      return result;
    });
    const read = vi.fn(async (offset: number) => {
      const schemaChangeId = history[offset];
      return schemaChangeId
        ? { schemaChangeId, readValue: () => `value of ${schemaChangeId}` }
        : null;
    });

    // WHEN
    const located = await readSchemaChangeAt(LOCATION, read);

    // THEN
    expect(located).toEqual({ offset: 2, value: "value of change-b" });
    expect(listApiMock).toHaveBeenCalledTimes(2);
  });

  test("raises a retryable error when new schema changes move the schema change after every search", async () => {
    // GIVEN
    const history = ["change-new", "change-b"];
    mockHistoryPages(history);
    const read = vi.fn(async () => ({
      schemaChangeId: "change-other",
      readValue: () => "value of change-other",
    }));

    // WHEN
    const reading = readSchemaChangeAt(LOCATION, read);

    // THEN
    await expect(reading).rejects.toBeInstanceOf(SchemaChangeHistoryMovedError);
    expect(listApiMock).toHaveBeenCalledTimes(3);
  });
});
