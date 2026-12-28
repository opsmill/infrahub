import { useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";
import { useEffect, useState } from "react";

import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesByNameAtom } from "@/entities/branches/stores";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";

async function confirmSources() {
  const branches = await fetchAllBranches();
  return new Map(branches.map((branch) => [branch.name, branch]));
}

export function useSourceBranch(name?: string | null) {
  const branches = useAtomValue(branchesByNameAtom);
  const known = name ? branches.get(name) : undefined;
  const missing = !known && branches.size ? name : null;
  const { data, dataUpdatedAt, isFetching, refetch } = useQuery({
    queryKey: branchesQueryKeys.sourceConfirmation(),
    queryFn: confirmSources,
    enabled: false,
    subscribed: !!missing,
  });

  // A request already in flight can predate the missing branch. Wait for it before checking again.
  const [baseline, setBaseline] = useState({ missing, dataUpdatedAt, waiting: isFetching });
  if (baseline.missing !== missing || (baseline.waiting && !isFetching)) {
    setBaseline({ missing, dataUpdatedAt, waiting: isFetching });
  }

  useEffect(() => {
    if (missing && !baseline.waiting) refetch({ cancelRefetch: false });
  }, [missing, baseline.waiting, refetch]);

  const confirmed =
    missing && !baseline.waiting && data?.size && dataUpdatedAt !== baseline.dataUpdatedAt;
  const source = known ?? (confirmed ? (data.get(missing) ?? null) : undefined);
  return {
    exists: !!source,
    labelBranch: source === null ? null : name,
    urlBranch: source === null ? undefined : source?.is_default ? null : (name ?? undefined),
  };
}
