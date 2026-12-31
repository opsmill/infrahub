import { LinkButton } from "@infrahub/ui";
import { PlusIcon } from "lucide-react";

import { BranchStatus } from "@/shared/api/graphql/generated/types";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { BranchDetail } from "@/entities/branches/domain/model/branch";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";

type BranchProposeChangeButtonProps = {
  branch: BranchDetail;
};

export const BranchProposeChangeButton = ({ branch }: BranchProposeChangeButtonProps) => {
  const proposedChangeUrls = useProposedChangeUrls();

  const { isAuthenticated } = useAuth();

  const isDisabled =
    !isAuthenticated || !!branch.is_default || branch.status === BranchStatus.MERGED;

  return (
    <LinkButton isDisabled={isDisabled} href={proposedChangeUrls.create(branch.name)}>
      Propose change
      <PlusIcon className="h-4 w-4" aria-hidden="true" />
    </LinkButton>
  );
};
