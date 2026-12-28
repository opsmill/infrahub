import { Link } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAppHref } from "@/shared/routing/use-app-href";

import { TimeFrameSelector } from "@/entities/navigation/ui/time-selector";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";

import { render } from "../../../../tests/components/render";

vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const historicUrl = "/branches?at=2025-01-02T03%3A04%3A00.123456Z";

function TimeNavigation() {
  const href = useAppHref();
  const { data } = useObjectsCount({ objectKind: "BuiltinTag" });

  return (
    <>
      <TimeFrameSelector />
      <output>{data}</output>
      <Link to={href("/branches")}>Branches</Link>
      <Link to={historicUrl}>History</Link>
    </>
  );
}

describe("TimeFrameSelector", () => {
  const initialUrl = window.location.href;

  beforeEach(() => {
    vi.mocked(getObjectsCount).mockImplementation(async ({ atDate }) => (atDate ? 1 : 0));
  });

  afterEach(() => {
    vi.mocked(getObjectsCount).mockReset();
    window.history.replaceState({}, "", initialUrl);
  });

  test("ignores an invalid time in both links and queries", async () => {
    window.history.replaceState({}, "", "/branches?at=invalid");
    const page = await render(<TimeNavigation />);

    await expect
      .element(page.getByRole("link", { name: "Branches" }))
      .toHaveAttribute("href", "/branches");
    await expect.element(page.getByRole("status")).toHaveTextContent("0");
    expect(getObjectsCount).toHaveBeenCalledWith(expect.objectContaining({ atDate: null }));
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
    await expect.element(page.getByRole("status")).toHaveTextContent("1");

    window.history.back();
    await expect.element(branches).toHaveAttribute("href", "/branches");
    await expect.element(page.getByRole("status")).toHaveTextContent("0");

    window.history.forward();
    await expect.element(branches).toHaveAttribute("href", historicUrl);
    await expect.element(page.getByRole("status")).toHaveTextContent("1");
  });

  test("clears the date from links when returning to the live view", async () => {
    // GIVEN
    window.history.replaceState({}, "", historicUrl);
    const page = await render(<TimeNavigation />);
    const branches = page.getByRole("link", { name: "Branches" });
    await expect.element(branches).toHaveAttribute("href", historicUrl);

    await expect.element(page.getByRole("status")).toHaveTextContent("1");
    expect(getObjectsCount).toHaveBeenCalledTimes(1);
    expect(getObjectsCount).toHaveBeenCalledWith(
      expect.objectContaining({ atDate: new Date("2025-01-02T03:04:00.123Z") })
    );

    // WHEN
    await page.getByTestId("reset-timeframe-selector").click();

    // THEN
    await expect.element(branches).toHaveAttribute("href", "/branches");
    await expect.element(page.getByRole("status")).toHaveTextContent("0");
    await expect.poll(() => window.location.search).toBe("");
  });
});
