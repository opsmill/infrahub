import { Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { AuthContext, type AuthContextType } from "@/entities/authentication/ui/auth-provider";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { runGenerator } from "@/entities/generators/domain/use-cases/run-generator";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import type { RelationshipNode } from "@/entities/nodes/relationships/domain/model/relationships";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateBranch } from "../../../../tests/fake/branch";
import { generateNodeSchema } from "../../../../tests/fake/schema";
import { GeneratorDefinitionRunButton } from "./generator-definition-run-button";

vi.mock("@/entities/generators/domain/use-cases/run-generator");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const DEFINITION_KIND = "CoreGeneratorDefinition";
const DEFINITION_PATH = `/objects/${DEFINITION_KIND}/gen-1`;

const signedIn: AuthContextType = {
  accessToken: "token",
  isAuthenticated: true,
  setToken: () => {},
  user: { id: "user-1" },
};

const signedOut: AuthContextType = {
  accessToken: "",
  isAuthenticated: false,
  setToken: () => {},
  user: null,
};

const members: RelationshipNode[] = [
  { id: "fabric-a", display_label: "Fabric-A", __typename: "NetworkFabric" },
  { id: "fabric-b", display_label: "Fabric-B", __typename: "NetworkFabric" },
];

const initialPath = window.location.pathname;

const renderButton = ({
  auth = signedIn,
  branch = generateBranch(),
}: {
  branch?: ReturnType<typeof generateBranch>;
  auth?: AuthContextType;
} = {}) => {
  window.history.replaceState(null, "", DEFINITION_PATH);

  return render(
    <CurrentBranchProvider value={{ currentBranch: branch, setCurrentBranch: () => {} }}>
      <AuthContext value={auth}>
        <Routes>
          <Route
            path="/objects/:objectKind/:objectId"
            element={<GeneratorDefinitionRunButton generatorId="gen-1" groupId="fabrics-id" />}
          />
        </Routes>
      </AuthContext>
    </CurrentBranchProvider>
  );
};

describe("GeneratorDefinitionRunButton", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: DEFINITION_KIND })]);
    vi.mocked(getObjectsCount).mockResolvedValue(members.length);
    vi.mocked(getRelationships).mockResolvedValue(members);
    vi.mocked(runGenerator).mockResolvedValue({ taskId: "task-1" });
  });

  afterEach(async () => {
    await cleanup();
    window.history.replaceState(null, "", initialPath);
  });

  test("runs the generator for every member of the target group", async () => {
    // GIVEN
    const component = await renderButton();
    await component.getByRole("button", { name: "Run" }).click();

    // WHEN
    await component.getByRole("menuitem", { name: "All targets" }).click();

    // THEN
    await expect.poll(() => vi.mocked(runGenerator).mock.calls.length).toBe(1);
    expect(vi.mocked(runGenerator).mock.calls[0]?.[0]).toMatchObject({
      generatorId: "gen-1",
      targetNodeIds: undefined,
    });
  });

  test("runs the generator for the chosen members only", async () => {
    // GIVEN
    const component = await renderButton();
    await component.getByRole("button", { name: "Run" }).click();
    await component.getByRole("menuitem", { name: "Selected targets" }).click();
    await component.getByRole("option", { name: "Fabric-B" }).click();

    // WHEN
    await component.getByRole("button", { name: "Run Generator" }).click();

    // THEN
    await expect.poll(() => vi.mocked(runGenerator).mock.calls.length).toBe(1);
    expect(vi.mocked(runGenerator).mock.calls[0]?.[0]).toMatchObject({
      generatorId: "gen-1",
      targetNodeIds: ["fabric-b"],
    });
  });

  test("cannot submit a selection before a member is chosen", async () => {
    // GIVEN
    const component = await renderButton();
    await component.getByRole("button", { name: "Run" }).click();

    // WHEN
    await component.getByRole("menuitem", { name: "Selected targets" }).click();

    // THEN
    await expect.element(component.getByText("No targets selected")).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Run Generator" })).toBeDisabled();
  });

  test("is disabled for a user who is not signed in", async () => {
    // WHEN
    const component = await renderButton({ auth: signedOut });

    // THEN
    await expect.element(component.getByRole("button", { name: "Run" })).toBeDisabled();
  });

  test.each([true, false])("applies default branch edit permission (%s)", async (allowed) => {
    vi.mocked(hasGlobalPermission).mockResolvedValue(allowed);
    const component = await renderButton({ branch: generateBranch({ is_default: true }) });
    await expect.poll(() => vi.mocked(hasGlobalPermission).mock.calls.length).toBe(1);
    const button = component.getByRole("button", { name: "Run" });
    if (allowed) await expect.element(button).toBeEnabled();
    else {
      await expect.element(button).toBeDisabled();
      await initPointerTracking(component.locator);
      await button.hover();
      await expect
        .element(
          component.getByRole("tooltip", {
            name: "You need permission to edit the default branch to run generators on it",
          })
        )
        .toBeVisible();
      await userEvent.unhover(button);
    }
  });

  test("confirms the start with a link to the task", async () => {
    // GIVEN
    const component = await renderButton();
    await component.getByRole("button", { name: "Run" }).click();

    // WHEN
    await component.getByRole("menuitem", { name: "All targets" }).click();

    // THEN
    await expect.element(component.getByText("Generator started successfully.")).toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "View task details" }))
      .toHaveAttribute("href", expect.stringMatching(`${DEFINITION_PATH}/tasks/task-1`));
  });
});
