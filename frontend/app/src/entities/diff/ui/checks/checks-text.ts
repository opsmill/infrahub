import { sumBy } from "remeda";

import type { CheckType } from "@/shared/api/graphql/generated/types";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { CategoryId } from "@/entities/diff/domain/model/check";
import { checkTypeOf, isKnownKind } from "@/entities/diff/domain/rules/check";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";

export type RunText = { label: string; description: string; notification: string };

/** An artifact definition's row runs that definition only, so it keeps its own texts. */
type RowScope = Exclude<CheckType, "ALL" | "ARTIFACT" | "SCHEMA">;

export type RunTextScope = RowScope | `group:${CategoryId}`;

/**
 * The run texts of each check category, and of each validator row other than an artifact definition's, which runs
 * every check of its type.
 */
export const RUN_TEXTS: Record<RunTextScope, RunText> = {
  GENERATOR: {
    label: "Run all Generator checks",
    description: "Runs all Generator checks again, not only this one",
    notification: "Running all Generator checks again.",
  },
  USER: {
    label: "Run all user-defined checks",
    description:
      "Runs every user-defined check that this branch affects, not only this one, and can remove the results of checks that it no longer selects",
    notification: "Running all user-defined checks again.",
  },
  REPOSITORY: {
    label: "Run all repository checks",
    description: "Runs all repository checks again, not only the checks of this repository",
    notification: "Running all repository checks again.",
  },
  TEST: {
    label: "Run all repository tests",
    description: "Runs the repository tests again",
    notification: "Running all repository tests again.",
  },
  DATA: {
    label: "Run data integrity check",
    description: "Runs the data integrity check again",
    notification: "Running the data integrity check again.",
  },
  "group:artifacts": {
    label: "Run all artifact checks",
    description: "Renders the artifacts that this branch changes, as the pipeline does",
    notification: "Running all artifact checks again.",
  },
  "group:generators": {
    label: "Run all Generator checks",
    description: "Runs all Generator checks again",
    notification: "Running all Generator checks again.",
  },
  "group:user": {
    label: "Run all user-defined checks",
    description:
      "Runs every user-defined check that this branch affects, and can remove the results of checks that it no longer selects",
    notification: "Running all user-defined checks again.",
  },
  "group:system": {
    label: "Run all system checks",
    description:
      "Runs the data integrity and repository checks again, plus pre-merge schema checks and repository tests when listed",
    notification: "Running all system checks again.",
  },
};

const ARTIFACT_ROW_LABEL = "Run all";

export const hasRowRunText = (checkType: CheckType): checkType is RowScope =>
  checkType in RUN_TEXTS;

/** Undefined for an artifact definition and for a validator type this page does not know. */
export const rowRunTextOf = (validator: ValidatorItem): RunText | undefined => {
  if (!isKnownKind(validator.__typename)) return;
  const checkType = checkTypeOf(validator);
  return hasRowRunText(checkType) ? RUN_TEXTS[checkType] : undefined;
};

export const runLabelOf = (validator: ValidatorItem) =>
  isKnownKind(validator.__typename)
    ? (rowRunTextOf(validator)?.label ?? ARTIFACT_ROW_LABEL)
    : "Run check";

const TYPE_PREFIX =
  /^(Artifact Validator|Generator Validator|Repository Validator|Generator|Repository|Check): /;

export const nameOf = (validator: ValidatorItem) => {
  const definitionName =
    validator.__typename === "CoreArtifactValidator"
      ? validator.definition?.node?.display_label
      : undefined;
  return definitionName || (validator.display_label ?? validator.id).replace(TYPE_PREFIX, "");
};

/** A failed refresh keeps the last results, whose actions can be out of date. */
export const NOT_REFRESHED = "The checks could not be refreshed; refresh them first";

export const checkNameOf = (check: CheckItem) =>
  check.name?.value ?? check.display_label ?? check.id;

export const artifactNameOf = (validator: ValidatorItem) =>
  validator.__typename === "CoreArtifactValidator"
    ? (validator.definition?.node?.artifact_name?.value ?? undefined)
    : undefined;

