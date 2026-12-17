import { beforeEach, describe, expect, it, vi } from "vitest";

import { runCheckDefinitionFromApi } from "@/entities/checks/api/run-check-definition-from-api";

import { runCheckDefinition } from "./run-check-definition";

vi.mock("@/entities/checks/api/run-check-definition-from-api");

describe("runCheckDefinition", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("returns the ID of the task that runs the check", async () => {
    // GIVEN
    vi.mocked(runCheckDefinitionFromApi).mockResolvedValue({
      data: { CoreCheckDefinitionRun: { ok: true, task: { id: "task-1" } } },
    } as any);

    // WHEN
    const result = await runCheckDefinition({
      branchName: "branch-1",
      checkDefinitionId: "check-1",
      targetNodeIds: ["node-a"],
    });

    // THEN
    expect(result).toEqual({ taskId: "task-1" });
    expect(runCheckDefinitionFromApi).toHaveBeenCalledWith({
      branchName: "branch-1",
      checkDefinitionId: "check-1",
      targetNodeIds: ["node-a"],
    });
  });

  it("raises the message the backend gave", async () => {
    // GIVEN
    vi.mocked(runCheckDefinitionFromApi).mockResolvedValue({
      data: { CoreCheckDefinitionRun: null },
      errors: [{ message: "Unable to find the check definition" }, { message: "Second error" }],
    } as any);

    // WHEN
    const result = runCheckDefinition({ branchName: "branch-1", checkDefinitionId: "check-1" });

    // THEN
    await expect(result).rejects.toThrow("Unable to find the check definition; Second error");
  });

  it("raises an error when no task comes back", async () => {
    // GIVEN
    vi.mocked(runCheckDefinitionFromApi).mockResolvedValue({
      data: { CoreCheckDefinitionRun: { ok: true, task: null } },
    } as any);

    // WHEN
    const result = runCheckDefinition({ branchName: "branch-1", checkDefinitionId: "check-1" });

    // THEN
    await expect(result).rejects.toThrow("No task returned");
  });
});
