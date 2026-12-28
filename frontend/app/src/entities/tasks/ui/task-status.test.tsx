import { describe, expect, test, vi } from "vitest";

import { getBranchTaskStatusFromApi } from "@/entities/tasks/api/get-branch-task-status-from-api";

import { renderOnWorkingBranch } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateBranch } from "../../../../tests/fake/branch";
import { TaskStatus } from "./task-status";

vi.mock("@/entities/tasks/api/get-branch-task-status-from-api");

describe("TaskStatus", () => {
  const getBranchTaskStatusFromApiMock = vi.mocked(getBranchTaskStatusFromApi);

  test("renders task status with pulse when tasks are running", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 1 } },
    } as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    const taskButton = component.getByRole("link", { name: "Tasks running on this branch" });
    await expect.element(taskButton).toBeVisible();
    await expect
      .element(taskButton)
      .toHaveAttribute("href", expect.stringContaining(encodeURIComponent("branch__value")));
    await expect
      .element(taskButton)
      .toHaveAttribute("href", expect.stringContaining(encodeURIComponent(branch.name)));
    await expect.element(component.getByTestId("pulse")).toBeVisible();
    await initPointerTracking(component.locator);
    await taskButton.hover();
    await expect
      .element(component.getByRole("tooltip", { name: "Tasks running on this branch" }))
      .toBeVisible();
  });

  test("renders task status without pulse when no tasks are running", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 0 } },
    } as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    const taskButton = component.getByRole("link", { name: "View branch tasks" });
    await expect.element(taskButton).toBeVisible();
    await initPointerTracking(component.locator);
    await taskButton.hover();
    await expect
      .element(component.getByRole("tooltip", { name: "View branch tasks" }))
      .toBeVisible();
    expect(component.getByTestId("pulse").query()).toBeNull();
  });

  test("links to the tasks page with the current branch, not the branch in the URL", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1", is_default: false });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 0 } },
    } as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "View branch tasks" }))
      .toHaveAttribute("href", expect.stringContaining("branch=branch1"));
  });

  test("omits the branch query param when the current branch is the default one", async () => {
    // GIVEN
    const branch = generateBranch({ name: "main", is_default: true });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 0 } },
    } as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "View branch tasks" }))
      .toHaveAttribute("href", expect.not.stringContaining("branch="));
  });

  test("renders error icon with tooltip when query fails", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: null!,
      error: {} as any,
    } as unknown as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "Error checking task status" }))
      .toBeVisible();
  });
});
