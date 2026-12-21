import { sumBy } from "remeda";

import { formatNumberDisplay } from "@/shared/utils/number";

import type { ValidatorKind } from "@/entities/diff/domain/model/check";
import { checkTypeOf, isKnownKind } from "@/entities/diff/domain/rules/check";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";

/** Only artifact checks can retry or run some of their checks; the other types run as a whole. */
export const RUN_KIND_DESCRIPTIONS: Record<ValidatorKind, string> = {
  CoreArtifactValidator: "Renders the artifacts that this branch changes, as the pipeline does",
  CoreGeneratorValidator: "Runs all generator checks again",
  CoreUserValidator: "Runs all user-defined checks and repository checks again",
  CoreRepositoryValidator: "Runs all repository checks and user-defined checks again",
  CoreDataValidator: "Runs the data integrity check again",
};

export const runDescriptionOf = (validator: ValidatorItem) => {
  if (!isKnownKind(validator.__typename)) return;
  return checkTypeOf(validator) === "TEST"
    ? "Runs the repository tests again"
    : RUN_KIND_DESCRIPTIONS[validator.__typename];
};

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

export const plural = (n: number, one: string, many: string) =>
  `${formatNumberDisplay(n)} ${n === 1 ? one : many}`;

export type StateTone = "none" | "failed" | "running" | "passed";

const STARTING = "Starting the requested checks…";

/** At most one detail line, so the text fits the banner's fixed two-line height while checks run. */
export const bannerText = ({
  hasValidators,
  schemaStatus,
  checkCount,
  failedByCategory,
  failedToRunCount,
  retryingCount,
  waitingCount,
  isStarting,
  isRunning,
  blocked,
}: {
  hasValidators: boolean;
  schemaStatus?: string;
  checkCount: number;
  failedByCategory: { label: string; count: number }[];
  failedToRunCount: number;
  retryingCount: number;
  waitingCount: number;
  isStarting: boolean;
  isRunning: boolean;
  blocked?: string;
}): { tone: StateTone; headline: string; details: string } => {
  const failed = sumBy(failedByCategory, (g) => g.count);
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
    const nextStep =
      failedToRunCount === 1
        ? "Run all in its menu runs it again"
        : "Run all in their menus runs them again";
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
  if (schemaStatus)
    return { tone: "none", headline: `Schema Integrity · ${schemaStatus}`, details: blocked ?? "" };
  return {
    tone: "passed",
    headline:
      checkCount > 0
        ? `${plural(checkCount, "validator check", "validator checks")} passed`
        : "All validators passed",
    details: details([blocked ?? ""]),
  };
};
