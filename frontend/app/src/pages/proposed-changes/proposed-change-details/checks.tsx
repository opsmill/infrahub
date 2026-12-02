import { useRequiredParams } from "@/shared/hooks/use-required-params";

import { Checks } from "@/entities/diff/ui/checks/checks";

export function Component() {
  const { proposedChangeId } = useRequiredParams("proposedChangeId");
  return <Checks proposedChangeId={proposedChangeId} />;
}
