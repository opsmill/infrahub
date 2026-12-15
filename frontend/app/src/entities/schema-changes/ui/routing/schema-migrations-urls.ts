import { constructPath, type overrideQueryParams } from "@/shared/api/rest/fetch";

export const SCHEMA_MIGRATIONS_PATH = "/schema-migrations";

// The earlier path segment of the page and of the tabs, which links shared before still use.
export const LEGACY_SCHEMA_CHANGES_SEGMENT = "schema-changes";

export const SCHEMA_CHANGE_URL_KEY = "schema_change";

export function getSchemaChangeUrl(schemaChangeId: string, branchParam: overrideQueryParams) {
  return constructPath(SCHEMA_MIGRATIONS_PATH, [
    branchParam,
    { name: SCHEMA_CHANGE_URL_KEY, value: schemaChangeId },
  ]);
}
