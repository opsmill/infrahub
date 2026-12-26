import { SchemaChangeApplicationStatus } from "@/shared/api/graphql/generated/types";
import { pluralize } from "@/shared/utils/string";

import type { MergeApplication } from "@/entities/schema-changes/domain/model/merge-application";
import {
  countFinalCheckFailedValidations,
  getFailedStep,
  getMergeAttemptPlace,
} from "@/entities/schema-changes/domain/rules/merge-application";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";

/** How a merge that did not change the default branch ended: "was refused", "was rolled back" or "failed". */
export function getMergeAttemptEnding(status: string): string {
  if (status === SchemaChangeApplicationStatus.FAILED) return "failed";
  return status === SchemaChangeApplicationStatus.REFUSED ? "was refused" : "was rolled back";
}

/** "The last merge into main was rolled back in the final check: 2 validations failed", in one sentence. */
export function getMergeAttemptSentence(application: MergeApplication, main: string): string {
  const head = `The last merge into ${main} ${getMergeAttemptEnding(application.status)}`;

  switch (getMergeAttemptPlace(application)) {
    case "BEFORE_FIRST_WRITE":
      return `${head} before the first write`;
    case "FINAL_CHECK":
      return `${head} in the final check: ${pluralize(countFinalCheckFailedValidations(application), "validation")} failed`;
    case "MIGRATION": {
      const version = getFailedStep(application)?.schema_change?.version;
      return version == null
        ? `${head} in a migration`
        : `${head} in a migration of ${formatSchemaChangeVersion(version)}`;
    }
    default:
      return head;
  }
}

/** What the last merge did with one schema change, and why, for the statuses that the merge ends with. */
export function getMergeStepRowText(
  status: string,
  main: string
): { title: string; reason: string | null } {
  switch (status) {
    case "NOT_REACHED":
      return {
        title: `Not reached in the last merge into ${main}`,
        reason: "The merge stopped before this schema change, so it did not run it.",
      };
    case "ROLLED_BACK":
      return {
        title: `Rolled back in the last merge into ${main}`,
        reason: `The merge ran this schema change, then undid it: ${main} is unchanged.`,
      };
    case "FAILED":
      return { title: `Failed in the last merge into ${main}`, reason: null };
    default:
      return { title: `In the last merge into ${main}`, reason: null };
  }
}
