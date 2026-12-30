import { describe, expect, test } from "vitest";

import { generateArtifactCheck } from "../../../../../tests/fake/check";
import {
  bannerText,
  messagePreviewOf,
  RUN_TEXTS,
  type RunTextScope,
  targetOf,
} from "./checks-text";

const IDLE = {
  hasValidators: true,
  checkCount: 8,
  failedByCategory: [],
  failedToRunLabels: [],
  retryingCount: 0,
  waitingCount: 0,
  isStarting: false,
  isRunning: false,
};

describe("bannerText", () => {
  test("names the failed checks by category, then what is starting", () => {
    // GIVEN
    const state = {
      ...IDLE,
      failedByCategory: [
        { label: "Artifacts", count: 4 },
        { label: "Generators", count: 1 },
      ],
      isStarting: true,
    };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "failed",
      headline: "5 checks failed",
      details: "Artifacts: 4, Generators: 1 · Starting the requested checks…",
    });
  });

  test("says the checks are running when a retry fixed every failure but has not finished", () => {
    // GIVEN
    const state = { ...IDLE, retryingCount: 3, isRunning: true };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "running",
      headline: "Checks are running",
      details: "Retrying 3 checks…",
    });
  });

  test("counts the passed checks, not the validators, when nothing failed or runs", () => {
    // GIVEN
    const state = IDLE;

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({ tone: "passed", headline: "8 checks passed", details: "" });
  });

  test("tells a visitor who is not signed in why nothing can run", () => {
    // GIVEN
    const state = {
      ...IDLE,
      hasValidators: false,
      checkCount: 0,
      blocked: "Sign in to run checks",
    };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "none",
      headline: "No validators have run yet",
      details: "Sign in to run checks",
    });
  });

  test("says the requested checks are starting on a proposed change that has none yet", () => {
    // GIVEN
    const state = { ...IDLE, hasValidators: false, checkCount: 0, isStarting: true };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "running",
      headline: "No validators have run yet",
      details: "Starting the requested checks…",
    });
  });

  test("says a check failed to run, not that every check passed, when it recorded no failed check", () => {
    // GIVEN
    const state = { ...IDLE, failedToRunLabels: ["Run all user-defined checks"] };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "failed",
      headline: "1 check failed to run",
      details: "Run all user-defined checks in its menu runs it again",
    });
  });

  test("names the action that runs again the checks that failed to run when they share it", () => {
    // GIVEN
    const state = {
      ...IDLE,
      failedToRunLabels: ["Run all Generator checks", "Run all Generator checks"],
    };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "failed",
      headline: "2 checks failed to run",
      details: "Run all Generator checks in their menus runs them again",
    });
  });

  test("points to the menu of each check that failed to run when their actions differ", () => {
    // GIVEN
    const state = {
      ...IDLE,
      failedToRunLabels: ["Run all Generator checks", "Run data integrity check"],
    };

    // WHEN
    const banner = bannerText(state);

    // THEN
    expect(banner).toEqual({
      tone: "failed",
      headline: "2 checks failed to run",
      details: "The menu of each check can run it again",
    });
  });
});

const EXPECTED_RUN_TEXTS: [RunTextScope, string, string, string][] = [
  [
    "GENERATOR",
    "Run all Generator checks",
    "Runs all Generator checks again, not only this one",
    "Running all Generator checks again.",
  ],
  [
    "USER",
    "Run all user-defined checks",
    "Runs every user-defined check that this branch affects, not only this one, and can remove the results of checks that it no longer selects",
    "Running all user-defined checks again.",
  ],
  [
    "REPOSITORY",
    "Run all repository checks",
    "Runs all repository checks again, not only the checks of this repository",
    "Running all repository checks again.",
  ],
  [
    "TEST",
    "Run all repository tests",
    "Runs the repository tests again",
    "Running all repository tests again.",
  ],
  [
    "DATA",
    "Run data integrity check",
    "Runs the data integrity check again",
    "Running the data integrity check again.",
  ],
  [
    "group:artifacts",
    "Run all artifact checks",
    "Renders the artifacts that this branch changes, as the pipeline does",
    "Running all artifact checks again.",
  ],
  [
    "group:generators",
    "Run all Generator checks",
    "Runs all Generator checks again",
    "Running all Generator checks again.",
  ],
  [
    "group:user",
    "Run all user-defined checks",
    "Runs every user-defined check that this branch affects, and can remove the results of checks that it no longer selects",
    "Running all user-defined checks again.",
  ],
  [
    "group:system",
    "Run all system checks",
    "Runs the data integrity and repository checks again, plus pre-merge schema checks and repository tests when listed",
    "Running all system checks again.",
  ],
];

