import { useQueryState } from "nuqs";
import { Link, Route, Routes } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { QSP } from "@/shared/config/qsp";
import { store } from "@/shared/stores";

import { AuthContext } from "@/entities/authentication/ui/auth-provider";
import { branchesState } from "@/entities/branches/stores";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { createProposedChange } from "@/entities/proposed-changes/domain/use-cases/create-proposed-change";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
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

test.each([
  { action: "Submit", remount: false, expected: "/proposed-changes/created" },
  { action: "Switch", remount: false, expected: "/proposed-changes/created?branch=work" },
  { action: "Switch", remount: true, expected: formUrl + "&branch=work" },
  { action: "Leave", remount: false, expected: "/tasks?branch=work" },
])("$action while creation is pending, remount=$remount", async ({ action, remount, expected }) => {
  const request = deferred<Awaited<ReturnType<typeof createProposedChange>>>();
  vi.mocked(createProposedChange).mockReturnValue(request.promise);
  const page = await render(
    <AuthContext
      value={{
        isAuthenticated: true,
        accessToken: "test",
        user: { id: "user" },
        setToken: vi.fn(),
      }}
    >
      <Routes>
        <Route path="/proposed-changes/new" element={<CreatePage remount={remount} />} />
        <Route path="*" element={<div>Destination</div>} />
      </Routes>
    </AuthContext>
  );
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
  request.resolve({ id: "created", displayLabel: "A change" });

  await expect.element(page.getByText("Proposed change created")).toBeVisible();
  await expect.poll(() => window.location.pathname + window.location.search).toBe(expected);
});
