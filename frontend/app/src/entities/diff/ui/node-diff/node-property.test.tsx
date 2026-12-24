import { expect, test, vi } from "vitest";

import Accordion from "@/shared/components/display/accordion";

import type { DiffProperty } from "@/entities/diff/domain/model/diff-node";

import { render } from "../../../../../tests/components/render";
import { ShowConflictPickerContext } from "./conflict";
import { DiffNodeProperty } from "./node-property";

vi.mock("@/shared/components/display/accordion", () => ({ default: vi.fn(() => null) }));

const value: DiffProperty = {
  property_type: "HAS_VALUE",
  status: "UPDATED",
  path_identifier: null,
  last_changed_at: "2026-12-18T00:00:00Z",
  previous_value: "Old",
  new_value: "New",
  conflict: null,
};

test("renders a property without a conflict as a plain row in a proposed change", async () => {
  // GIVEN
  const property = value;

  // WHEN
  const component = await render(
    <ShowConflictPickerContext value={true}>
      <DiffNodeProperty property={property} status="UPDATED" />
    </ShowConflictPickerContext>
  );

  // THEN
  await expect.element(component.getByText("New")).toBeVisible();
  expect(Accordion).not.toHaveBeenCalled();
});

test("avoids an empty accordion when a branch conflict has no picker", async () => {
  // GIVEN
  const property: DiffProperty = {
    ...value,
    conflict: {
      uuid: "conflict",
      base_branch_action: "UPDATED",
      diff_branch_action: "UPDATED",
      base_branch_changed_at: value.last_changed_at,
      diff_branch_changed_at: value.last_changed_at,
      base_branch_value: "Base",
      diff_branch_value: "New",
    },
  };

  // WHEN
  const component = await render(<DiffNodeProperty property={property} status="UPDATED" />);

  // THEN
  await expect.element(component.getByText("Base")).toBeVisible();
  expect(Accordion).not.toHaveBeenCalled();
});
