import { useQueryState } from "nuqs";
import { Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { ReactAriaRouterProvider } from "@/app/providers/react-aria-router-provider";

import { QSP } from "@/shared/config/qsp";

import { ThemeProvider } from "@/entities/config/ui/theme-provider";
import { AddComment } from "@/entities/proposed-changes/ui/conversations/add-comment";
import { AccountMenu } from "@/entities/user-profile/ui/account-menu";

import { render } from "../../../../../tests/components/render";
import { pathToString, resolveLoginRedirect } from "./login-redirect";

const initialUrl = window.location.href;
afterEach(() => {
  window.history.replaceState(null, "", initialUrl);
});

function LoginDestination() {
  const location = useLocation();
  return (
    <output>
      {pathToString(resolveLoginRedirect(location, new URLSearchParams(location.search)))}
    </output>
  );
}

function LoginLinks() {
  const [branch, setBranch] = useQueryState(QSP.BRANCH);
  return (
    <>
      <button type="button" onClick={() => setBranch(branch ? null : "work")}>
        Switch
      </button>
      <AddComment onSubmit={vi.fn()} />
      <AccountMenu />
    </>
  );
}

test.each([
  ["Login", "", "&branch=work"],
  ["Login", "&branch=old", ""],
  ["Log in", "", "&branch=work"],
  ["Log in", "&branch=old", ""],
])(
  'returns to the latest shallow selection from %s with initial search suffix "%s"',
  async (label, before, after) => {
    const path = "/proposed-changes/id?filter=a&filter=b&at=2025-01-02";
    window.history.replaceState(null, "", path + before + "#comment");
    const page = await render(
      <ReactAriaRouterProvider>
        <ThemeProvider>
          <Routes>
            <Route path="/login" element={<LoginDestination />} />
            <Route path="/proposed-changes/id" element={<LoginLinks />} />
          </Routes>
        </ThemeProvider>
      </ReactAriaRouterProvider>
    );

    await page.getByRole("button", { name: "Switch" }).click();
    await expect.poll(() => window.location.pathname + window.location.search).toBe(path + after);
    await page.getByRole("link", { name: label }).click();
    await expect.element(page.getByRole("status")).toHaveTextContent(path + after + "#comment");
  }
);
