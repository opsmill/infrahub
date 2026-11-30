import { describe, expect, it } from "vitest";

import { isArtifactCheckWorkflow } from "./is-artifact-check-workflow";

describe("isArtifactCheckWorkflow", () => {
  it.each(["git-repository-check-artifact-create", "artifacts-generation-validation"])(
    "accepts %s",
    (workflow) => {
      expect(isArtifactCheckWorkflow(workflow)).toBe(true);
    }
  );

  it.each(["webhook-send", "artifact-generate", null, undefined])("rejects %s", (workflow) => {
    expect(isArtifactCheckWorkflow(workflow)).toBe(false);
  });
});