describe("RUN_TEXTS", () => {
  test.each(EXPECTED_RUN_TEXTS)(
    "names what the %s action runs in its label, description and notification",
    (scope, label, description, notification) => {
      // GIVEN
      const texts = RUN_TEXTS;

      // WHEN
      const text = texts[scope];

      // THEN
      expect(text).toEqual({ label, description, notification });
    }
  );

  test("gives the texts of every scope that runs a whole check type or a group", () => {
    // GIVEN
    const texts = RUN_TEXTS;

    // WHEN
    const scopes = Object.keys(texts);

    // THEN
    expect(scopes.sort()).toEqual(EXPECTED_RUN_TEXTS.map(([scope]) => scope).sort());
  });

  test("does not say that the user-defined checks and the repository checks run each other", () => {
    // GIVEN
    const texts = RUN_TEXTS;

    // WHEN
    const userTexts = [texts.USER.description, texts["group:user"].description];
    const repositoryTexts = [texts.REPOSITORY.description, texts["group:system"].description];

    // THEN
    for (const text of userTexts) expect(text).not.toMatch(/repositor/i);
    for (const text of repositoryTexts) expect(text).not.toMatch(/user-defined/i);
  });
});

describe("targetOf", () => {
  test("removes only the artifact name, although the artifact and the target names contain the separator", () => {
    // GIVEN
    const check = generateArtifactCheck({ name: { value: "edge: startup: leaf-01: mgmt" } });

    // WHEN
    const target = targetOf(check, "edge: startup");

    // THEN
    expect(target).toBe("leaf-01: mgmt");
  });

  test("keeps the whole name when it does not start with the artifact name", () => {
    // GIVEN
    const check = generateArtifactCheck({ name: { value: "startup_config: leaf-01" } });

    // WHEN
    const targets = [targetOf(check, undefined), targetOf(check, "openconfig")];

    // THEN
    expect(targets).toEqual(["startup_config: leaf-01", "startup_config: leaf-01"]);
  });
});

const LOG_SEPARATOR = "-----------------------";

describe("messagePreviewOf", () => {
  test("shows the message of a user-defined check, not the separator that starts its log", () => {
    // GIVEN
    const message = `${LOG_SEPARATOR}\nMessage: leaf-01 has no platform\nLevel: ERROR\n`;

    // WHEN
    const preview = messagePreviewOf(message);

    // THEN
    expect(preview).toBe("leaf-01 has no platform");
  });

  test("shows the first error of a user-defined check that logged information before it", () => {
    // GIVEN
    const message = [
      LOG_SEPARATOR,
      "Message: Checking 2 interfaces",
      "Level: INFO",
      LOG_SEPARATOR,
      "Message: Ethernet1 has no description",
      "Level: ERROR",
      "Object ID: interface-1",
      LOG_SEPARATOR,
      "Message: Ethernet2 has no description",
      "Level: ERROR",
      "",
    ].join("\n");

    // WHEN
    const preview = messagePreviewOf(message);

    // THEN
    expect(preview).toBe("Ethernet1 has no description");
  });

  test("shows the first information line of a user-defined check that logged no error", () => {
    // GIVEN
    const message = `${LOG_SEPARATOR}\nMessage: Check succesfully completed\nLevel: INFO\n`;

    // WHEN
    const preview = messagePreviewOf(message);

    // THEN
    expect(preview).toBe("Check succesfully completed");
  });

  test("skips the blank line that starts a message written over several lines", () => {
    // GIVEN
    const message = `${LOG_SEPARATOR}\nMessage: \n  leaf-01 has no platform\n  Add one\nLevel: ERROR\n`;

    // WHEN
    const preview = messagePreviewOf(message);

    // THEN
    expect(preview).toBe("leaf-01 has no platform");
  });

  test("shows the first line of a message that is not the log of a user-defined check", () => {
    // GIVEN
    const message = "Failed to render artifact: 'mtu' is undefined\nTemplate: startup.j2";

    // WHEN
    const preview = messagePreviewOf(message);

    // THEN
    expect(preview).toBe("Failed to render artifact: 'mtu' is undefined");
  });
});
