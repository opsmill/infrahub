import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { invalidateQueriesExceptSchemaLoad } from "@/entities/schema/ui/queries/invalidate-queries-except-schema-load";
import { schemaQueryKeys } from "@/entities/schema/ui/queries/schema.query-keys";

const CONTEXT = { branchName: "main", atDate: null };
const SCHEMA_LOAD_KEY = schemaQueryKeys.load({ ...CONTEXT, schemaHash: "hash-1" });
const SCHEMA_HASH_KEY = schemaQueryKeys.hash(CONTEXT);
const OBJECTS_KEY = ["objects", "main", null, "InfraDevice"];
const TASK_KEY = ["tasks", "task-1"];

const cacheQueries = () => {
  const queryClient = new QueryClient();
  for (const queryKey of [SCHEMA_LOAD_KEY, SCHEMA_HASH_KEY, OBJECTS_KEY, TASK_KEY]) {
    queryClient.setQueryData(queryKey, "cached");
  }
  return queryClient;
};

const isInvalidated = (queryClient: QueryClient, queryKey: readonly unknown[]) =>
  queryClient.getQueryState(queryKey)?.isInvalidated;

describe("invalidateQueriesExceptSchemaLoad", () => {
  it("marks the schema hash and the other queries stale, and keeps the schema download", async () => {
    // GIVEN
    const queryClient = cacheQueries();

    // WHEN
    await invalidateQueriesExceptSchemaLoad(queryClient);

    // THEN
    expect(isInvalidated(queryClient, SCHEMA_LOAD_KEY)).toBe(false);
    expect(isInvalidated(queryClient, SCHEMA_HASH_KEY)).toBe(true);
    expect(isInvalidated(queryClient, OBJECTS_KEY)).toBe(true);
    expect(isInvalidated(queryClient, TASK_KEY)).toBe(true);
  });

  it("keeps the queries that the caller asks to keep fresh", async () => {
    // GIVEN
    const queryClient = cacheQueries();

    // WHEN
    await invalidateQueriesExceptSchemaLoad(queryClient, (query) => query.queryKey[0] === "tasks");

    // THEN
    expect(isInvalidated(queryClient, TASK_KEY)).toBe(false);
    expect(isInvalidated(queryClient, OBJECTS_KEY)).toBe(true);
    expect(isInvalidated(queryClient, SCHEMA_LOAD_KEY)).toBe(false);
  });
});
