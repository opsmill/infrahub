import { Route, Routes } from "react-router";
import { afterEach, describe, expect, test } from "vitest";

import { render } from "../../../../tests/components/render";
import { NavigateKeepingSearch } from "./navigate-keeping-search";

describe("NavigateKeepingSearch", () => {
  const initialPath = window.location.pathname;

  afterEach(() => {
    window.history.replaceState(null, "", initialPath);
  });

  test("replaces a sub-path with another and keeps the query parameters and the hash", async () => {
    // GIVEN
    window.history.replaceState(
      null,
      "",
      "/branches/add-serial/old-tab?schema_change=change-1#top"
    );

    // WHEN
    const component = await render(
      <Routes>
        <Route path="/branches/:branchName">
          <Route path="old-tab" element={<NavigateKeepingSearch to="../new-tab" />} />
          <Route path="new-tab" element={<p>New tab</p>} />
        </Route>
      </Routes>
    );

    // THEN
    await expect.element(component.getByText("New tab")).toBeVisible();
    expect(window.location.pathname).toBe("/branches/add-serial/new-tab");
    expect(window.location.search).toBe("?schema_change=change-1");
    expect(window.location.hash).toBe("#top");
  });

  test("replaces a page with an absolute path and keeps the query parameters", async () => {
    // GIVEN
    window.history.replaceState(null, "", "/old-page?branch=schema-edits&schema_change=change-2");

    // WHEN
    const component = await render(
      <Routes>
        <Route path="/old-page" element={<NavigateKeepingSearch to="/new-page" />} />
        <Route path="/new-page" element={<p>New page</p>} />
      </Routes>
    );

    // THEN
    await expect.element(component.getByText("New page")).toBeVisible();
    expect(window.location.pathname).toBe("/new-page");
    expect(window.location.search).toBe("?branch=schema-edits&schema_change=change-2");
  });
});
