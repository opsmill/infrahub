import { afterEach, describe, expect, test } from "vitest";

import { store } from "@/shared/stores";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { render } from "../../../../tests/components/render";
import { TimeFrameSelector } from "./time-selector";

const initialDate = store.get(datetimeAtom);

afterEach(() => {
  store.set(datetimeAtom, initialDate);
  window.history.replaceState(null, "", window.location.pathname);
});

describe("TimeFrameSelector", () => {
  test("opens the date picker through its named button", async () => {
    // GIVEN
    store.set(datetimeAtom, null);
    const component = await render(<TimeFrameSelector />);

    // WHEN
    await component.getByRole("button", { name: "Select historical time" }).click();

    // THEN
    await expect.element(component.getByRole("dialog")).toBeVisible();
  });

  test("returns to the current time through its named reset button", async () => {
    // GIVEN
    const date = new Date("2026-01-01T12:00:00Z");
    window.history.replaceState(null, "", `?at=${date.toISOString()}`);
    store.set(datetimeAtom, date);
    const component = await render(<TimeFrameSelector />);

    // WHEN
    await component.getByRole("button", { name: "Return to current time" }).click();

    // THEN
    expect(store.get(datetimeAtom)).toBeNull();
    await expect.element(component.getByText("Current view time")).not.toBeInTheDocument();
  });
});
