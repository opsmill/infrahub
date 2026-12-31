import { Route, Routes } from "react-router";
import { afterEach, expect, test } from "vitest";

import { render } from "../../../../../tests/components/render";
import { AppRedirect } from "./app-redirect";

const initialUrl = window.location.href;

afterEach(() => {
  window.history.replaceState(null, "", initialUrl);
});

test("replaces an unknown tab with its parent and keeps the initial branch and time", async () => {
  window.history.replaceState(
    null,
    "",
    "/branches/target/bad/tab?branch=work&at=2025-01-01T00:00:00.123456Z&page=2"
  );
  const historyLength = window.history.length;

  await render(
    <Routes>
      <Route path="/branches/:branchName">
        <Route index element={<div>Overview</div>} />
        <Route path="*" element={<AppRedirect to=".." />} />
      </Route>
    </Routes>
  );

  await expect.poll(() => window.location.pathname).toBe("/branches/target");
  expect(window.location.search).toBe("?branch=work&at=2025-01-01T00%3A00%3A00.123456Z");
  expect(window.history.length).toBe(historyLength);
});
