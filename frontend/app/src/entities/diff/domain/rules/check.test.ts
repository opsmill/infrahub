import { describe, expect, test } from "vitest";

import type { ValidatorKind } from "@/entities/diff/domain/model/check";

import { generateArtifactValidator, generateOtherValidator } from "../../../../../tests/fake/check";
import {
  canRetry,
  categoryOf,
  checkTypesRunBy,
  checkTypesToRun,
  failedCountOf,
  hasFailedToRun,
  needsAttentionFirst,
} from "./check";

describe("check rules", () => {
  test("counts no failure for a data check that runs, because it runs as a whole", () => {
    // GIVEN
    const validator = generateOtherValidator("CoreDataValidator", {
      state: { value: "in_progress" },
      failed_checks: { count: 2 },
    });

    // WHEN
    const failed = failedCountOf(validator);

    // THEN
    expect(failed).toBe(0);
  });

  test("keeps the failures of an artifact definition while one of its artifacts renders again", () => {
    // GIVEN
    const validator = generateArtifactValidator({
      state: { value: "in_progress" },
      failed_checks: { count: 2 },
    });

    // WHEN
    const failed = failedCountOf(validator);

    // THEN
    expect(failed).toBe(2);
  });

  test("leaves out of the failures of an artifact definition the artifacts that render and have no result yet", () => {
    // GIVEN
    const validator = generateArtifactValidator({
      state: { value: "in_progress" },
      failed_checks: { count: 5 },
      unknown_checks: { count: 3 },
    });

    // WHEN
    const failed = failedCountOf(validator);

    // THEN
    expect(failed).toBe(2);
  });

  test("says a validator failed to run only once it finished without passing and without a failed check", () => {
    // GIVEN
    const validator = generateOtherValidator("CoreUserValidator", {
      conclusion: { value: "failure" },
      failed_checks: { count: 0 },
    });

    // WHEN
    const failedToRun = hasFailedToRun(validator);
    const passedToo = hasFailedToRun({ ...validator, conclusion: { value: "success" } });
    const stillRunning = hasFailedToRun({ ...validator, state: { value: "in_progress" } });

    // THEN
    expect(failedToRun).toBe(true);
    expect(passedToo).toBe(false);
    expect(stillRunning).toBe(false);
  });

  test("does not retry a validator that is still running", () => {
    // GIVEN
    const validator = generateArtifactValidator({ state: { value: "queued" } });

    // WHEN
    const retryable = canRetry(validator);

    // THEN
    expect(retryable).toBe(false);
  });

  test("lists validators that failed or run before the ones that passed, keeping their order", () => {
    // GIVEN
    const passed = generateArtifactValidator({ id: "passed", conclusion: { value: "success" } });
    const failed = generateArtifactValidator({ id: "failed" });
    const running = generateArtifactValidator({ id: "running", state: { value: "in_progress" } });

    // WHEN
    const ordered = needsAttentionFirst([passed, failed, running]);

    // THEN
    expect(ordered.map((v) => v.id)).toEqual(["failed", "running", "passed"]);
  });

  test("asks for the user-defined checks only, since they also run the repository checks", () => {
    // GIVEN
    const kinds: ValidatorKind[] = [
      "CoreRepositoryValidator",
      "CoreUserValidator",
      "CoreUserValidator",
      "CoreDataValidator",
    ];

    // WHEN
    const checkTypes = checkTypesToRun(kinds);

    // THEN
    expect(checkTypes).toEqual(["USER", "DATA"]);
  });

  test("counts the user-defined checks among what a repository request runs, since both run together", () => {
    // GIVEN
    const checkType = "REPOSITORY";

    // WHEN
    const checkTypes = checkTypesRunBy(checkType);

    // THEN
    expect(checkTypes).toEqual(["USER", "REPOSITORY"]);
  });

  test("puts a validator of a type this page does not know under System checks", () => {
    // GIVEN
    const kind = "CoreFutureValidator";

    // WHEN
    const category = categoryOf(kind);

    // THEN
    expect(category?.id).toBe("system");
    expect(categoryOf("CoreGeneratorValidator")?.id).toBe("generators");
  });
});
