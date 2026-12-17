import { describe, expect, test } from "vitest";

import type { CheckType } from "@/shared/api/graphql/generated/types";

import { generateArtifactValidator, generateOtherValidator } from "../../../../../tests/fake/check";
import {
  canRetry,
  categoryOf,
  checkTypeOf,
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

  test("asks for the user-defined and the repository checks separately, once each", () => {
    // GIVEN
    const requested: CheckType[] = ["REPOSITORY", "USER", "USER", "DATA"];

    // WHEN
    const checkTypes = checkTypesToRun(requested);

    // THEN
    expect(checkTypes).toEqual(["REPOSITORY", "USER", "DATA"]);
  });

  test("runs the repository tests with their own check type, not with the repository checks", () => {
    // GIVEN
    const validators = [
      generateOtherValidator("CoreRepositoryValidator", {
        display_label: "Repository Tests Validator",
      }),
      generateOtherValidator("CoreRepositoryValidator", {
        display_label: "Repository Validator: infra-repo",
      }),
    ];

    // WHEN
    const checkTypes = validators.map(checkTypeOf);

    // THEN
    expect(checkTypes).toEqual(["TEST", "REPOSITORY"]);
  });

  test("runs only the repository checks for a repository request, not the user-defined checks", () => {
    // GIVEN
    const checkType = "REPOSITORY";

    // WHEN
    const checkTypes = checkTypesRunBy(checkType);

    // THEN
    expect(checkTypes).toEqual(["REPOSITORY"]);
  });

  test("runs only the user-defined checks for a user-defined request, not the repository checks", () => {
    // GIVEN
    const checkType = "USER";

    // WHEN
    const checkTypes = checkTypesRunBy(checkType);

    // THEN
    expect(checkTypes).toEqual(["USER"]);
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
