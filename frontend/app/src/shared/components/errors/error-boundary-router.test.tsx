import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { render } from "vitest-browser-react";

import { loadNewVersion } from "@/shared/utils/load-new-version";

import { ErrorBoundaryRouter } from "./error-boundary-router";

vi.mock("@/shared/utils/load-new-version");

// The shared render helper already contains a router, and React Router does not allow a second one inside it.
const renderPageWithMissingFile = () =>
  render(
    <RouterProvider
      router={createMemoryRouter([
        {
          path: "/",
          errorElement: <ErrorBoundaryRouter />,
          lazy: () => Promise.reject(new TypeError("Failed to fetch dynamically imported module")),
        },
      ])}
    />
  );

describe("ErrorBoundaryRouter", () => {
  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  test("shows the loading screen instead of the error page while the new version loads", async () => {
    // GIVEN
    vi.mocked(loadNewVersion).mockResolvedValue(true);

    // WHEN
    const component = await renderPageWithMissingFile();

    // THEN
    await expect.element(component.getByText("Loading...")).toBeVisible();
    await expect
      .element(component.getByText("Uh-oh, something went wrong"))
      .not.toBeInTheDocument();
  });

  test("shows the error page when there is no new version to load", async () => {
    // GIVEN
    vi.mocked(loadNewVersion).mockResolvedValue(false);

    // WHEN
    const component = await renderPageWithMissingFile();

    // THEN
    await expect.element(component.getByText("Uh-oh, something went wrong")).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Refresh" })).toBeVisible();
  });

  test("cancels the check for a new version when the user leaves the page", async () => {
    // GIVEN
    vi.mocked(loadNewVersion).mockReturnValue(new Promise(() => {}));
    const component = await renderPageWithMissingFile();
    await expect.element(component.getByText("Loading...")).toBeVisible();
    const signal = vi.mocked(loadNewVersion).mock.lastCall?.[0];

    // WHEN
    await component.unmount();

    // THEN
    expect(signal?.aborted).toBe(true);
  });
});
