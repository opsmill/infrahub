import { parseAsString, useQueryState } from "nuqs";

import { SCHEMA_CHANGE_URL_KEY } from "@/entities/schema-changes/ui/routing/schema-migrations-urls";

export function useSelectedSchemaChangeId() {
  return useQueryState(SCHEMA_CHANGE_URL_KEY, parseAsString);
}
