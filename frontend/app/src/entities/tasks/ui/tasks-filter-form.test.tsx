import { describe, expect, test, vi } from "vitest";

import type { FormFieldValue } from "@/shared/components/form/type";

import { TasksFilterForm } from "@/entities/tasks/ui/tasks-filter-form";

import { render } from "../../../../tests/components/render";

describe("TasksFilterForm", () => {
  test("submits the workflow type the operator picks", async () => {
    // GIVEN
    const onSubmit = vi.fn<(data: Record<string, FormFieldValue>) => void>();
    const component = await render(<TasksFilterForm filters={[]} onSubmit={onSubmit} />);

    // WHEN
    await component.getByLabelText("Workflow type").click();
    await component.getByRole("option", { name: "Internal" }).click();
    await component.getByRole("button", { name: "Apply filters" }).click();

    // THEN
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(onSubmit.mock.calls[0]?.[0].workflow_type?.value).toBe("INTERNAL");
  });

  test("keeps the workflow type that is already in the filters", async () => {
    // GIVEN
    const onSubmit = vi.fn<(data: Record<string, FormFieldValue>) => void>();
    const component = await render(
      <TasksFilterForm
        filters={[{ name: "workflow_type__value", value: "INTERNAL" }]}
        onSubmit={onSubmit}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Apply filters" }).click();

    // THEN
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(onSubmit.mock.calls[0]?.[0].workflow_type?.value).toBe("INTERNAL");
  });
});
