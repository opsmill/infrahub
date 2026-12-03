import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { useGetTaskCount } from "@/entities/tasks/ui/queries/get-task-count.query";

import { render } from "../../../tests/components/render";
import { Component as TaskOverviewPage } from "./index";

vi.mock("@/entities/tasks/ui/queries/get-task-count.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetTaskCount: vi.fn(),
}));

vi.mock("@/entities/tasks/ui/task-items", () => ({
  TaskItems: () => null,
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
    error: null,
    isPending: false,
    isPlaceholderData,
  } as unknown as ReturnType<typeof useGetTaskCount>);
};

describe("TaskOverviewPage", () => {
  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
  });

  test("shows the task count in the title badge", async () => {
    // GIVEN
    respondWith({ count: 42, isPlaceholderData: false });

    // WHEN
    const component = await render(<TaskOverviewPage />);

    // THEN
    await expect.element(component.getByText("Task Overview")).toBeVisible();
    await expect.element(component.getByText("42", { exact: true })).toBeVisible();
  });

  test("hides the count of the previous filters while the new count loads", async () => {
    // GIVEN
    respondWith({ count: 42, isPlaceholderData: true });

    // WHEN
    const component = await render(<TaskOverviewPage />);

    // THEN
    await expect.element(component.getByText("Task Overview")).toBeVisible();
    await expect.element(component.getByText("42", { exact: true })).not.toBeInTheDocument();
  });
});
