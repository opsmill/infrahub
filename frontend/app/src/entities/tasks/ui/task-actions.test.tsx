import { describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { retryTaskFromApi } from "@/entities/tasks/api/retry-task-from-api";
import { TaskActions } from "@/entities/tasks/ui/task-actions";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";

vi.mock("@/entities/tasks/api/retry-task-from-api");
vi.mock("@/entities/tasks/api/cancel-task-from-api");

const retryTaskFromApiMock = vi.mocked(retryTaskFromApi);

const VALIDATOR_PASSED =
  "The artifact checks of this task's validator passed, so there is nothing to retry.";

const refusedRetryTask = {
  id: "task-5",
  title: "Validating generation of artifacts for startup-config",
  state: "COMPLETED",
  available_actions: [
    { action: "RETRY", available: false, unavailability_reason: VALIDATOR_PASSED },
  ],
};

describe("TaskActions", () => {
  test("shows the Retry action when it is available and opens a confirmation", async () => {
    const task = {
      id: "task-1",
      title: "Generate artifact startup-config",
      state: "COMPLETED",
      available_actions: [
        { action: "RETRY", available: true, unavailability_reason: null },
        { action: "CANCEL", available: false, unavailability_reason: "Delivery already settled" },
      ],
    };

    const component = await render(<TaskActions task={task} />);

    const retryButton = component.getByRole("button", { name: "Retry" });
    await expect.element(retryButton).toBeVisible();

    await retryButton.click();

    await expect
      .element(component.getByText('Retry "Generate artifact startup-config" task?'))
      .toBeVisible();
    await expect
      .element(
        component.getByText(
          "This creates a new task with the same settings. The current one stays Completed. Track progress in the new run."
        )
      )
      .toBeVisible();
  });

  test.each([
    {
      workflow: "git-repository-check-artifact-create",
      description:
        "This runs the failed or unfinished artifact check of this task's target again. The current task stays Completed. View the result in the CI Pipeline tab of the proposed change.",
    },
    {
      workflow: "artifacts-generation-validation",
      description:
        "This runs every failed or unfinished artifact check of this task's artifact definition again. The current task stays Completed. View the result in the CI Pipeline tab of the proposed change.",
    },
  ])(
    "describes which artifact checks the retry of a $workflow task runs",
    async ({ workflow, description }) => {
      const task = {
        id: "task-4",
        title: "Validating generation of artifacts for startup-config",
        state: "COMPLETED",
        workflow,
        available_actions: [{ action: "RETRY", available: true, unavailability_reason: null }],
      };

      const component = await render(<TaskActions task={task} />);

      await component.getByRole("button", { name: "Retry" }).click();

      await expect.element(component.getByText(description)).toBeVisible();
    }
  );

  test.each(["git-repository-check-artifact-create", "artifacts-generation-validation"])(
    "explains why the Retry of a %s task is disabled",
    async (workflow) => {
      // GIVEN
      const component = await render(<TaskActions task={{ ...refusedRetryTask, workflow }} />);
      const retryButton = component.getByRole("button", { name: "Retry" });
      await expect.element(retryButton).toBeDisabled();

      // WHEN
      await initPointerTracking(component.locator);
      await retryButton.hover();

      // THEN
      await expect
        .element(component.getByRole("tooltip", { name: VALIDATOR_PASSED }))
        .toBeVisible();
      // Move the pointer off the trigger so the tooltip does not carry into the next test.
      await initPointerTracking(component.locator);
    }
  );

  test("opens no confirmation from the disabled Retry of an artifact check task", async () => {
    // GIVEN
    const component = await render(
      <TaskActions task={{ ...refusedRetryTask, workflow: "artifacts-generation-validation" }} />
    );
    await userEvent.tab();
    await expect.element(component.getByRole("button", { name: "Retry" })).toHaveFocus();

    // WHEN
    await userEvent.keyboard("{Enter}");

    // THEN
    await expect
      .element(component.getByText(`Retry "${refusedRetryTask.title}" task?`))
      .not.toBeInTheDocument();
  });

  test("shows no Retry on a webhook delivery that cannot be retried yet", async () => {
    // GIVEN
    const task = {
      id: "task-6",
      title: "Send webhook for the event node.created",
      state: "RUNNING",
      workflow: "webhook-send",
      available_actions: [
        { action: "RETRY", available: false, unavailability_reason: "Delivery still in progress" },
        { action: "CANCEL", available: true, unavailability_reason: null },
      ],
    };

    // WHEN
    const component = await render(<TaskActions task={task} />);

    // THEN
    await expect.element(component.getByRole("button", { name: "Cancel" })).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  test("shows the Cancel action when it is available and opens a destructive confirmation", async () => {
    const task = {
      id: "task-3",
      title: "Rebase branch ord1-add-upstream",
      state: "SCHEDULED",
      available_actions: [
        { action: "RETRY", available: false, unavailability_reason: "Delivery still in progress" },
        { action: "CANCEL", available: true, unavailability_reason: null },
      ],
    };

    const component = await render(<TaskActions task={task} />);

    const cancelButton = component.getByRole("button", { name: "Cancel" });
    await expect.element(cancelButton).toBeVisible();

    await cancelButton.click();

    await expect
      .element(component.getByText('Cancel "Rebase branch ord1-add-upstream" task?'))
      .toBeVisible();
    await expect.element(component.getByRole("button", { name: "Cancel task" })).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Keep task" })).toBeVisible();
  });

  test("renders no action when the task exposes none", async () => {
    const task = {
      id: "task-2",
      title: "Some non-delivery task",
      state: "COMPLETED",
      available_actions: [],
    };

    const component = await render(<TaskActions task={task} />);

    await expect.element(component.getByRole("button", { name: "Retry" })).not.toBeInTheDocument();
    await expect.element(component.getByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
    expect(retryTaskFromApiMock).not.toHaveBeenCalled();
  });
});
