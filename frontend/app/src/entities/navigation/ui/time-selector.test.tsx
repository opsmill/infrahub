import { Link } from "react-router";
import { afterEach, describe, expect, test } from "vitest";

import { store } from "@/shared/stores";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { TimeFrameSelector } from "@/entities/navigation/ui/time-selector";

import { render } from "../../../../tests/components/render";

const historicUrl = "/branches?at=2025-01-02T03%3A04%3A00.000Z";

function TimeNavigation() {
  const href = useAppHref();

  return (
    <>
      <TimeFrameSelector />
      <Link to={href("/branches")}>Branches</Link>
      <Link to={historicUrl}>History</Link>
    </>
  );
}

describe("TimeFrameSelector", () => {
  const initialUrl = window.location.href;

  afterEach(() => {
    window.history.replaceState({}, "", initialUrl);
    store.set(datetimeAtom, null);
  });

  test("updates links when navigation enters a historical view without remounting", async () => {
    // GIVEN
    window.history.replaceState({}, "", "/");
    const page = await render(<TimeNavigation />);

    // WHEN
    await page.getByRole("link", { name: "History" }).click();

    // THEN
    const branches = page.getByRole("link", { name: "Branches" });
    await expect.element(branches).toHaveAttribute("href", historicUrl);
    await expect
      .poll(() => store.get(datetimeAtom)?.toISOString())
      .toBe("2025-01-02T03:04:00.000Z");

    window.history.back();
    await expect.element(branches).toHaveAttribute("href", "/branches");
    await expect.poll(() => store.get(datetimeAtom)).toBeNull();

    window.history.forward();
    await expect.element(branches).toHaveAttribute("href", historicUrl);
    await expect
      .poll(() => store.get(datetimeAtom)?.toISOString())
      .toBe("2025-01-02T03:04:00.000Z");
  });

  test("clears the date from links when returning to the live view", async () => {
    // GIVEN
    window.history.replaceState({}, "", historicUrl);
    const page = await render(<TimeNavigation />);
    const branches = page.getByRole("link", { name: "Branches" });
    await expect.element(branches).toHaveAttribute("href", historicUrl);

    // WHEN
    await page.getByTestId("reset-timeframe-selector").click();

    // THEN
    await expect.element(branches).toHaveAttribute("href", "/branches");
    await expect.poll(() => window.location.search).toBe("");
  });
});
