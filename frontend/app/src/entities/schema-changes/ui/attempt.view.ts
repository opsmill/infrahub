import type { MergeAttemptPlace } from "@/entities/schema-changes/domain/rules/merge-application";
import { getStatusLook, type StatusLook } from "@/entities/schema-changes/ui/schema-change.view";

// An attempt that ended without changing the schema reads its statuses with these icons.
const ATTEMPT_STATUS_LOOK: Record<string, StatusLook> = {
  REFUSED: { icon: "mdi:cancel", tone: "danger" },
  FAILED: { icon: "mdi:close-circle-outline", tone: "danger" },
  ROLLED_BACK: { icon: "mdi:undo-variant", tone: "warning" },
  NOT_REACHED: { icon: "mdi:minus-circle-outline", tone: "muted" },
  CANCELLED: { icon: "mdi:stop-circle-outline", tone: "muted" },
  PASSED: { icon: "mdi:check-circle-outline", tone: "success" },
};

export function getAttemptStatusLook(status: string): StatusLook {
  return ATTEMPT_STATUS_LOOK[status] ?? getStatusLook(status);
}

export const MERGE_ATTEMPT_PLACE_WORDS: Record<MergeAttemptPlace, string> = {
  BEFORE_FIRST_WRITE: "before the first write",
  FINAL_CHECK: "in the final check",
  MIGRATION: "in a migration",
};

/** "refused", "rolled back" or "failed": how a merge ended, after "Last merge". */
export function getMergeAttemptVerb(status: string): string {
  return status.toLowerCase().replace("_", " ");
}
