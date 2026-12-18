import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { AuthContext, type AuthContextType } from "@/entities/authentication/ui/auth-provider";
import { CHECK_INSTANCE_KIND } from "@/entities/checks/domain/model/check-definition";
import { runCheckDefinition } from "@/entities/checks/domain/use-cases/run-check-definition";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import {
  PERMISSION_ALLOW_ALL,
  type Permission,
} from "@/entities/permission/domain/model/permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../../../tests/fake/schema";
import { DetailsButtons } from "./details-buttons";

vi.mock("@/entities/checks/domain/use-cases/run-check-definition");
vi.mock("@/entities/permission/domain/use-cases/get-object-permissions");

const signedIn: AuthContextType = {
  accessToken: "token",
  isAuthenticated: true,
  setToken: () => {},
  user: { id: "user-1" },
};

const checkDefinitionSchema = generateNodeSchema({
  kind: "CoreCheckDefinition",
  name: "CheckDefinition",
  namespace: "Core",
  label: "Check Definition",
});

const permission = PERMISSION_ALLOW_ALL satisfies Permission;

const checkDefinition = (fields: Partial<NodeObject> = {}) =>
  ({
    id: "check-1",
    __typename: "CoreCheckDefinition",
    display_label: "check_device",
    ...fields,
  }) as NodeObject;

const renderButtons = (objectDetailsData: NodeObject) =>
  render(
    <AuthContext value={signedIn}>
      <DetailsButtons
        schema={checkDefinitionSchema}
        objectDetailsData={objectDetailsData}
        permission={permission}
      />
    </AuthContext>
  );

describe("DetailsButtons", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    store.set(nodeSchemasAtom, [
      checkDefinitionSchema,
      generateNodeSchema({ kind: CHECK_INSTANCE_KIND }),
    ]);
    store.set(genericSchemasAtom, []);
    vi.mocked(getObjectPermissions).mockResolvedValue(PERMISSION_ALLOW_ALL);
    vi.mocked(runCheckDefinition).mockResolvedValue({ taskId: "task-1" });
  });

  afterEach(async () => {
    await cleanup();
  });

  test("offers to run a check definition with a target group for all or selected targets", async () => {
    // GIVEN
    const component = await renderButtons(
      checkDefinition({
        targets: {
          node: { id: "routers-id", display_label: "routers", __typename: "CoreStandardGroup" },
        },
      })
    );

    // WHEN
    await component.getByRole("button", { name: "Run" }).click();

    // THEN
    await expect.element(component.getByRole("menuitem", { name: "All targets" })).toBeVisible();
    await expect
      .element(component.getByRole("menuitem", { name: "Selected targets" }))
      .toBeVisible();
    expect(runCheckDefinition).not.toHaveBeenCalled();
  });

  test("runs a check definition without a target group at once", async () => {
    // GIVEN
    const component = await renderButtons(checkDefinition({ targets: { node: null } }));

    // WHEN
    await component.getByRole("button", { name: "Run" }).click();

    // THEN
    await expect.poll(() => vi.mocked(runCheckDefinition).mock.calls.length).toBe(1);
    expect(vi.mocked(runCheckDefinition).mock.calls[0]?.[0]).toMatchObject({
      checkDefinitionId: "check-1",
      targetNodeIds: undefined,
    });
  });
});
