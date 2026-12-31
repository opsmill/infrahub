import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import { createBrowserRouter, Link, RouterProvider } from "react-router";
import { afterEach, expect, test } from "vitest";
import { render } from "vitest-browser-react";

import { QSP } from "@/shared/config/qsp";
import {
  SelectionNavigationProvider,
  usePrepareRedirect,
  useSelectionQuery,
} from "@/shared/routing/navigation";
import { useAppHref } from "@/shared/routing/use-app-href";

import { deferred } from "../../../tests/helpers/deferred";

const initialUrl = window.location.href;

afterEach(() => {
  window.history.replaceState(null, "", initialUrl);
});

test.each([
  {
    back: false,
    key: QSP.BRANCH,
    value: "next",
    expected: "?branch=next&at=2026-01-01&tag=a&tag=b",
  },
  {
    back: true,
    key: QSP.BRANCH,
    value: "next",
    second: "Clear time",
    expected: "?branch=next&tag=a&tag=b",
  },
  { back: false, key: QSP.BRANCH, value: "next", second: "Changes", expected: "?branch=next" },
  {
    back: false,
    key: QSP.BRANCH,
    value: "next",
    second: "Changes",
    third: true,
    expected: "?branch=next",
  },
  { back: false, key: QSP.BRANCH, value: null, expected: "?at=2026-01-01&tag=a&tag=b" },
  { back: false, key: QSP.DATETIME, value: null, expected: "?branch=work&tag=a&tag=b" },
  {
    back: true,
    key: QSP.BRANCH,
    value: "next",
    expected: "?branch=next&at=2026-01-01&tag=a&tag=b",
  },
])(
  "a $key selection of $value follows the pending tab (Back=$back, second=$second, third=$third)",
  async ({ key, value, expected, back, second, third }) => {
    const loading = deferred<null>();
    const start = "/branches/work/data?branch=work";
    const target = "/branches/work?branch=work&at=2026-01-01&tag=a&tag=b#info";
    window.history.replaceState(null, "", back ? target : start);
    if (back) window.history.pushState(null, "", start);
    let onSuccess!: (to: string) => void;

    function DataTab() {
      const [, select] = useSelectionQuery(key);
      const [, setTime] = useSelectionQuery(QSP.DATETIME);
      const href = useAppHref();
      const prepareRedirect = usePrepareRedirect();
      return (
        <>
          <button
            type="button"
            onClick={() => {
              onSuccess = prepareRedirect();
            }}
          >
            Submit
          </button>
          <Link to={target} state={{ from: "data" }}>
            Details
          </Link>
          <button type="button" onClick={() => select(value)}>
            Switch
          </button>
          <button type="button" onClick={() => setTime(null)}>
            Clear time
          </button>
          <Link to={href("/proposed-changes")}>Changes</Link>
          <Link to={href("/activities")}>Events</Link>
        </>
      );
    }

    const router = createBrowserRouter([
      { path: "/branches/work/data", Component: DataTab },
      { path: "/branches/work", loader: () => loading.promise, element: <p>Loaded</p> },
      { path: "/activities", element: <p>Events loaded</p> },
      {
        path: "/proposed-changes",
        loader: third ? () => loading.promise : undefined,
        element: <p>Changes loaded</p>,
      },
      { path: "/tasks", element: <p>Unwanted redirect</p> },
    ]);

    try {
      const page = await render(
        <NuqsAdapter>
          <SelectionNavigationProvider router={router}>
            <RouterProvider router={router} />
          </SelectionNavigationProvider>
        </NuqsAdapter>
      );
      await page.getByText("Submit").click();
      if (back) window.history.back();
      else await page.getByText("Details").click();
      await expect.poll(() => router.state.navigation.state).toBe("loading");
      onSuccess("/tasks");
      await page.getByText("Switch").click();
      if (second) await page.getByText(second).click();
      if (third) await page.getByText("Events").click();
      loading.resolve(null);

      if (second === "Changes") {
        await expect
          .element(page.getByText(third ? "Events loaded" : "Changes loaded"))
          .toBeVisible();
        expect(router.state.location.search).toBe(expected);
      } else {
        await expect.element(page.getByText("Loaded")).toBeVisible();
        expect(router.state.location).toMatchObject({
          pathname: "/branches/work",
          search: expected,
          hash: "#info",
          state: back ? null : { from: "data" },
        });
      }
      if (back) window.history.forward();
      else window.history.back();
      await expect.poll(() => window.location.pathname + window.location.search).toBe(start);
    } finally {
      loading.resolve(null);
      router.dispose();
    }
  }
);
