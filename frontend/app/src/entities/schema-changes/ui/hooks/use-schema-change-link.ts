import { useLocation } from "react-router";

import { constructPath } from "@/shared/api/rest/fetch";

import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import {
  getSchemaChangeUrl,
  SCHEMA_CHANGE_URL_KEY,
} from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

/**
 * A link to a schema change: in the open view when it belongs to the view's branch, so a tab stays
 * open, or else on the Schema migrations page of its branch.
 */
export function useSchemaChangeLink(schemaChangeId: string, branchName: string): string {
  const { pathname } = useLocation();
  const viewBranchName = useSchemaChangesBranchName();
  const branchParam = useBranchQueryParam(branchName);

  if (branchName === viewBranchName) {
    return constructPath(pathname, [{ name: SCHEMA_CHANGE_URL_KEY, value: schemaChangeId }]);
  }
  return getSchemaChangeUrl(schemaChangeId, branchParam);
}
