import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import {
  createBrowserRouter,
  Link,
  Route,
  RouterProvider,
  Routes,
  useLocation,
} from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { render as renderBrowser } from "vitest-browser-react";

import { ReactAriaRouterProvider } from "@/app/providers/react-aria-router-provider";

import { QSP } from "@/shared/config/qsp";
import { SelectionNavigationProvider, useSelectionQuery } from "@/shared/routing/navigation";
import { useAppHref } from "@/shared/routing/use-app-href";

import { ThemeProvider } from "@/entities/config/ui/theme-provider";
import { AddComment } from "@/entities/proposed-changes/ui/conversations/add-comment";
import { AccountMenu } from "@/entities/user-profile/ui/account-menu";

import { render } from "../../../../../tests/components/render";
import { deferred } from "../../../../../tests/helpers/deferred";
import { pathToString, resolveLoginRedirect } from "./login-redirect";
import { useLoginReturnPath } from "./use-login-return-path";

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
  const [branch, setBranch] = useSelectionQuery(QSP.BRANCH);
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

test.each(["before", "after"])("keeps edits made %s opening a slow login route", async (order) => {
  const wait = deferred<null>();
  window.history.replaceState(
    null,
    "",
    "/change?filter=a&filter=b&branch=work&at=2025-01-02#thread"
  );

  function Change() {
    const [, setBranch] = useSelectionQuery(QSP.BRANCH);
    const [, setTime] = useSelectionQuery(QSP.DATETIME);
    const from = useLoginReturnPath();
    const href = useAppHref();
    return (
      <>
        <Link to="/slow">Leave</Link>
        <Link to={href("/proposed-changes")}>Changes</Link>
        <Link to="/login" state={{ from }}>
          Login
        </Link>
        <button type="button" onClick={() => setBranch("next")}>
          Switch
        </button>
        <button type="button" onClick={() => setTime(null)}>
          Live
        </button>
      </>
    );
  }
  const router = createBrowserRouter([
    { path: "/change", Component: Change },
    { path: "/slow", loader: () => wait.promise, element: <div /> },
    { path: "/login", loader: () => wait.promise, Component: LoginDestination },
  ]);
  try {
    const page = await renderBrowser(
      <NuqsAdapter>
        <SelectionNavigationProvider router={router}>
          <RouterProvider router={router} />
        </SelectionNavigationProvider>
      </NuqsAdapter>
    );
    await page.getByText(order === "before" ? "Leave" : "Login").click();
    await expect.poll(() => router.state.navigation.state).toBe("loading");
    await page.getByText("Switch").click();
    await page.getByText("Live").click();
    if (order === "before") await page.getByText("Login").click();
    await expect.poll(() => router.state.navigation.location?.pathname).toBe("/login");
    await expect
      .element(page.getByText("Changes"))
      .toHaveAttribute("href", "/proposed-changes?branch=next");
    wait.resolve(null);
    await expect
      .element(page.getByRole("status"))
      .toHaveTextContent("/change?filter=a&filter=b&branch=next#thread");
  } finally {
    wait.resolve(null);
    router.dispose();
  }
});
