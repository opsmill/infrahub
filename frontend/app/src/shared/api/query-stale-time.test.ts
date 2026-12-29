import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { queryClient } from "@/shared/api/rest/client";

import type { GetBranchActionStateParams } from "@/entities/branches/domain/use-cases/get-branch-action-state";
import { getBranchActionStateQueryOptions } from "@/entities/branches/ui/queries/get-branch-action-state.query";
import { getNextIpAddressAvailableQueryOptions } from "@/entities/ipam/ip-addresses/ui/queries/get-next-ip-address-available.query";
import { getNextIpPrefixAvailableQueryOptions } from "@/entities/ipam/ip-prefixes/ui/queries/get-next-ip-prefix-available.query";
import { getProposedChangeAvailableActionsQueryOptions } from "@/entities/proposed-changes/ui/queries/get-proposed-change-available-actions.query";

import { passTime, useMovableClock } from "../../../tests/components/application-query-client";

const parentPrefix = { branchName: "main", atDate: null, parentPrefixId: "prefix-1" };
const rebaseOfBranch: GetBranchActionStateParams = {
  branchName: "add-serial",
  workflow: ["branch-rebase"],
  state: ["RUNNING"],
};

describe("data that must be recent each time a page or a form opens is requested again after 5 seconds", () => {
  beforeEach(() => {
    useMovableClock();
  });

  afterEach(() => {
    queryClient.clear();
    vi.useRealTimers();
  });

  test.each([
    {
      name: "the suggested IP address of a create form",
      open: (queryFn: () => Promise<never>) =>
        queryClient.query({ ...getNextIpAddressAvailableQueryOptions(parentPrefix), queryFn }),
    },
    {
      name: "the suggested IP prefix of a create form",
      open: (queryFn: () => Promise<never>) =>
        queryClient.query({ ...getNextIpPrefixAvailableQueryOptions(parentPrefix), queryFn }),
    },
    {
      name: "whether a rebase of the branch runs, which decides whether another can start",
      open: (queryFn: () => Promise<never>) =>
        queryClient.query({ ...getBranchActionStateQueryOptions(rebaseOfBranch), queryFn }),
    },
    {
      name: "whether a proposed change can be merged",
      open: (queryFn: () => Promise<never>) =>
        queryClient.query({
          ...getProposedChangeAvailableActionsQueryOptions({ proposedChangeId: "pc-1" }),
          queryFn,
        }),
    },
  ])("$name", async ({ open }) => {
    // GIVEN
    const queryFn = vi.fn(async () => "answer" as never);
    await open(queryFn);

    // WHEN
    passTime(5);
    await open(queryFn);

    // THEN
    expect(queryFn).toHaveBeenCalledTimes(2);
  });
});
