import { useGetValidatorsQuery } from "@/entities/diff/ui/queries/get-validators.query";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";

export interface ChecksTabProps {
  proposedChangeId: string;
}

export function ChecksTab({ proposedChangeId }: ChecksTabProps) {
  const { isPending, data: validators, error } = useGetValidatorsQuery({ proposedChangeId });

  const count = !error && validators ? validators.length : undefined;

  return (
    <ProposedChangeTab
      to={getProposedChangeDetailsUrl(proposedChangeId, "checks")}
      label="CI Pipeline"
      count={count}
      isCountLoading={isPending}
    />
  );
}
