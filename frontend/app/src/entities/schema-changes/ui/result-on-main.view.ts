import { pluralize } from "@/shared/utils/string";

import type {
  MergeCheckState,
  OperationOnMain,
  RevisionOnMain,
  RevisionOnMainState,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getDataEffect } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import type { StatusLook } from "@/entities/schema-changes/ui/schema-change.view";

const WOULD_FAIL_LOOK: StatusLook = { icon: "mdi:close-circle-outline", tone: "danger" };
const PASSES_LOOK: StatusLook = { icon: "mdi:check-circle-outline", tone: "success" };
const NOT_CHECKED_LOOK: StatusLook = { icon: "mdi:minus-circle-outline", tone: "muted" };
const CHECKING_LOOK: StatusLook = { icon: "mdi:progress-clock", tone: "info" };

export const REVISION_ON_MAIN_LOOK: Record<RevisionOnMainState, StatusLook> = {
  CHECKING: CHECKING_LOOK,
  NOT_CHECKED: NOT_CHECKED_LOOK,
  REFUSED: WOULD_FAIL_LOOK,
  WOULD_FAIL: WOULD_FAIL_LOOK,
  LEFT_OUT: { icon: "mdi:debug-step-over", tone: "muted" },
  PASSES: PASSES_LOOK,
};

export const MERGE_CHECK_LOOK: Record<MergeCheckState, StatusLook> = {
  NOT_CHECKED: NOT_CHECKED_LOOK,
  CHECKING: CHECKING_LOOK,
  CHECK_FAILED: WOULD_FAIL_LOOK,
  REFUSED: WOULD_FAIL_LOOK,
  WOULD_FAIL: WOULD_FAIL_LOOK,
  PASSES: PASSES_LOOK,
};

export const OUT_OF_DATE_LOOK: StatusLook = { icon: "mdi:alert-outline", tone: "warning" };

/** What the merge into the default branch would do with a revision, in a few words. */
/** Keeps a count with its unit when the line wraps. */
const NO_BREAK_SPACE = "\u00a0";

export function getRevisionOnMainText({ state, failingNodes }: RevisionOnMain, main: string) {
  switch (state) {
    case "CHECKING":
      return `Checking against ${main}…`;
    case "NOT_CHECKED":
      return `Not checked against ${main}`;
    case "REFUSED":
      return `Refused on ${main}`;
    case "WOULD_FAIL":
      return failingNodes > 0
        ? `Would fail on ${main} · ${pluralize(failingNodes, "object").replace(" ", NO_BREAK_SPACE)}`
        : `Would fail on ${main}`;
    case "LEFT_OUT":
      return `Left out on ${main}`;
    case "PASSES":
      return `Passes on ${main}`;
  }
}

/** What the merge into the default branch would do with an operation, in a few words and their colour. */
export function getOperationOnMainText(
  onMain: OperationOnMain,
  main: string
): { text: string; className: string } {
  switch (onMain.state) {
    case "NOT_CHECKED":
      return { text: `not checked against ${main}`, className: "text-foreground-muted" };
    case "WOULD_FAIL":
      return {
        text:
          onMain.failingNodes > 0
            ? `${pluralize(onMain.failingNodes, "object")} would fail on ${main}`
            : `would fail on ${main}`,
        className: "text-danger",
      };
    case "LEFT_OUT":
      return { text: `left out on ${main}`, className: "text-foreground-muted" };
    case "PASSES": {
      const { changedNodes, deleted } = getDataEffect(
        onMain.migrations.map(({ migration }) => migration)
      );
      if (deleted.object + deleted.value + deleted.peer > 0) {
        return { text: `would delete data on ${main}`, className: "text-warning-strong" };
      }
      if (changedNodes > 0) {
        return {
          text: `would change ${pluralize(changedNodes, "object")} on ${main}`,
          className: "text-foreground-muted",
        };
      }
      return { text: `passes on ${main}`, className: "text-success" };
    }
  }
}
