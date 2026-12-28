import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import { createBrowserRouter, Link, RouterProvider } from "react-router";
import { afterEach, expect, test } from "vitest";
import { render } from "vitest-browser-react";

import { QSP } from "@/shared/config/qsp";
import {
  PendingLocationContext,
  usePrepareRedirect,
  useSelectionQuery,
} from "@/shared/routing/navigation";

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
  { back: false, key: QSP.BRANCH, value: null, expected: "?at=2026-01-01&tag=a&tag=b" },
  { back: false, key: QSP.DATETIME, value: null, expected: "?branch=work&tag=a&tag=b" },
  {
    back: true,
    key: QSP.BRANCH,
    value: "next",
    expected: "?branch=next&at=2026-01-01&tag=a&tag=b",
  },
])(
  "a $key selection of $value follows the pending tab (Back=$back)",
  async ({ key, value, expected, back }) => {
    const loading = deferred<null>();
    const start = "/branches/work/data?branch=work";
    const target = "/branches/work?branch=work&at=2026-01-01&tag=a&tag=b#info";
    window.history.replaceState(null, "", back ? target : start);
    if (back) window.history.pushState(null, "", start);
    let onSuccess!: (to: string) => void;

    function DataTab() {
      const [, select] = useSelectionQuery(key);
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
        </>
      );
    }

    const router = createBrowserRouter([
      { path: "/branches/work/data", Component: DataTab },
      { path: "/branches/work", loader: () => loading.promise, element: <p>Loaded</p> },
      { path: "/tasks", element: <p>Unwanted redirect</p> },
    ]);

    try {
      const page = await render(
        <NuqsAdapter>
          <PendingLocationContext value={() => router.state.navigation.location}>
            <RouterProvider router={router} />
          </PendingLocationContext>
        </NuqsAdapter>
      );
      await page.getByText("Submit").click();
      if (back) window.history.back();
      else await page.getByText("Details").click();
      await expect.poll(() => router.state.navigation.state).toBe("loading");
      onSuccess("/tasks");
      await page.getByText("Switch").click();
      loading.resolve(null);

      await expect.element(page.getByText("Loaded")).toBeVisible();
      expect(router.state.location).toMatchObject({
        pathname: "/branches/work",
        search: expected,
        hash: "#info",
        state: back ? null : { from: "data" },
      });
      if (back) window.history.forward();
      else window.history.back();
      await expect.poll(() => window.location.pathname + window.location.search).toBe(start);
    } finally {
      loading.resolve(null);
      router.dispose();
    }
  }
);
