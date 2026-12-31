import { Menu } from "@infrahub/ui";
import type React from "react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { store } from "@/shared/stores";

import { AuthContext, type AuthContextType } from "@/entities/authentication/ui/auth-provider";
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { getCheckDefinitionsTargetingNodeFromApi } from "@/entities/checks/api/get-check-definitions-targeting-node-from-api";
import { CHECK_INSTANCE_KIND } from "@/entities/checks/domain/model/check-definition";
import { getNodeCheckDefinitions } from "@/entities/checks/domain/use-cases/get-node-check-definitions";
import { runCheckDefinition } from "@/entities/checks/domain/use-cases/run-check-definition";
import { useGetNodeCheckDefinitions } from "@/entities/checks/ui/queries/get-node-check-definitions.query";
import { getNodeGeneratorDefinitions } from "@/entities/generators/domain/use-cases/get-node-generator-definitions";
import { NodeGeneratorsMenuSection } from "@/entities/generators/ui/node-generators-menu-section";
import { getTargetGroupKindCountsFromApi } from "@/entities/groups/api/get-target-group-kind-counts-from-api";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import {
  EDIT_DEFAULT_BRANCH,
  PERMISSION_ALLOW_ALL,
} from "@/entities/permission/domain/model/permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateBranch } from "../../../../tests/fake/branch";
import { generateNodeSchema } from "../../../../tests/fake/schema";
import { NodeChecksMenuSection } from "./node-checks-menu-section";

vi.mock("@/entities/checks/domain/use-cases/run-check-definition");
vi.mock("@/entities/checks/domain/use-cases/get-node-check-definitions");
vi.mock("@/entities/checks/api/get-check-definitions-targeting-node-from-api");
vi.mock("@/entities/generators/domain/use-cases/get-node-generator-definitions");
vi.mock("@/entities/groups/api/get-target-group-kind-counts-from-api", async (importOriginal) => ({
  ...(await importOriginal()),
  getTargetGroupKindCountsFromApi: vi.fn(),
}));
vi.mock("@/entities/permission/domain/use-cases/get-object-permissions");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");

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

const definition = (
  name: string,
  overrides: Partial<NodeTargetingDefinition> = {}
): NodeTargetingDefinition => ({
  id: `${name}-id`,
  label: name,
  groupId: "core_router-id",
  groupLabel: "core_router",
  isMember: true,
  ...overrides,
});

const mockCheckDefinitions = (definitions: NodeTargetingDefinition[]) =>
  vi.mocked(getNodeCheckDefinitions).mockResolvedValue(definitions);

const checkDefinitionRequests = () => vi.mocked(getNodeCheckDefinitions).mock.calls;

const defaultBranch = generateBranch({ name: "trunk", is_default: true });

const router = { id: "router-a", __typename: "InfraDevice", display_label: "atl1-core1" };

const EDIT_DEFAULT_BRANCH_PERMISSION_LOADED = "Permission to edit the default branch loaded";
const CHECK_INSTANCE_PERMISSIONS_LOADED = "Check Instance permissions loaded";
const DEFINITIONS_LOADED = "Check definitions loaded";

function EditDefaultBranchPermissionLoadedMarker() {
  const { isSuccess } = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, { enabled: false });
  return isSuccess && <span>{EDIT_DEFAULT_BRANCH_PERMISSION_LOADED}</span>;
}

function CheckInstancePermissionsLoadedMarker() {
  const { isSuccess } = useGetObjectPermissions({
    objectKind: CHECK_INSTANCE_KIND,
    enabled: false,
  });
  return isSuccess && <span>{CHECK_INSTANCE_PERMISSIONS_LOADED}</span>;
}

function DefinitionsLoadedMarker() {
  const { isSuccess } = useGetNodeCheckDefinitions(
    { nodeId: router.id, nodeKind: router.__typename },
    { enabled: false }
  );
  return isSuccess && <span>{DEFINITIONS_LOADED}</span>;
}

const checksMenu = ({
  auth = signedIn,
  branch = generateBranch(),
  loadedMarker,
}: {
  auth?: AuthContextType;
  branch?: BranchListItem;
  loadedMarker?: React.ReactNode;
} = {}) => (
  <CurrentBranchProvider value={{ currentBranch: branch, setCurrentBranch: () => {} }}>
    <AuthContext value={auth}>
      <Menu aria-label="Node actions">
        <NodeChecksMenuSection node={router} />
      </Menu>
      {loadedMarker}
    </AuthContext>
  </CurrentBranchProvider>
);

