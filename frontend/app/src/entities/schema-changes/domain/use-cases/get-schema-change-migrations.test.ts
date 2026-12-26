import { afterEach, describe, expect, test, vi } from "vitest";

import { getSchemaChangeOperationMigrationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import { getSchemaChangeStepMigrationsFromApi } from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { getSchemaChangeOperationMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-operation-migrations";
import { getSchemaChangeStepMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-step-migrations";

import {
  generateOperationMigrationEdge,
  generateOperationMigrationsApiResult,
  generateSchemaChangeMigration,
  generateStepMigrationsApiResult,
} from "../../../../../tests/fake/schema-change";

vi.mock("@/entities/schema-changes/api/get-schema-change-step-migrations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api");

const stepMigrationsApiMock = vi.mocked(getSchemaChangeStepMigrationsFromApi);
const operationMigrationsApiMock = vi.mocked(getSchemaChangeOperationMigrationsFromApi);

const LOCATION = { branchName: "branch-1", schemaChangeId: "change-b" };

describe("reading the migrations of a schema change by its ID", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("reads the migrations of a step of the schema change with this ID", async () => {
    // GIVEN
    const migration = generateSchemaChangeMigration({ id: "migration-of-change-b" });
    stepMigrationsApiMock.mockResolvedValue(
      generateStepMigrationsApiResult("change-b", "step-1", [migration])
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
    expect(stepMigrationsApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ schemaChangeId: "change-b", stepOffset: 0, offset: 10 })
    );
  });

  test("reads the migrations of the operation at the position", async () => {
    // GIVEN
    const edge = generateOperationMigrationEdge({ id: "migration-of-change-b" });
    operationMigrationsApiMock.mockResolvedValue(
      generateOperationMigrationsApiResult("change-b", 3, [edge])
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
    expect(operationMigrationsApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ schemaChangeId: "change-b", operationOffset: 3 })
    );
  });

  test("reports a schema change that the branch does not have", async () => {
    // GIVEN
    operationMigrationsApiMock.mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });

    // WHEN
    const read = getSchemaChangeOperationMigrations({
      ...LOCATION,
      position: 0,
      limit: 10,
      offset: 0,
    });

    // THEN
    await expect(read).rejects.toBeInstanceOf(SchemaChangeNotFoundError);
  });

  test("reports a step that is not at its offset any more", async () => {
    // GIVEN
    stepMigrationsApiMock.mockResolvedValue(
      generateStepMigrationsApiResult("change-b", "another-step", [])
    );

    // WHEN
    const read = getSchemaChangeStepMigrations({
      ...LOCATION,
      stepId: "step-1",
      stepOffset: 0,
      limit: 10,
      offset: 0,
    });

    // THEN
    await expect(read).rejects.toThrow("The schema change has no step step-1 at offset 0");
  });
});
