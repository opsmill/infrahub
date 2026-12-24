import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { QSP } from "@/shared/config/qsp";

import { useGetTaskCount } from "@/entities/tasks/ui/queries/get-task-count.query";
import { TasksTabs } from "@/entities/tasks/ui/tasks-tabs";

import { render } from "../../../../tests/components/render";

vi.mock("@/entities/tasks/ui/queries/get-task-count.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetTaskCount: vi.fn(),
}));

const respondWith = ({
  count,
  isPlaceholderData,
}: {
  count: number;
  isPlaceholderData: boolean;
}) => {
  vi.mocked(useGetTaskCount).mockReturnValue({
    data: count,
    isPending: false,
    isPlaceholderData,
  } as unknown as ReturnType<typeof useGetTaskCount>);
};

describe("TasksTabs", () => {
  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("shows the task count on the Tasks tab", async () => {
    // GIVEN
    respondWith({ count: 42, isPlaceholderData: false });

    // WHEN
    const component = await render(<TasksTabs />);

    // THEN
    await expect
      .element(component.getByRole("link", { name: /^Tasks/ }))
      .toHaveTextContent("Tasks42");
  });

  test("hides the count of the previous filters while the new count loads", async () => {
    // GIVEN
    respondWith({ count: 42, isPlaceholderData: true });

    // WHEN
    const component = await render(<TasksTabs />);

    // THEN
    await expect.element(component.getByRole("link", { name: /^Tasks/ })).toBeVisible();
    await expect.element(component.getByText("42", { exact: true })).not.toBeInTheDocument();
  });

  test("counts the tasks that match the filters of the list", async () => {
    // GIVEN
    const filters = [{ name: "workflow_type__value", value: "INTERNAL" }];
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}?${QSP.FILTER}=${encodeURIComponent(JSON.stringify(filters))}`
    );
    respondWith({ count: 7, isPlaceholderData: false });

    // WHEN
    const component = await render(<TasksTabs />);

    // THEN
    await expect
      .element(component.getByRole("link", { name: /^Tasks/ }))
      .toHaveTextContent("Tasks7");
    expect(useGetTaskCount).toHaveBeenCalledWith(
      expect.objectContaining({ workflowType: ["INTERNAL"] }),
      expect.anything()
    );
  });
});
