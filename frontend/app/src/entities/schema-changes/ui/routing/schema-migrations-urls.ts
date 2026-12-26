import { constructPath, type overrideQueryParams } from "@/shared/api/rest/fetch";

export const SCHEMA_MIGRATIONS_PATH = "/schema-migrations";

export const STAGED_SCHEMA_PATH = "/staged-schema";

export const SCHEMA_CHANGE_URL_KEY = "schema_change";

export function getSchemaChangeUrl(schemaChangeId: string, branchParam: overrideQueryParams) {
  return constructPath(SCHEMA_MIGRATIONS_PATH, [
    branchParam,
    { name: SCHEMA_CHANGE_URL_KEY, value: schemaChangeId },
  ]);
}

export function getStagedSchemaUrl(branchParam: overrideQueryParams) {
  return constructPath(STAGED_SCHEMA_PATH, [branchParam]);
}
