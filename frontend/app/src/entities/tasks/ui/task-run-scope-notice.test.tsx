import { describe, expect, test, vi } from "vitest";

import { TaskRunScopeNotice } from "@/entities/tasks/ui/task-run-scope-notice";

import { render } from "../../../../tests/components/render";

describe("TaskRunScopeNotice", () => {
  test("renders nothing when the list is not limited to a flow or a period", async () => {
    const component = await render(<TaskRunScopeNotice onClear={() => {}} />);

    await expect.element(component.getByTestId("task-run-scope")).not.toBeInTheDocument();
  });

  test("names the flow and the start of the period the list is limited to", async () => {
    const component = await render(
      <TaskRunScopeNotice
        workflow="clean-up-deadlocks"
        since="2026-12-01T10:00:00+00:00"
        onClear={() => {}}
      />
    );

    await expect.element(component.getByText("clean-up-deadlocks")).toBeVisible();
    await expect.element(component.getByText("since", { exact: false })).toBeVisible();
  });

  test("clears the limits when the operator presses Clear", async () => {
    const onClear = vi.fn();
    const component = await render(
      <TaskRunScopeNotice workflow="clean-up-deadlocks" onClear={onClear} />
    );

    await component.getByRole("button", { name: "Clear" }).click();

    expect(onClear).toHaveBeenCalledOnce();
  });
});
