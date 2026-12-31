import { useGetArtifactsDiff } from "@/entities/diff/ui/queries/get-artifacts-diff.query";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";

export interface ArtifactsTabProps {
  sourceBranch: string;
  proposedChangeId: string;
}

export function ArtifactsTab({ sourceBranch, proposedChangeId }: ArtifactsTabProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  const { isPending, data, error } = useGetArtifactsDiff({ branch: sourceBranch });

  const count =
    !error && data ? data.filter((artifact) => artifact.action !== "unchanged").length : undefined;

  return (
    <ProposedChangeTab
      to={proposedChangeUrls.details(proposedChangeId, "artifacts")}
      label="Artifacts"
      count={count}
      isCountLoading={isPending}
    />
  );
}
