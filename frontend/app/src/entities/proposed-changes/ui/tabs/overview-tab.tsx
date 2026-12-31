import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";

export interface OverviewTabProps {
  proposedChangeId: string;
}

export function OverviewTab({ proposedChangeId }: OverviewTabProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  return <ProposedChangeTab to={proposedChangeUrls.details(proposedChangeId)} label="Overview" />;
}
