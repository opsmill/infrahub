import { QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { BrowserRouter, createBrowserRouter, RouterProvider } from "react-router";
import { Slide, ToastContainer } from "react-toastify";
import { afterEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { render, renderHook } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { branchesState } from "@/entities/branches/stores";
import { useDeleteBranchesMutation } from "@/entities/branches/ui/queries/delete-branches.mutation";
import {
  deletingBranchIdsState,
  listedBranchesState,
} from "@/entities/branches/ui/stores/listed-branches.atom";

import { generateBranch } from "../../../../../tests/fake/branch";
import { deferred } from "../../../../../tests/helpers/deferred";

function respondWith(body: unknown) {
  vi.stubGlobal("fetch", async () => Response.json(body));
}

vi.mock("@/entities/tasks/ui/queries/wait-for-task-end", () => ({
  waitForTaskEnd: async () => "interrupted",
}));

const work = { id: "active", name: "work" };
const other = { id: "second", name: "other" };
const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={queryClient}>
    <BrowserRouter>
      {children}
      <ToastContainer transition={Slide} hideProgressBar />
    </BrowserRouter>
  </QueryClientProvider>
);

const initialDeleting = store.get(deletingBranchIdsState);
const initialUrl = window.location.href;
const initialBranches = store.get(branchesState);
afterEach(() => {
  window.history.replaceState(null, "", initialUrl);
  store.set(branchesState, initialBranches);
  store.set(deletingBranchIdsState, initialDeleting);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  queryClient.clear();
});

test.each([
  ["/branches?branch=work", null, "/branches?branch=work"],
  ["/branches/work?branch=work", null, "/branches/work?branch=work"],
  ["/branches/work?branch=work", "work", "/branches"],
  ["/branches/work/data?branch=other", "work", "/branches?branch=other"],
  ["/branches?branch=work&page=2", "work", "/branches?page=2"],
])("after deleting from %s with result %s lands at %s", async (start, name, expected) => {
  window.history.replaceState(null, "", start);
  respondWith({ data: { BranchDelete: { ok: !!name } } });
  const { result } = await renderHook(useDeleteBranchesMutation, { wrapper });
  await result.current.mutateAsync({ branches: [work] });
  expect(window.location.pathname + window.location.search).toBe(expected);
});

test.each([
  ["work", "/tasks/task-id?at=2025-01-01"],
  ["other", "/tasks/task-id?branch=other&at=2025-01-01"],
])(
  "links to the deletion task after leaving the details page with %s selected",
  async (selected, expected) => {
    window.history.replaceState(null, "", `/branches/work?branch=${selected}&at=2025-01-01`);
    respondWith({ data: { BranchDelete: { ok: true, task: { id: "task-id" } } } });
    const { result } = await renderHook(useDeleteBranchesMutation, { wrapper });

    await result.current.mutateAsync({ branches: [work] });

    await expect
      .element(page.getByRole("link", { name: "View task" }))
      .toHaveAttribute("href", expected);
  }
);

test("keeps the branch and reports a rejected deletion once", async () => {
  const start = "/branches/work?branch=work";
  window.history.replaceState(null, "", start);
  respondWith({ errors: [{ message: "Cannot delete work" }] });
  const { result } = await renderHook(useDeleteBranchesMutation, { wrapper });

  await result.current.mutateAsync({ branches: [work] });

  await expect
    .element(page.getByText("Failed to delete branch: work. Cannot delete work"))
    .toBeVisible();
  expect(document.querySelectorAll(".Toastify__toast")).toHaveLength(1);
  expect(window.location.pathname + window.location.search).toBe(start);
});

test.each([
  [false, false, "?branch=work&filter=a&filter=b"],
  [false, true, "?branch=work&filter=a&filter=b"],
  [true, false, "?filter=a&filter=b"],
  [true, true, "?filter=a&filter=b"],
] as const)(
  "preserves repeated filters and clears only accepted selections (work %s, other %s)",
  async (first, second, expected) => {
    window.history.replaceState(null, "", "/branches");
    const { result } = await renderHook(useDeleteBranchesMutation, { wrapper });
    window.history.replaceState(null, "", "/branches?branch=work&filter=a&filter=b#list");
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(Response.json({ data: { BranchDelete: { ok: first } } }))
        .mockResolvedValueOnce(Response.json({ data: { BranchDelete: { ok: second } } }))
    );

    await result.current.mutateAsync({ branches: [work, other] });

    expect(window.location.search).toBe(expected);
    expect(window.location.hash).toBe("#list");
  }
);

test("keeps a different selection made before the response arrives", async () => {
  window.history.replaceState(null, "", "/branches/work?branch=work");
  const { result } = await renderHook(useDeleteBranchesMutation, { wrapper });
  const pending = deferred<Response>();
  vi.stubGlobal("fetch", () => pending.promise);
  const deletion = result.current.mutateAsync({ branches: [work] });
  await expect.poll(() => result.current.isPending).toBe(true);
  expect(window.location.search).toBe("?branch=work");

  window.history.replaceState(null, "", "/tasks?branch=survivor");
  pending.resolve(Response.json({ data: { BranchDelete: { ok: true } } }));
  await deletion;

  expect(window.location.pathname).toBe("/tasks");
  expect(window.location.search).toBe("?branch=survivor");
});

test("leaves a deleted detail page and clears a different deleted working branch", async () => {
  window.history.replaceState(null, "", "/branches/a%2Fb/data?branch=other&at=2025-01-01");
  const { result } = await renderHook(useDeleteBranchesMutation, { wrapper });
  respondWith({ data: { BranchDelete: { ok: true } } });

  await result.current.mutateAsync({ branches: [{ name: "a/b", id: "viewed" }, other] });

  expect(window.location.pathname + window.location.search).toBe("/branches?at=2025-01-01");
});

test("keeps the selected branch available until the destination finishes loading", async () => {
  window.history.replaceState(null, "", "/branches/work?branch=work");
  const branch = generateBranch(work);
  store.set(branchesState, [branch]);
  respondWith({ data: { BranchDelete: { ok: true } } });
  const pending = deferred<null>();
  let remove!: ReturnType<typeof useDeleteBranchesMutation>["mutateAsync"];
  function Details() {
    remove = useDeleteBranchesMutation().mutateAsync;
    return null;
  }
  const router = createBrowserRouter([
    { path: "/branches/:name", Component: Details },
    { path: "/branches", loader: () => pending.promise, element: <div /> },
  ]);
  try {
    await render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );
    const removal = remove({ branches: [work] });
    await expect.poll(() => router.state.navigation.state).toBe("loading");
    expect(store.get(listedBranchesState)).toEqual([branch]);

    pending.resolve(null);
    await removal;

    expect(window.location.pathname + window.location.search).toBe("/branches");
    expect(store.get(listedBranchesState)).toEqual([]);
  } finally {
    pending.resolve(null);
    router.dispose();
  }
});
