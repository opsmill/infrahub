import { Button } from "@infrahub/ui";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";

interface CheckMergeButtonProps {
  /** The last check of the merge; null when none is stored. */
  result: BeforeMergeResult | null;
  mainBranchName: string;
  /** Whether the request that starts a check is on its way. */
  isPending: boolean;
  onPress: () => void;
}

/** Starts a check of the merge into the default branch, and waits while a check runs. */
export function CheckMergeButton({
  result,
  mainBranchName,
  isPending,
  onPress,
}: CheckMergeButtonProps) {
  const isChecking = result?.status === SchemaChangeImpactStatus.RUNNING;

  return (
    <Button
      variant="outline"
      size="xs"
      className="shrink-0"
      isDisabled={isChecking}
      isPending={isPending}
      onPress={onPress}
    >
      <Icon icon="mdi:reload" aria-hidden="true" />
      {isChecking
        ? `Checking against ${mainBranchName}…`
        : result
          ? "Check again"
          : "Check the merge"}
    </Button>
  );
}

/** Why a check of the merge could not start. */
export function CheckMergeStartError({ error }: { error: Error }) {
  return (
    <span role="alert" className="break-words text-danger">
      Could not start the check: {error.message}
    </span>
  );
}
