import type { FailedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";

/** One message per distinct reason, so that each branch is named next to its own reason. */
export function getDeletionFailureMessages(failures: FailedBranchDeletion[]): string[] {
  const reasons = [...new Set(failures.map(({ reason }) => reason))];

  return reasons.map((reason) => {
    const names = failures.filter((failure) => failure.reason === reason).map(({ name }) => name);
    const summary = `Failed to delete ${names.length === 1 ? "branch" : "branches"}: ${names.join(", ")}`;

    return reason ? `${summary}. ${reason}` : summary;
  });
}
