import { describe, expect, test } from "vitest";
import { userEvent } from "vitest/browser";

import { InlineDisplay } from "@/shared/components/display/inline-display";

import { render } from "../../../../tests/components/render";

const ITEMS = ["alpha", "bravo", "charlie", "delta"];

const renderItem = (item: string | Record<string, string>) =>
  typeof item === "string" ? <span key={item}>{item}</span> : null;

describe("InlineDisplay", () => {
  test("keeps the list open after a click when the pointer leaves the count", async () => {
    // GIVEN
    const component = await render(
      <div>
        <InlineDisplay items={ITEMS} render={renderItem} maxDisplay={2} />
        <p>elsewhere</p>
      </div>
    );
    const count = component.getByRole("button", { name: "Show 2 more" });
    await userEvent.hover(count);
    await expect.element(component.getByText("delta")).toBeVisible();
    await count.click();

    // WHEN
    await userEvent.hover(component.getByText("elsewhere"));
    await new Promise((resolve) => setTimeout(resolve, 400));

    // THEN
    await expect.element(component.getByText("delta")).toBeVisible();
  });

  test("opens the list without following a link around the count", async () => {
    // GIVEN
    const startPath = window.location.pathname;
    const component = await render(
      <a href="/row-destination">
        <InlineDisplay items={ITEMS} render={renderItem} maxDisplay={2} />
      </a>
    );

    // WHEN
    await component.getByRole("button", { name: "Show 2 more" }).click();

    // THEN
    await expect.element(component.getByText("delta")).toBeVisible();
    expect(window.location.pathname).toBe(startPath);
  });
});
