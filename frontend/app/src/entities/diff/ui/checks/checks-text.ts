import { formatNumberDisplay } from "@/shared/utils/number";

import type { CheckItem, ValidatorItem, ValidatorKind } from "@/entities/diff/domain/model/check";

export const KIND_LABELS: Record<ValidatorKind, string> = {
  CoreArtifactValidator: "Artifact",
  CoreDataValidator: "Data",
  CoreSchemaValidator: "Schema",
  CoreGeneratorValidator: "Generator",
  CoreRepositoryValidator: "Repository",
  CoreUserValidator: "User",
};

/** Only artifact checks can retry or run some of their checks; the other types run as a whole. */
export const RUN_KIND_DESCRIPTIONS: Record<ValidatorKind, string> = {
  CoreArtifactValidator: "Renders the artifacts that this branch changes, as the pipeline does",
  CoreGeneratorValidator: "Runs all generator checks again",
  CoreUserValidator: "Runs all user-defined checks and repository checks again",
  CoreRepositoryValidator: "Runs all repository checks and user-defined checks again",
  CoreDataValidator: "Runs the data integrity check again",
  CoreSchemaValidator: "Runs the schema integrity check again",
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

export const checkNameOf = (check: CheckItem) =>
  check.name?.value ?? check.display_label ?? check.id;

/** An artifact check is named "<artifact name>: <target>", and its card belongs to the artifact already. */
export const targetOf = (check: CheckItem) => {
  const name = checkNameOf(check);
  const separator = name.indexOf(": ");
  return check.__typename === "CoreArtifactCheck" && separator > 0
    ? name.slice(separator + 2)
    : name;
};

export const sumOf = <T>(items: T[], fn: (item: T) => number) =>
  items.reduce((total, item) => total + fn(item), 0);

export const formatCount = formatNumberDisplay;

export const plural = (n: number, one: string, many: string) =>
  `${formatCount(n)} ${n === 1 ? one : many}`;

export type BannerTone = "none" | "failed" | "running" | "passed";

/** The headline and the one detail line of the summary banner, from the state of the checks. */
export const bannerText = ({
  checkCount,
  failedByCategory,
  retryingCount,
  waitingCount,
  isStarting,
  isRunning,
  blocked,
}: {
  checkCount: number;
  failedByCategory: { label: string; count: number }[];
  retryingCount: number;
  waitingCount: number;
  isStarting: boolean;
  isRunning: boolean;
  blocked?: string;
}): { tone: BannerTone; headline: string; details: string } => {
  const failed = sumOf(failedByCategory, (g) => g.count);
  const status = isStarting
    ? "Starting the requested checks…"
    : retryingCount > 0
      ? `Retrying ${plural(retryingCount, "check", "checks")}…`
      : waitingCount > 0
        ? `${plural(waitingCount, "failure", "failures")} can be retried when ${waitingCount === 1 ? "its check finishes" : "their checks finish"}`
        : "";
  const breakdown = failedByCategory.map((g) => `${g.label}: ${formatCount(g.count)}`).join(", ");
  const details = (parts: string[]) => parts.filter(Boolean).join(" · ");

  if (checkCount === 0) {
    return {
      tone: "none",
      headline: "No checks have run yet",
      details: details([blocked ?? "Run all to start the checks"]),
    };
  }
  if (failed > 0) {
    return {
      tone: "failed",
      headline: `${plural(failed, "check", "checks")} failed`,
      details: details([breakdown, status, blocked ?? ""]),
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
    headline: `All ${plural(checkCount, "check", "checks")} passed`,
    details: details([blocked ?? ""]),
  };
};
