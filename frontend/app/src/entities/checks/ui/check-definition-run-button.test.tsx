import { Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { AuthContext, type AuthContextType } from "@/entities/authentication/ui/auth-provider";
import { CHECK_INSTANCE_KIND } from "@/entities/checks/domain/model/check-definition";
import { runCheckDefinition } from "@/entities/checks/domain/use-cases/run-check-definition";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import type { RelationshipNode } from "@/entities/nodes/relationships/domain/model/relationships";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { PERMISSION_ALLOW_ALL } from "@/entities/permission/domain/model/permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateNodeSchema } from "../../../../tests/fake/schema";
import { CheckDefinitionRunButton } from "./check-definition-run-button";

vi.mock("@/entities/checks/domain/use-cases/run-check-definition");
vi.mock("@/entities/permission/domain/use-cases/get-object-permissions");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const DEFINITION_KIND = "CustomCheckDefinition";
const DEFINITION_PATH = `/objects/${DEFINITION_KIND}/check-1`;

const signedIn: AuthContextType = {
  accessToken: "token",
  isAuthenticated: true,
  setToken: () => {},
  user: { id: "user-1" },
};

const members: RelationshipNode[] = [
  { id: "router-a", display_label: "Router-A", __typename: "InfraDevice" },
  { id: "router-b", display_label: "Router-B", __typename: "InfraDevice" },
  { id: "router-c", display_label: "Router-C", __typename: "InfraDevice" },
];

const initialPath = window.location.pathname;

const renderButton = ({ groupId }: { groupId?: string } = {}) => {
  window.history.replaceState(null, "", `${DEFINITION_PATH}?at=2025-01-01T00:00:00Z`);

  return render(
    <AuthContext value={signedIn}>
      <Routes>
        <Route
          path="/objects/:objectKind/:objectId"
          element={
            <CheckDefinitionRunButton
              checkDefinitionId="check-1"
              checkDefinitionLabel="check_device"
              groupId={groupId}
            />
          }
        />
      </Routes>
    </AuthContext>
  );
};

describe("CheckDefinitionRunButton", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: DEFINITION_KIND }),
      generateNodeSchema({ kind: CHECK_INSTANCE_KIND }),
    ]);
    vi.mocked(getObjectPermissions).mockResolvedValue(PERMISSION_ALLOW_ALL);
    vi.mocked(getObjectsCount).mockResolvedValue(members.length);
    vi.mocked(getRelationships).mockResolvedValue(members);
    vi.mocked(runCheckDefinition).mockResolvedValue({ taskId: "task-1" });
  });

  afterEach(async () => {
    await cleanup();
    window.history.replaceState(null, "", initialPath);
  });

  describe("with a target group", () => {
    test("runs the check for every member and links to its task", async () => {
      // GIVEN
      const component = await renderButton({ groupId: "routers-id" });
      await component.getByRole("button", { name: "Run" }).click();
      await expect
        .element(component.getByText("Run for all members of the target group"))
        .toBeVisible();

      // WHEN
      await component.getByRole("menuitem", { name: "All targets" }).click();

      // THEN
      await expect.poll(() => vi.mocked(runCheckDefinition).mock.calls.length).toBe(1);
      expect(vi.mocked(runCheckDefinition).mock.calls[0]?.[0]).toMatchObject({
        checkDefinitionId: "check-1",
        targetNodeIds: undefined,
      });
      await expect.element(component.getByText("Check check_device started.")).toBeVisible();
      await expect
        .element(component.getByRole("link", { name: "View task details" }))
        .toHaveAttribute("href", expect.stringMatching(`${DEFINITION_PATH}/tasks/task-1`));
      await expect
        .element(component.getByRole("link", { name: "View latest instances" }))
        .toHaveAttribute("href", `${DEFINITION_PATH}/instances?branch=test-branch`);
    });

    test("runs the check for the chosen members only", async () => {
      // GIVEN
      const component = await renderButton({ groupId: "routers-id" });
      await component.getByRole("button", { name: "Run" }).click();
      await expect
        .element(component.getByText("Choose specific members of the target group"))
        .toBeVisible();
      await component.getByRole("menuitem", { name: "Selected targets" }).click();
      await component.getByRole("option", { name: "Router-A" }).click();
      await component.getByRole("option", { name: "Router-C" }).click();

      // WHEN
      await component.getByRole("button", { name: "Run check" }).click();

      // THEN
      await expect.poll(() => vi.mocked(runCheckDefinition).mock.calls.length).toBe(1);
      expect(vi.mocked(runCheckDefinition).mock.calls[0]?.[0]).toMatchObject({
        checkDefinitionId: "check-1",
        targetNodeIds: ["router-a", "router-c"],
      });
    });

    test("restricts a UUID lookup to members of the target group", async () => {
      // GIVEN
      const outsideId = "17a4cdef-1234-4abc-8def-0123456789ab";
      const component = await renderButton({ groupId: "routers-id" });
      await component.getByRole("button", { name: "Run" }).click();
      await component.getByRole("menuitem", { name: "Selected targets" }).click();

      // WHEN
      await component.getByRole("combobox").fill(outsideId);

      // THEN
      await expect
        .poll(() => vi.mocked(getRelationships).mock.calls.at(-1)?.[0].filterQuery)
        .toEqual({ member_of_groups__ids: "routers-id", ids: [outsideId] });
    });

    test("can remove the last member and go back without starting a run", async () => {
      // GIVEN
      const component = await renderButton({ groupId: "routers-id" });
      await component.getByRole("button", { name: "Run" }).click();
      await component.getByRole("menuitem", { name: "Selected targets" }).click();
      await component.getByRole("option", { name: "Router-A" }).click();

      // WHEN
      await component.getByRole("button", { name: "Remove Router-A" }).click();

      // THEN
      await expect.element(component.getByRole("button", { name: "Run check" })).toBeDisabled();
      await component.getByRole("button", { name: "Back" }).click();
      await expect.element(component.getByRole("menuitem", { name: "All targets" })).toBeVisible();
      expect(runCheckDefinition).not.toHaveBeenCalled();
    });

    test("cannot submit a selection before a member is chosen", async () => {
      // GIVEN
      const component = await renderButton({ groupId: "routers-id" });
      await component.getByRole("button", { name: "Run" }).click();

      // WHEN
      await component.getByRole("menuitem", { name: "Selected targets" }).click();

      // THEN
      await expect.element(component.getByRole("button", { name: "Run check" })).toBeDisabled();
    });
  });

  describe("without a target group", () => {
    test("runs the check at once and links to its task", async () => {
      // GIVEN
      const component = await renderButton();

      // WHEN
      await component.getByRole("button", { name: "Run" }).click();

      // THEN
      await expect.poll(() => vi.mocked(runCheckDefinition).mock.calls.length).toBe(1);
      expect(vi.mocked(runCheckDefinition).mock.calls[0]?.[0]).toMatchObject({
        checkDefinitionId: "check-1",
        targetNodeIds: undefined,
      });
      expect(component.getByRole("menuitem", { name: "All targets" }).query()).toBeNull();
      await expect.element(component.getByText("Check check_device started.")).toBeVisible();
      await expect
        .element(component.getByRole("link", { name: "View task details" }))
        .toHaveAttribute("href", expect.stringMatching(`${DEFINITION_PATH}/tasks/task-1`));
      await expect
        .element(component.getByRole("link", { name: "View latest instances" }))
        .toHaveAttribute("href", `${DEFINITION_PATH}/instances?branch=test-branch`);
    });
  });

  describe.each([
    { case: "with a target group", groupId: "routers-id" },
    { case: "without a target group", groupId: undefined },
  ])("$case", ({ groupId }) => {
    test("is disabled with the reason when the user may not run checks", async () => {
      // GIVEN
      vi.mocked(getObjectPermissions).mockResolvedValue({
        ...PERMISSION_ALLOW_ALL,
        create: {
          isAllowed: false,
          message: "You don't have permission to create this object.",
          reason: "DENY",
        },
      });
      const component = await renderButton({ groupId });
      await initPointerTracking(component.locator);
      const button = component.getByRole("button", { name: "Run" });
      await expect.element(button).toBeDisabled();

      // WHEN
      await button.hover();

      // THEN
      await expect
        .element(
          component.getByRole("tooltip", {
            name: "You need permission to create and update Check Instance objects to run checks",
          })
        )
        .toBeVisible();
      await button.click({ force: true });
      expect(runCheckDefinition).not.toHaveBeenCalled();
      await userEvent.unhover(button);
    });

    test("is disabled with a request to rebase on a branch whose schema has no Check Instance kind", async () => {
      // GIVEN
      store.set(nodeSchemasAtom, [generateNodeSchema({ kind: DEFINITION_KIND })]);
      const component = await renderButton({ groupId });
      await initPointerTracking(component.locator);
      const button = component.getByRole("button", { name: "Run" });
      await expect.element(button).toBeDisabled();

      // WHEN
      await button.hover();

      // THEN
      await expect
        .element(
          component.getByRole("tooltip", {
            name: "Rebase this branch to bring it up to date with the default branch, then run checks.",
          })
        )
        .toBeVisible();
      expect(getObjectPermissions).not.toHaveBeenCalled();
      await userEvent.unhover(button);
    });

    test("is disabled while the request is sent", async () => {
      // GIVEN
      vi.mocked(runCheckDefinition).mockReturnValue(new Promise(() => {}));
      const component = await renderButton({ groupId });
      await component.getByRole("button", { name: "Run" }).click();

      // WHEN
      if (groupId) await component.getByRole("menuitem", { name: "All targets" }).click();

      // THEN
      await expect.poll(() => vi.mocked(runCheckDefinition).mock.calls.length).toBe(1);
      await expect.element(component.getByRole("button", { name: "Run" })).toBeDisabled();
    });

    test("shows the reason the backend gave for refusing the run", async () => {
      // GIVEN
      vi.mocked(runCheckDefinition).mockRejectedValue(
        new Error("A run of this check definition is already in progress")
      );
      const component = await renderButton({ groupId });
      await component.getByRole("button", { name: "Run" }).click();

      // WHEN
      if (groupId) await component.getByRole("menuitem", { name: "All targets" }).click();

      // THEN
      await expect
        .element(
          component.getByText(
            "Could not start check check_device: A run of this check definition is already in progress"
          )
        )
        .toBeVisible();
    });
  });
});
