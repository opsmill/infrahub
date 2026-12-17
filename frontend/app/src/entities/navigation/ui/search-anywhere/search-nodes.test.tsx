import { describe, expect, test } from "vitest";

import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";

import { render } from "../../../../../tests/components/render";
import { NodeAttribute } from "./search-nodes";

describe("NodeAttribute", () => {
  test("shows a false boolean as a cross, not as an empty value", async () => {
    // GIVEN
    const value = { value: false };

    // WHEN
    const component = await render(
      <NodeAttribute title="Enabled" kind={ATTRIBUTE_KIND.BOOLEAN} value={value} />
    );

    // THEN
    await expect.element(component.getByRole("img", { name: "False" })).toBeInTheDocument();
    expect(component.container.textContent).toBe("Enabled");
  });

  test("shows a number of zero as 0, not as an empty value", async () => {
    // GIVEN
    const value = { value: 0 };

    // WHEN
    const component = await render(
      <NodeAttribute title="Priority" kind={ATTRIBUTE_KIND.NUMBER} value={value} />
    );

    // THEN
    expect(component.container.textContent).toBe("Priority0");
  });

  test("shows an empty text value as a dash", async () => {
    // GIVEN
    const value = { value: "" };

    // WHEN
    const component = await render(
      <NodeAttribute title="Description" kind={ATTRIBUTE_KIND.TEXT} value={value} />
    );

    // THEN
    expect(component.container.textContent).toBe("Description-");
  });
});
