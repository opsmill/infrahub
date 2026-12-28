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
  const { data, dataUpdatedAt, refetch } = useQuery({
    queryKey: branchesQueryKeys.sourceConfirmation(),
    queryFn: confirmSources,
    enabled: false,
    subscribed: !!missing,
  });

  // Only a list fetched after this miss can confirm it, including a later refresh by another row.
  const [baseline, setBaseline] = useState({ missing, dataUpdatedAt });
  if (baseline.missing !== missing) setBaseline({ missing, dataUpdatedAt });

  useEffect(() => {
    if (missing) refetch({ cancelRefetch: false });
  }, [missing, refetch]);

  const confirmed = missing && data?.size && dataUpdatedAt !== baseline.dataUpdatedAt;
  const source = known ?? (confirmed ? (data.get(missing) ?? null) : undefined);
  return {
    exists: !!source,
    labelBranch: source === null ? null : name,
    urlBranch: source === null ? undefined : source?.is_default ? null : (name ?? undefined),
  };
}
