import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { TaskRunScopeNotice } from "@/entities/tasks/ui/task-run-scope-notice";

import { render } from "../../../../tests/components/render";

describe("TaskRunScopeNotice", () => {
  beforeEach(() => {
    // Only Date is faked, so the relative dates are fixed while the tooltip timers still run.
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-02T12:00:00Z"));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  test("renders nothing when the list is not limited to a flow or a period", async () => {
    // GIVEN
    const limits = { workflow: undefined, since: undefined, until: undefined };

    // WHEN
    const component = await render(<TaskRunScopeNotice {...limits} onClear={() => {}} />);

    // THEN
    await expect.element(component.getByTestId("task-run-scope")).not.toBeInTheDocument();
  });

  test("names the flow and the start of the period the list is limited to", async () => {
    // GIVEN
    const limits = { workflow: "clean-up-deadlocks", since: "2026-12-01T12:00:00+00:00" };

    // WHEN
    const component = await render(<TaskRunScopeNotice {...limits} onClear={() => {}} />);

    // THEN
    // Flex gaps, not spaces, separate the parts of the notice.
    expect(component.getByTestId("task-run-scope").element().textContent).toBe(
      "Runsof clean-up-deadlockssince 1 day agoClear"
    );
  });

  test("names the start and the end of the period when the list has both", async () => {
    // GIVEN
    const limits = {
      workflow: "clean-up-deadlocks",
      since: "2026-12-01T12:00:00+00:00",
      until: "2026-12-02T10:00:00+00:00",
    };

    // WHEN
    const component = await render(<TaskRunScopeNotice {...limits} onClear={() => {}} />);

    // THEN
    expect(component.getByTestId("task-run-scope").element().textContent).toBe(
      "Runsof clean-up-deadlocksfrom 1 day agoto about 2 hours agoClear"
    );
  });

  test("clears the limits when the operator presses Clear", async () => {
    // GIVEN
    const onClear = vi.fn();
    const component = await render(
      <TaskRunScopeNotice workflow="clean-up-deadlocks" onClear={onClear} />
    );

    // WHEN
    await component.getByRole("button", { name: "Clear" }).click();

    // THEN
    expect(onClear).toHaveBeenCalledOnce();
  });
});
