import { afterAll, beforeAll, describe, expect, test, vi } from "vitest";

import { GenericObjectForm } from "@/shared/components/form/generic-object-form";
import { store } from "@/shared/stores";

import { PROFILE_KIND } from "@/entities/nodes/object/domain/model/object-kinds";
import { useGetObjectPermissionsBySubKind } from "@/entities/permission/ui/queries/get-object-permissions-by-sub-kind.query";
import { nodeSchemasAtom, profileSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import {
  generateAttributeSchema,
  generateDetailsSectionSchema,
  generateGenericSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateSectionSchema,
} from "../../../../tests/fake/schema";

vi.mock("@/entities/permission/ui/queries/get-object-permissions-by-sub-kind.query");
vi.mock("@/entities/resource-manager/ui/queries/get-number-pools.query", () => ({
  useGetNumberPools: () => ({ data: [], isPending: false }),
}));

const tagProfileSchema = generateProfileSchema({
  sections: [
    generateDetailsSectionSchema(),
    generateSectionSchema({
      name: "builtin_profile",
      label: "Profile",
      order_weight: -100,
      collapsible: false,
      builtin: true,
    }),
  ],
  attributes: [
    generateAttributeSchema({
      name: "profile_name",
      label: "Profile Name",
      order_weight: 100,
      section: "builtin_profile",
    }),
    generateAttributeSchema({ name: "description", label: "Description", order_weight: 300 }),
  ],
  relationships: [],
});

const profileGenericSchema = (usedBy: string[]) =>
  generateGenericSchema({
    kind: PROFILE_KIND,
    name: "Profile",
    namespace: "Core",
    used_by: usedBy,
  });

const initialNodeSchemas = store.get(nodeSchemasAtom);
const initialProfileSchemas = store.get(profileSchemasAtom);

beforeAll(() => {
  store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "BuiltinTag" })]);
  store.set(profileSchemasAtom, [tagProfileSchema]);
  vi.mocked(useGetObjectPermissionsBySubKind).mockReturnValue({
    data: {},
    isPending: false,
  } as unknown as ReturnType<typeof useGetObjectPermissionsBySubKind>);
});

afterAll(() => {
  store.set(nodeSchemasAtom, initialNodeSchemas);
  store.set(profileSchemasAtom, initialProfileSchemas);
});

describe("GenericObjectForm", () => {
  test("puts the object type selector in the Profile panel once a profile kind is selected", async () => {
    // GIVEN
    const genericSchema = profileGenericSchema(["ProfileBuiltinTag"]);

    // WHEN
    const component = await render(<GenericObjectForm genericSchema={genericSchema} />);

    // THEN
    const profilePanel = component.getByRole("region", { name: "Profile", exact: true });
    await expect.element(profilePanel.getByLabelText("Select an object type")).toBeVisible();
    await expect.element(profilePanel.getByLabelText("Profile Name")).toBeVisible();
  });

  test("shows the object type selector alone until a kind is selected", async () => {
    // GIVEN
    const genericSchema = profileGenericSchema(["ProfileBuiltinTag", "ProfileOtherTag"]);

    // WHEN
    const component = await render(<GenericObjectForm genericSchema={genericSchema} />);

    // THEN
    await expect.element(component.getByLabelText("Select an object type")).toBeVisible();
    expect(component.getByRole("region").elements()).toHaveLength(0);
  });
});
