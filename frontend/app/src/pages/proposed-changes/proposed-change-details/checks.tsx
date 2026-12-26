import { Checks } from "@/entities/diff/ui/checks/checks";
import { OPEN_STATE } from "@/entities/proposed-changes/domain/model/proposed-change-state";
import { useProposedChangeOutlet } from "@/entities/proposed-changes/ui/routing/use-proposed-change-outlet";

export function Component() {
  const { proposedChangeData, sourceBranch, destinationBranch } = useProposedChangeOutlet();
  return (
    <Checks
      sourceBranch={sourceBranch}
      destinationBranch={destinationBranch}
      proposedChangeId={proposedChangeData.id}
      isProposedChangeOpen={proposedChangeData.state?.value === OPEN_STATE}
    />
  );
}
