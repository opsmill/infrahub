import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Provider } from "jotai";
import { useQueryState } from "nuqs";
import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import { createBrowserRouter, Link, RouterProvider } from "react-router";
import { Slide, ToastContainer } from "react-toastify";
import { afterEach, beforeEach, expect, onTestFinished, test, vi } from "vitest";
import { render } from "vitest-browser-react";

import { QSP } from "@/shared/config/qsp";
import { store } from "@/shared/stores";

import { AuthContext } from "@/entities/authentication/ui/auth-provider";
import { branchesState } from "@/entities/branches/stores";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { createProposedChange } from "@/entities/proposed-changes/domain/use-cases/create-proposed-change";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { generateBranch } from "../../../../tests/fake/branch";
import { generateNodeSchema } from "../../../../tests/fake/schema";
import { deferred } from "../../../../tests/helpers/deferred";
import { ProposedChangeCreateForm } from "./create-form";

vi.mock("@/entities/proposed-changes/domain/use-cases/create-proposed-change");
vi.mock("@/shared/components/editor/markdown", () => ({ MarkdownEditor: () => null }));
vi.mock("@/shared/components/inputs/relationship-many", () => ({
  RelationshipManyInput: () => null,
}));

const initialUrl = window.location.href;
const initialDeleting = store.get(deletingBranchIdsState);
const initialBranches = store.get(branchesState);
const initialSchemas = store.get(nodeSchemasAtom);
const primary = generateBranch({ name: "primary", is_default: true });
const work = generateBranch({ name: "work" });
const formUrl = "/proposed-changes/new?source_branch=work";

beforeEach(() => {
  window.history.replaceState(null, "", formUrl);
  store.set(branchesState, [primary, work]);
  store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "CoreProposedChange" })]);
});

afterEach(() => {
  vi.mocked(createProposedChange).mockReset();
  store.set(nodeSchemasAtom, initialSchemas);
  store.set(branchesState, initialBranches);
  store.set(deletingBranchIdsState, initialDeleting);
  window.history.replaceState(null, "", initialUrl);
});

function CreatePage({ remount }: { remount: boolean }) {
  const [name, setName] = useQueryState(QSP.BRANCH);
  const currentBranch = name === work.name ? work : primary;
  return (
    <CurrentBranchProvider value={{ currentBranch, setCurrentBranch: vi.fn() }}>
      <button type="button" onClick={() => setName(work.name)}>
        Switch
      </button>
      <Link to="/tasks?branch=work">Leave</Link>
      <ProposedChangeCreateForm key={remount ? currentBranch.name : "cached"} />
    </CurrentBranchProvider>
  );
}

async function renderCreateForm(remount = false, slow = false) {
  const route = deferred<null>();
  const router = createBrowserRouter([
    { path: "/proposed-changes/new", element: <CreatePage remount={remount} /> },
    { path: "/tasks", loader: slow ? () => route.promise : undefined, element: <div>Left</div> },
    { path: "/proposed-changes/created", element: <div>Destination</div> },
  ]);
  onTestFinished(() => {
    route.resolve(null);
    router.dispose();
  });
  const page = await render(
    <NuqsAdapter>
      <Provider store={store}>
        <QueryClientProvider client={new QueryClient()}>
          <AuthContext
            value={{
              isAuthenticated: true,
              accessToken: "test",
              user: { id: "user" },
              setToken: vi.fn(),
            }}
          >
            <ToastContainer transition={Slide} hideProgressBar />
            <RouterProvider router={router} />
          </AuthContext>
        </QueryClientProvider>
      </Provider>
    </NuqsAdapter>
  );
  return { page, router, route };
}

test("does not offer a source branch that is being deleted", async () => {
  const deleting = generateBranch({ id: "old", name: "deleting" });
  store.set(branchesState, [primary, work, deleting]);
  store.set(deletingBranchIdsState, [deleting.id]);
  const { page } = await renderCreateForm();

  await page.getByLabelText("Source Branch *").click();
  await expect.element(page.getByRole("option", { name: "work" })).toBeVisible();
  await expect.element(page.getByRole("option", { name: "deleting" })).not.toBeInTheDocument();
});

test.each([
  { action: "Submit", remount: false, expected: "/proposed-changes/created" },
  { action: "Switch", remount: false, expected: "/proposed-changes/created?branch=work" },
  { action: "Switch", remount: true, expected: formUrl + "&branch=work" },
  { action: "Leave", remount: false, slow: true, expected: "/tasks?branch=work" },
  { action: "Leave", remount: false, expected: "/tasks?branch=work" },
])(
  "$action while creation is pending, remount=$remount, slow=$slow",
  async ({ action, remount, expected, slow }) => {
    const request = deferred<Awaited<ReturnType<typeof createProposedChange>>>();
    vi.mocked(createProposedChange).mockReturnValue(request.promise);
    const { page, router, route } = await renderCreateForm(remount, slow);
    await page.getByRole("textbox", { name: /Name/ }).fill("A change");
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await expect.poll(() => createProposedChange).toHaveBeenCalledTimes(1);

    if (action === "Switch") {
      await page.getByRole("button", { name: action }).click();
      await expect
        .poll(() => new URLSearchParams(window.location.search).get(QSP.BRANCH))
        .toBe("work");
    }
    if (action === "Leave") await page.getByRole("link", { name: action }).click();
    if (slow) await expect.poll(() => router.state.navigation.state).toBe("loading");
    request.resolve({ id: "created", displayLabel: "A change" });

    await expect.element(page.getByText("Proposed change created")).toBeVisible();
    if (slow) route.resolve(null);
    await expect.poll(() => window.location.pathname + window.location.search).toBe(expected);
  }
);
