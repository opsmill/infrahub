import { constructPath, type overrideQueryParams } from "@/shared/api/rest/fetch";

export const SCHEMA_CHANGES_PATH = "/schema-changes";

export const SCHEMA_CHANGE_URL_KEY = "schema_change";

export function getSchemaChangeUrl(schemaChangeId: string, branchParam: overrideQueryParams) {
  return constructPath(SCHEMA_CHANGES_PATH, [
    branchParam,
    { name: SCHEMA_CHANGE_URL_KEY, value: schemaChangeId },
  ]);
}
