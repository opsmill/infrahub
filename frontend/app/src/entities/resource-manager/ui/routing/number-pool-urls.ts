import { parseAsString, useQueryStates } from "nuqs";

import { QSP } from "@/shared/config/qsp";

import { useIpamHref } from "@/entities/ipam/ip-namespaces/ui/routing/ipam-urls";
import type { NumberPoolDivisionValue } from "@/entities/resource-manager/domain/model/number-pool";

export function useNumberPoolUrls() {
  const href = useIpamHref();
  const [query] = useQueryStates({
    [QSP.POOL_ALLOCATION_BRANCH]: parseAsString,
    [QSP.POOL_ALLOCATION_SOURCE]: parseAsString,
    [QSP.ALLOCATION_SCOPE]: parseAsString,
  });

  return {
    range: (poolId: string, rangeId?: string) =>
      href(
        rangeId ? `/resource-manager/${poolId}/ranges/${rangeId}` : `/resource-manager/${poolId}`,
        { query }
      ),
    division: (poolId: string, values: NumberPoolDivisionValue[]) =>
      href(`/resource-manager/${poolId}`, {
        query: { ...query, [QSP.ALLOCATION_SCOPE]: JSON.stringify(values) },
      }),
    divisions: (poolId: string) =>
      href(`/resource-manager/${poolId}`, { query: { ...query, [QSP.ALLOCATION_SCOPE]: null } }),
  };
}
