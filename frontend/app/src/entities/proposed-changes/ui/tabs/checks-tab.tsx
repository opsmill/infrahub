import { useGetValidatorsQuery } from "@/entities/diff/ui/queries/get-validators.query";
import { useWatchPreMergeRun } from "@/entities/diff/ui/queries/pre-merge-run";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";

export interface ChecksTabProps {
  showSchemaCheck: boolean;
  sourceBranch: string;
  proposedChangeId: string;
}

export function ChecksTab({ proposedChangeId, sourceBranch, showSchemaCheck }: ChecksTabProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  const { isPending, data: validators, error } = useGetValidatorsQuery({ proposedChangeId });

  useWatchPreMergeRun(sourceBranch, proposedChangeId);
  const count = !error && validators ? validators.length + Number(showSchemaCheck) : undefined;

  return (
    <ProposedChangeTab
      to={proposedChangeUrls.details(proposedChangeId, "checks")}
      label="CI Pipeline"
      count={count}
      isCountLoading={isPending}
    />
  );
}
