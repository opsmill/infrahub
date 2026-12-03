import { useRequiredParams } from "@/shared/hooks/use-required-params";

import { Checks } from "@/entities/diff/ui/checks/checks";
import { OPEN_STATE } from "@/entities/proposed-changes/domain/model/proposed-change-state";
import { useProposedChange } from "@/entities/proposed-changes/ui/hooks/use-proposed-change";

export function Component() {
  const { proposedChangeId } = useRequiredParams("proposedChangeId");
  const proposedChange = useProposedChange();
  return (
    <Checks
      proposedChangeId={proposedChangeId}
      isProposedChangeOpen={proposedChange.state?.value === OPEN_STATE}
    />
  );
}