const renderSection = (options: Parameters<typeof checksMenu>[0] = {}) =>
  render(checksMenu(options));

describe("NodeChecksMenuSection", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "InfraDevice" }),
      generateNodeSchema({ kind: CHECK_INSTANCE_KIND }),
    ]);
    vi.mocked(getObjectPermissions).mockResolvedValue(PERMISSION_ALLOW_ALL);
  });

  describe("running a check", () => {
    test("lists one run item per check definition that targets the node", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device"), definition("check_interfaces")]);

      // WHEN
      const component = await renderSection();

      // THEN
      await expect.element(component.getByText("Checks")).toBeVisible();
      await expect
        .element(component.getByRole("menuitem", { name: "Run check_device" }))
        .toBeVisible();
      await expect
        .element(component.getByRole("menuitem", { name: "Run check_interfaces" }))
        .toBeVisible();
      expect(checkDefinitionRequests()).toEqual([
        [expect.objectContaining({ nodeId: "router-a", nodeKind: "InfraDevice" })],
      ]);
    });

    test("leaves out a global check", async () => {
      // GIVEN
      const { getNodeCheckDefinitions: realGetNodeCheckDefinitions } = await vi.importActual<
        typeof import("@/entities/checks/domain/use-cases/get-node-check-definitions")
      >("@/entities/checks/domain/use-cases/get-node-check-definitions");
      vi.mocked(getNodeCheckDefinitions).mockImplementation(realGetNodeCheckDefinitions);
      vi.mocked(getCheckDefinitionsTargetingNodeFromApi).mockResolvedValue({
        edges: [
          {
            node: {
              __typename: "CoreCheckDefinition",
              id: "check_device-id",
              display_label: "check_device",
              targets: {
                node: { id: "core_router-id", display_label: "core_router", members: { count: 1 } },
              },
            },
          },
          {
            node: {
              __typename: "CoreCheckDefinition",
              id: "backbone_link_redundancy-id",
              display_label: "backbone_link_redundancy",
              targets: { node: null },
            },
          },
        ],
      });
      vi.mocked(getTargetGroupKindCountsFromApi).mockResolvedValue({
        data: { group0: { count: 4 } },
      } as any);

      // WHEN
      const component = await renderSection();

      // THEN
      await expect
        .element(component.getByRole("menuitem", { name: "Run check_device" }))
        .toBeVisible();
      expect(
        component.getByRole("menuitem", { name: "Run backbone_link_redundancy" }).query()
      ).toBeNull();
    });

    test("starts the check for this node only", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device")]);
      vi.mocked(runCheckDefinition).mockResolvedValue({ taskId: "task-1" });
      const component = await renderSection();

      // WHEN
      await component.getByRole("menuitem", { name: "Run check_device" }).click();

      // THEN
      expect(runCheckDefinition).toHaveBeenCalledWith(
        expect.objectContaining({
          checkDefinitionId: "check_device-id",
          targetNodeIds: ["router-a"],
        })
      );
    });

    test("links to the task and the concrete check definition's latest instances", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device", { kind: "CustomCheckDefinition" })]);
      vi.mocked(runCheckDefinition).mockResolvedValue({ taskId: "task-1" });
      const component = await renderSection();

      // WHEN
      await component.getByRole("menuitem", { name: "Run check_device" }).click();

      // THEN
      await expect
        .element(component.getByText("Check check_device started for atl1-core1."))
        .toBeVisible();
      await expect
        .element(component.getByRole("link", { name: "View task" }))
        .toHaveAttribute("href", expect.stringMatching(/\/tasks\/task-1/));
      await expect
        .element(component.getByRole("link", { name: "View latest instances" }))
        .toHaveAttribute(
          "href",
          "/objects/CustomCheckDefinition/check_device-id/instances?branch=test-branch"
        );
    });

    test("reports why the run could not start", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device")]);
      vi.mocked(runCheckDefinition).mockRejectedValue(new Error("boom"));
      const component = await renderSection();

      // WHEN
      await component.getByRole("menuitem", { name: "Run check_device" }).click();

      // THEN
      await expect
        .element(component.getByText("Could not start check check_device: boom"))
        .toBeVisible();
      expect(component.getByText("Check check_device started for atl1-core1.").query()).toBeNull();
    });

    test("disables only the check being started", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device"), definition("check_interfaces")]);
      vi.mocked(runCheckDefinition).mockReturnValue(new Promise(() => {}));
      const component = await renderSection();

      // WHEN
      await component.getByRole("menuitem", { name: "Run check_device" }).click();

      // THEN
      await expect
        .element(component.getByRole("menuitem", { name: "Run check_device" }))
        .toHaveAttribute("aria-disabled", "true");
      await expect
        .element(component.getByRole("menuitem", { name: "Run check_interfaces" }))
        .not.toHaveAttribute("aria-disabled", "true");
    });

    test("keeps the check disabled when the menu reopens before the run has started", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device")]);
      vi.mocked(runCheckDefinition).mockReturnValue(new Promise(() => {}));
      const component = await renderSection();
      await component.getByRole("menuitem", { name: "Run check_device" }).click();

      // WHEN
      await component.rerender(<></>);
      await component.rerender(checksMenu());

      // THEN
      await expect
        .element(component.getByRole("menuitem", { name: "Run check_device" }))
        .toHaveAttribute("aria-disabled", "true");
      expect(runCheckDefinition).toHaveBeenCalledTimes(1);
    });

    test("says on hover that the run covers this node only", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device")]);
      const component = await renderSection();
      await initPointerTracking(component.locator);

      // WHEN
      await component.getByRole("menuitem", { name: "Run check_device" }).hover();

      // THEN
      await expect
        .element(
          component.getByRole("tooltip", {
            name: "Runs check_device for atl1-core1 only, not for every member of core_router",
          })
        )
        .toBeVisible();
      await userEvent.unhover(component.getByRole("menuitem", { name: "Run check_device" }));
    });
  });

  describe("node outside the target group", () => {
    test("disables the check and explains which target group the node is missing from", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device", { isMember: false })]);
      const component = await renderSection();
      await initPointerTracking(component.locator);
      const item = component.getByRole("menuitem", { name: "Run check_device" });
      await expect.element(item).toHaveAttribute("aria-disabled", "true");

      // WHEN
      await item.hover();

      // THEN
      await expect
        .element(
          component.getByRole("tooltip", {
            name: "atl1-core1 is not a member of the target group core_router",
          })
        )
        .toBeVisible();
      await userEvent.unhover(item);
    });
  });

  describe("failed load", () => {
    test("says the checks could not load and how to retry", async () => {
      // GIVEN
      vi.mocked(getNodeCheckDefinitions).mockRejectedValue(new Error("Network error"));
      const component = await renderSection();
      await initPointerTracking(component.locator);
      const item = component.getByRole("menuitem", { name: "Could not load checks" });
      await expect.element(component.getByText("Checks", { exact: true })).toBeVisible();
      await expect.element(item).toHaveAttribute("aria-disabled", "true");

      // WHEN
      await item.hover();

      // THEN
      await expect
        .element(component.getByRole("tooltip", { name: "Open the menu again to retry." }))
        .toBeVisible();
      await userEvent.unhover(item);
    });

    test("loads the checks again when the menu reopens", async () => {
      // GIVEN
      vi.mocked(getNodeCheckDefinitions).mockRejectedValueOnce(new Error("Network error"));
      mockCheckDefinitions([definition("check_device")]);
      const component = await renderSection();
      await expect
        .element(component.getByRole("menuitem", { name: "Could not load checks" }))
        .toBeVisible();

      // WHEN
      await component.rerender(<></>);
      await component.rerender(checksMenu());

      // THEN
      await expect
        .element(component.getByRole("menuitem", { name: "Run check_device" }))
        .toBeVisible();
      expect(component.getByRole("menuitem", { name: "Could not load checks" }).query()).toBeNull();
    });
  });

  describe("visibility", () => {
    test("stays hidden and reads nothing for a user who is not signed in", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device")]);

      // WHEN
      const component = await renderSection({ auth: signedOut });

      // THEN
      expect(component.getByText("Checks").query()).toBeNull();
      expect(getNodeCheckDefinitions).not.toHaveBeenCalled();
    });

    test("stays hidden on the default branch for a user who may not edit it", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device")]);
      vi.mocked(hasGlobalPermission).mockResolvedValue(false);

      // WHEN
      const component = await renderSection({
        branch: defaultBranch,
        loadedMarker: <EditDefaultBranchPermissionLoadedMarker />,
      });

      // THEN
      await expect
        .element(component.getByText(EDIT_DEFAULT_BRANCH_PERMISSION_LOADED))
        .toBeVisible();
      expect(vi.mocked(hasGlobalPermission).mock.calls).toEqual([[EDIT_DEFAULT_BRANCH]]);
      expect(component.getByText("Checks").query()).toBeNull();
      expect(getNodeCheckDefinitions).not.toHaveBeenCalled();
    });

    test("shows on the default branch for a user who may edit it", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device")]);
      vi.mocked(hasGlobalPermission).mockResolvedValue(true);

      // WHEN
      const component = await renderSection({ branch: defaultBranch });

      // THEN
      await expect
        .element(component.getByRole("menuitem", { name: "Run check_device" }))
        .toBeVisible();
    });

    test("stays hidden when no check definition targets the node", async () => {
      // GIVEN
      mockCheckDefinitions([]);

      // WHEN
      const component = await renderSection({ loadedMarker: <DefinitionsLoadedMarker /> });

      // THEN
      await expect.element(component.getByText(DEFINITIONS_LOADED)).toBeVisible();
      expect(checkDefinitionRequests().length).toBe(1);
      expect(component.getByText("Checks").query()).toBeNull();
    });

    test("stays hidden and sends no request on a branch whose schema has no Check Instance kind", async () => {
      // GIVEN
      store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "InfraDevice" })]);
      mockCheckDefinitions([definition("check_device")]);
      vi.mocked(getNodeGeneratorDefinitions).mockResolvedValue([definition("generate_config")]);

      // WHEN
      const component = await render(
        <CurrentBranchProvider
          value={{ currentBranch: generateBranch(), setCurrentBranch: () => {} }}
        >
          <AuthContext value={signedIn}>
            <Menu aria-label="Node actions">
              <NodeGeneratorsMenuSection
                node={{ id: "router-a", __typename: "InfraDevice", display_label: "atl1-core1" }}
              />
              <NodeChecksMenuSection
                node={{ id: "router-a", __typename: "InfraDevice", display_label: "atl1-core1" }}
              />
            </Menu>
          </AuthContext>
        </CurrentBranchProvider>
      );

      // THEN
      await expect
        .element(component.getByRole("menuitem", { name: "Run generate_config" }))
        .toBeVisible();
      expect(component.getByText("Checks").query()).toBeNull();
      expect(getObjectPermissions).not.toHaveBeenCalled();
      expect(checkDefinitionRequests()).toEqual([]);
    });

    test("stays hidden on a branch where check instances are denied, while Generators shows", async () => {
      // GIVEN
      mockCheckDefinitions([definition("check_device")]);
      vi.mocked(getNodeGeneratorDefinitions).mockResolvedValue([definition("generate_config")]);
      vi.mocked(getObjectPermissions).mockResolvedValue({
        ...PERMISSION_ALLOW_ALL,
        create: { isAllowed: false, message: "You don't have permission to create this object." },
      });

      // WHEN
      const component = await render(
        <CurrentBranchProvider
          value={{ currentBranch: generateBranch(), setCurrentBranch: () => {} }}
        >
          <AuthContext value={signedIn}>
            <Menu aria-label="Node actions">
              <NodeGeneratorsMenuSection
                node={{ id: "router-a", __typename: "InfraDevice", display_label: "atl1-core1" }}
              />
              <NodeChecksMenuSection node={router} />
            </Menu>
            <CheckInstancePermissionsLoadedMarker />
          </AuthContext>
        </CurrentBranchProvider>
      );

      // THEN
      await expect
        .element(component.getByRole("menuitem", { name: "Run generate_config" }))
        .toBeVisible();
      await expect.element(component.getByText(CHECK_INSTANCE_PERMISSIONS_LOADED)).toBeVisible();
      expect(vi.mocked(getObjectPermissions).mock.calls.length).toBe(1);
      expect(component.getByText("Checks").query()).toBeNull();
      expect(checkDefinitionRequests()).toEqual([]);
    });
  });
});
