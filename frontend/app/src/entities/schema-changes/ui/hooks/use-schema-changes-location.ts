import { useEffect, useState } from "react";

import { useTablePagination } from "@/shared/hooks/use-table-pagination";
import { getOffset } from "@/shared/utils/table-pagination";

import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import { SCHEMA_CHANGES_PAGINATION_PREFIX } from "@/entities/schema-changes/ui/routing/schema-changes-urls";

/**
 * The page of the history and the selected schema change, both kept in the URL. A selection and a
 * page belong to one branch, so a switch to another branch goes back to its newest schema change.
 */
export function useSchemaChangesLocation(branchName: string) {
  const pagination = useTablePagination({ urlPrefix: SCHEMA_CHANGES_PAGINATION_PREFIX });
  const [selectedId, setSelectedId] = useSelectedSchemaChangeId();
  const [locatedBranch, setLocatedBranch] = useState(branchName);
  const isBranchSwitched = locatedBranch !== branchName;
  const { setPage } = pagination;

  useEffect(() => {
    if (!isBranchSwitched) return;
    setLocatedBranch(branchName);
    void setSelectedId(null);
    setPage(1);
  }, [isBranchSwitched, branchName, setSelectedId, setPage]);

  const page = isBranchSwitched ? 1 : pagination.page;

  return {
    page,
    pageSize: pagination.pageSize,
    offset: getOffset(page, pagination.pageSize),
    setPage,
    selectedId: isBranchSwitched ? null : selectedId,
    setSelectedId,
    showNewest: () => {
      void setSelectedId(null);
      setPage(1);
    },
  };
}
