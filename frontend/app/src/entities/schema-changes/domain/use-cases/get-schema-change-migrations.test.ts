import { afterEach, describe, expect, test, vi } from "vitest";

import { getSchemaChangeOperationMigrationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import { getSchemaChangeStepMigrationsFromApi } from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getSchemaChangeOperationMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-operation-migrations";
import { getSchemaChangeStepMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-step-migrations";

import {
  generateOperationMigrationEdge,
  generateOperationMigrationsApiResult,
  generateSchemaChangeMigration,
  generateSchemaChangesApiResult,
  generateStepMigrationsApiResult,
  generateSummaryWire,
} from "../../../../../tests/fake/schema-change";

vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-step-migrations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api");

const listApiMock = vi.mocked(getSchemaChangesFromApi);
const stepMigrationsApiMock = vi.mocked(getSchemaChangeStepMigrationsFromApi);
const operationMigrationsApiMock = vi.mocked(getSchemaChangeOperationMigrationsFromApi);

// A schema change created after the page was read moved change-b from offset 0 to offset 1.
const HISTORY = ["change-new", "change-b"];

const LOCATION = {
  branchName: "branch-1",
  schemaChangeId: "change-b",
  offsetHint: 0,
  lookupLimit: 50,
};

function mockHistory() {
  listApiMock.mockResolvedValue(
    generateSchemaChangesApiResult(HISTORY.map((id) => generateSummaryWire({ id })))
  );
}

describe("reading the migrations of a schema change that a newer one moved", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("finds the step's migrations although the schema change at the old offset has another step", async () => {
    // GIVEN
    mockHistory();
    const migration = generateSchemaChangeMigration({ id: "migration-of-change-b" });
    stepMigrationsApiMock.mockImplementation(async ({ changeOffset }) =>
      changeOffset === 0
        ? generateStepMigrationsApiResult("change-new", "step-of-change-new", [])
        : generateStepMigrationsApiResult("change-b", "step-1", [migration])
    );

    // WHEN
    const page = await getSchemaChangeStepMigrations({
      ...LOCATION,
      stepId: "step-1",
      stepOffset: 0,
      limit: 10,
      offset: 10,
    });

    // THEN
    expect(page).toEqual({ count: 1, items: [migration] });
    expect(stepMigrationsApiMock).toHaveBeenLastCalledWith(
      expect.objectContaining({ changeOffset: 1, stepOffset: 0 })
    );
  });

  test("finds the operation's migrations although the schema change at the old offset has no operation at the position", async () => {
    // GIVEN
    mockHistory();
    const edge = generateOperationMigrationEdge({ id: "migration-of-change-b" });
    operationMigrationsApiMock.mockImplementation(async ({ changeOffset }) =>
      changeOffset === 0
        ? {
            data: {
              InfrahubSchemaChange: {
                edges: [{ node: { id: "change-new", operations: { edges: [] } } }],
              },
            },
          }
        : generateOperationMigrationsApiResult("change-b", 3, [edge])
    );

    // WHEN
    const page = await getSchemaChangeOperationMigrations({
      ...LOCATION,
      position: 3,
      limit: 10,
      offset: 0,
    });

    // THEN
    expect(page.items.map(({ migration }) => migration.id)).toEqual(["migration-of-change-b"]);
    expect(operationMigrationsApiMock).toHaveBeenLastCalledWith(
      expect.objectContaining({ changeOffset: 1, operationOffset: 3 })
    );
  });
});