/**
 * An artifact check is named "<artifact name>: <target>", and its card belongs to the artifact already; either name
 * can contain ": ", so only the artifact name is removed.
 */
export const targetOf = (check: CheckItem, artifactName?: string) => {
  const name = checkNameOf(check);
  const prefix = `${artifactName}: `;
  return check.__typename === "CoreArtifactCheck" &&
    artifactName &&
    name.startsWith(prefix) &&
    name.length > prefix.length
    ? name.slice(prefix.length)
    : name;
};

/** A user-defined check stores its log as one text, in which every entry starts with a line of dashes. */
const LOG_ENTRY_START = /^-{23}\nMessage: /m;
const LOG_ERROR_LEVEL = /^Level: ERROR$/m;

/** The first line of a message or, for the log of a user-defined check, of its first error. */
export const messagePreviewOf = (message: string) => {
  const entries = message.split(LOG_ENTRY_START).filter(Boolean);
  const entry = entries.find((text) => LOG_ERROR_LEVEL.test(text)) ?? entries[0] ?? message;
  return entry.trimStart().split("\n")[0];
};

export const plural = (n: number, one: string, many: string) =>
  `${formatNumberDisplay(n)} ${n === 1 ? one : many}`;

export type StateTone = "none" | "failed" | "running" | "passed";

const STARTING = "Starting the requested checks…";

/** At most one detail line, so the text fits the banner's fixed two-line height while checks run. */
export const bannerText = ({
  hasValidators,
  checkCount,
  failedByCategory,
  failedToRunLabels,
  retryingCount,
  waitingCount,
  isStarting,
  isRunning,
  blocked,
}: {
  hasValidators: boolean;
  checkCount: number;
  failedByCategory: { label: string; count: number }[];
  /** The label of the run action of each validator that failed to run. */
  failedToRunLabels: string[];
  retryingCount: number;
  waitingCount: number;
  isStarting: boolean;
  isRunning: boolean;
  blocked?: string;
}): { tone: StateTone; headline: string; details: string } => {
  const failed = sumBy(failedByCategory, (g) => g.count);
  const failedToRunCount = failedToRunLabels.length;
  const status = isStarting
    ? STARTING
    : retryingCount > 0
      ? `Retrying ${plural(retryingCount, "check", "checks")}…`
      : waitingCount > 0
        ? `${plural(waitingCount, "failure", "failures")} can be retried when ${waitingCount === 1 ? "its check finishes" : "their checks finish"}`
        : "";
  const breakdown = failedByCategory
    .map((g) => `${g.label}: ${formatNumberDisplay(g.count)}`)
    .join(", ");
  const failedToRun =
    failedToRunCount > 0 ? `${plural(failedToRunCount, "check", "checks")} failed to run` : "";
  const details = (parts: string[]) => parts.filter(Boolean).join(" · ");

  if (!hasValidators) {
    return {
      tone: isStarting ? "running" : "none",
      headline: "No validators have run yet",
      details: details([isStarting ? STARTING : (blocked ?? "Run all to start the checks")]),
    };
  }
  if (failed > 0) {
    return {
      tone: "failed",
      headline: `${plural(failed, "check", "checks")} failed`,
      details: details([breakdown, failedToRun, status, blocked ?? ""]),
    };
  }
  if (failedToRunCount > 0) {
    const labels = [...new Set(failedToRunLabels)];
    const nextStep =
      labels.length > 1
        ? "The menu of each check can run it again"
        : failedToRunCount === 1
          ? `${labels[0]} in its menu runs it again`
          : `${labels[0]} in their menus runs them again`;
    return {
      tone: "failed",
      headline: failedToRun,
      details: details([blocked ?? nextStep, status]),
    };
  }
  if (isStarting || isRunning || retryingCount > 0) {
    return {
      tone: "running",
      headline: "Checks are running",
      details: details([status, blocked ?? ""]),
    };
  }
  return {
    tone: "passed",
    headline:
      checkCount > 0 ? `${plural(checkCount, "check", "checks")} passed` : "All validators passed",
    details: details([blocked ?? ""]),
  };
};
