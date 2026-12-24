import { describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { TargetGroupRunButton, type TargetGroupRunButtonCopy } from "./target-group-run-button";

const copy: TargetGroupRunButtonCopy = {
  optionsLabel: "Run options",
  allTargetsDescription: "Run for all members of the target group",
  selectedTargetsDescription: "Choose specific members of the target group",
  submitLabel: "Run now",
};

describe("TargetGroupRunButton", () => {
  test("explains why the run is not available", async () => {
    // GIVEN
    const onRun = vi.fn();
    const component = await render(
      <TargetGroupRunButton
        groupId="fabrics-id"
        copy={copy}
        isPending={false}
        isDisabled
        disabledReason="You may not run this"
        onRun={onRun}
      />
    );
    await initPointerTracking(component.locator);
    const button = component.getByRole("button", { name: "Run" });

    // WHEN
    await button.hover();

    // THEN
    await expect
      .element(component.getByRole("tooltip", { name: "You may not run this" }))
      .toBeVisible();
    await button.click({ force: true });
    expect(component.getByRole("menuitem", { name: "All targets" }).query()).toBeNull();
    expect(onRun).not.toHaveBeenCalled();
    await userEvent.unhover(button);
  });
});
