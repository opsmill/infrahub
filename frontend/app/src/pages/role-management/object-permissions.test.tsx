import { afterAll, afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { ConfigContext } from "@/entities/config/ui/config-provider";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { useObjects } from "@/entities/nodes/object/ui/queries/get-objects.query";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { getSchemaHash } from "@/entities/schema/domain/use-cases/get-schema-hash";
import { loadSchema } from "@/entities/schema/domain/use-cases/load-schema";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";
import { SchemaProvider } from "@/entities/schema/ui/providers/schema-provider";

import { render } from "../../../tests/components/render";
import { generateConfig } from "../../../tests/fake/config";
import { generateObjectPermissionSchema } from "../../../tests/fake/object-permission";
import { generatePermission } from "../../../tests/fake/permission";
import { generateAttributeSchema, generateNodeSchema } from "../../../tests/fake/schema";
import { Component as ObjectPermissionsPage } from "./object-permissions";

vi.mock("@/entities/nodes/object/ui/queries/get-objects.query", () => ({
  useObjects: vi.fn(),
}));

vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query", () => ({
  useObjectsCount: vi.fn(),
}));

vi.mock("@/entities/schema/domain/use-cases/get-schema-hash");
vi.mock("@/entities/schema/domain/use-cases/load-schema");

vi.mock("@/entities/permission/ui/queries/get-object-permissions.query", () => ({
  useGetObjectPermissions: vi.fn(),
}));

const { attributes = [], ...objectPermissionSchema } = generateObjectPermissionSchema();
const schemaWithAppliesTo = {
  ...objectPermissionSchema,
  attributes: [
    ...attributes,
    generateAttributeSchema({
      name: "applies_to",
      label: "Applies to",
      kind: "Text",
      enum: ["all_objects", "owned_objects", "objects_without_owners"],
      default_value: "all_objects",
    }),
  ],
};

const accountRoleSchema = generateNodeSchema({
  kind: "CoreAccountRole",
  name: "AccountRole",
  namespace: "Core",
  label: "Account Role",
});

const generatePermissionRow = (id: string, appliesTo: string): NodeObject => ({
  id,
  __typename: "CoreObjectPermission",
  display_label: `permission ${id}`,
  action: { value: "update" },
  decision: { value: 6 },
  applies_to: { value: appliesTo },
  roles: { edges: [] },
});

const renderPage = (installationType: string) =>
  render(
    <ConfigContext value={generateConfig({ installation_type: installationType })}>
      <SchemaProvider>
        <ObjectPermissionsPage />
      </SchemaProvider>
    </ConfigContext>
  );

const getRequestedAttributes = () =>
  vi
    .mocked(useObjects)
    .mock.lastCall?.[0].getAttributesVisible?.(
      vi.mocked(useObjects).mock.lastCall?.[0].schema.attributes ?? []
    )
    .map(({ name }) => name);

const initialNodeSchemas = store.get(nodeSchemasAtom);

describe("Object permissions page", () => {
  afterAll(() => {
    store.set(nodeSchemasAtom, initialNodeSchemas);
  });

  beforeEach(() => {
    vi.mocked(getSchemaHash).mockResolvedValue("schema-hash");
    vi.mocked(loadSchema).mockResolvedValue({
      main: "schema-hash",
      nodes: [schemaWithAppliesTo, accountRoleSchema],
      generics: [],
      profiles: [],
      templates: [],
      namespaces: [],
    } as unknown as Awaited<ReturnType<typeof loadSchema>>);
    vi.mocked(useGetObjectPermissions).mockReturnValue({
      data: generatePermission(),
      error: null,
      isPending: false,
    } as unknown as ReturnType<typeof useGetObjectPermissions>);
    vi.mocked(useObjects).mockReturnValue({
      data: {
        pages: [
          [
            generatePermissionRow("1", "all_objects"),
            generatePermissionRow("2", "owned_objects"),
            generatePermissionRow("3", "objects_without_owners"),
          ],
        ],
        pageParams: [],
      },
      error: null,
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isPending: false,
      isFetchingNextPage: false,
    } as unknown as ReturnType<typeof useObjects>);
    vi.mocked(useObjectsCount).mockReturnValue({
      data: 3,
    } as unknown as ReturnType<typeof useObjectsCount>);
  });

  afterEach(async () => {
    // A filter written to the URL re-renders the page, so it must be gone before the mocks reset.
    await cleanup();
    vi.resetAllMocks();
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("tells Enterprise administrators which nodes each permission applies to", async () => {
    // GIVEN
    const installationType = "enterprise";

    // WHEN
    const component = await renderPage(installationType);

    // THEN
    await expect.element(component.getByText("All nodes", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Nodes their groups own")).toBeVisible();
    await expect.element(component.getByText("Nodes without owners")).toBeVisible();
    const headers = component
      .getByRole("button", { name: /^(Action|Applies to|Decision|Roles)$/ })
      .elements()
      .map((header) => header.textContent);
    expect(headers).toEqual(["Action", "Applies to", "Decision", "Roles"]);
  });

  test("lets Enterprise administrators filter permissions by the nodes they apply to", async () => {
    // GIVEN
    const component = await renderPage("enterprise");
    await component.getByRole("button", { name: "Applies to" }).click();
    await component.getByRole("menuitem", { name: "Filter" }).click();
    await component.getByRole("button", { name: "select nodes" }).click();
    await component.getByRole("option", { name: "Nodes without owners" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => vi.mocked(useObjects).mock.lastCall?.[0].filters)
      .toEqual([{ name: "applies_to__value", value: "objects_without_owners" }]);
    await expect
      .element(component.getByRole("row", { name: /Applies to.*Nodes without owners/ }))
      .toBeVisible();
  });

  test("requests no Enterprise value in Community", async () => {
    // GIVEN
    const installationType = "community";

    // WHEN
    const component = await renderPage(installationType);

    // THEN
    await expect.element(component.getByRole("button", { name: "Decision" })).toBeVisible();
    await expect.element(component.getByText("Applies to")).not.toBeInTheDocument();
    expect(getRequestedAttributes()).toEqual(["action", "decision"]);
  });

  test("offers no Enterprise filter in Community", async () => {
    // GIVEN
    const component = await renderPage("community");

    // WHEN
    await component.getByRole("button", { name: "Filter" }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "Decision" })).toBeVisible();
    await expect
      .element(component.getByRole("option", { name: "Applies to" }))
      .not.toBeInTheDocument();
  });

  test("offers no Enterprise sort in Community", async () => {
    // GIVEN
    const component = await renderPage("community");
    await component.getByRole("button", { name: "Sort" }).click();

    // WHEN
    await component.getByRole("button", { name: /sort/i }).last().click();

    // THEN
    await expect.element(component.getByText("Decision").last()).toBeVisible();
    await expect.element(component.getByText("Applies to")).not.toBeInTheDocument();
  });
});
