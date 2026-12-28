import { useLocation, useMatch } from "react-router";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import {
  SCHEMA_CHANGE_URL_KEY,
  STAGED_SCHEMA_PATH,
  useSchemaMigrationUrls,
} from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

/**
 * A link to a schema change: in the open view when it belongs to the view's branch, so a tab stays
 * open, or else on the Schema Migrations page of its branch.
 */
export function useSchemaChangeLink(schemaChangeId: string, branchName: string): string {
  const appHref = useAppHref();
  const schemaMigrationUrls = useSchemaMigrationUrls();

  const { pathname } = useLocation();
  const viewBranchName = useSchemaChangesBranchName();
  const branchParam = useBranchQueryParam(branchName);

  const onStagedPage = useMatch(STAGED_SCHEMA_PATH);

  if (!onStagedPage && branchName === viewBranchName) {
    return appHref(pathname, { query: { [SCHEMA_CHANGE_URL_KEY]: schemaChangeId } });
  }
  return schemaMigrationUrls.details(schemaChangeId, branchParam);
}
