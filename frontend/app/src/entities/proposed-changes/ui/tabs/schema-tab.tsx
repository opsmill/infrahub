import { useGetDiffSummary } from "@/entities/diff/ui/queries/get-diff-summary.query";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";

export interface SchemaTabProps {
  sourceBranch: string;
  proposedChangeId: string;
}

export function SchemaTab({ sourceBranch, proposedChangeId }: SchemaTabProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  const { isPending, data, error } = useGetDiffSummary({
    branch: sourceBranch,
    proposedChangeId,
    filters: {
      namespace: { includes: ["Schema"], excludes: ["Profile"] },
      status: { excludes: ["UNCHANGED"] },
    },
  });

  const count = !error && data ? data.num_added + data.num_updated + data.num_removed : undefined;

  return (
    <ProposedChangeTab
      to={proposedChangeUrls.details(proposedChangeId, "schema")}
      label="Schema"
      count={count}
      isCountLoading={isPending}
    />
  );
}
