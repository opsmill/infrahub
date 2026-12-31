import type React from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { ConfigContext } from "@/entities/config/ui/config-provider";
import { getObjectForEditing } from "@/entities/nodes/object/domain/use-cases/get-object-for-editing";
import { useGetObjectForEditing } from "@/entities/nodes/object/ui/queries/get-object-for-editing.query";
import { getSchemaHash } from "@/entities/schema/domain/use-cases/get-schema-hash";
import { loadSchema } from "@/entities/schema/domain/use-cases/load-schema";
import {
  genericSchemasAtom,
  namespacesAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";
import { schemaKindLabelState } from "@/entities/schema/stores/schemaKindLabel.atom";
import { schemaKindNameState } from "@/entities/schema/stores/schemaKindName.atom";
import { SchemaProvider } from "@/entities/schema/ui/providers/schema-provider";

import { render } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";
import { generateConfig } from "../../../../../tests/fake/config";
import { generateEnterpriseObjectPermissionSchema } from "../../../../../tests/fake/object-permission";
import {
  generateAttributeSchema,
  generateGenericSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
  generateTemplateSchema,
} from "../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/get-object-for-editing");
vi.mock("@/entities/schema/domain/use-cases/get-schema-hash");
vi.mock("@/entities/schema/domain/use-cases/load-schema");

type LoadedSchema = Awaited<ReturnType<typeof loadSchema>>;

const globalPermissionSchema = generateNodeSchema({
  kind: "CoreGlobalPermission",
  name: "GlobalPermission",
  namespace: "Core",
  attributes: [
    generateAttributeSchema({
      name: "action",
      kind: "Dropdown",
      choices: [{ name: "merge_branch" }, { name: "manage_ownership" }],
    }),
  ],
});

const contractSchema = generateNodeSchema({
  kind: "InfraContract",
  name: "Contract",
  namespace: "Infra",
  attributes: [
    generateAttributeSchema({ name: "action", enum: ["renew", "hand_over"] }),
    generateAttributeSchema({ name: "applies_to" }),
  ],
});

interface AppProps {
  edition?: string;
  branchName?: string;
  children?: React.ReactNode;
}

function App({ edition = "community", branchName = "branch-a", children = "App" }: AppProps) {
  return (
    <ConfigContext value={generateConfig({ installation_type: edition })}>
      <CurrentBranchProvider
        value={{
          currentBranch: generateBranch({ name: branchName }),
          setCurrentBranch: () => {},
        }}
      >
        <SchemaProvider>{children}</SchemaProvider>
      </CurrentBranchProvider>
    </ConfigContext>
  );
}

const getAttributes = (kind: string) =>
  store.get(nodeSchemasAtom).find((schema) => schema.kind === kind)?.attributes ?? [];

const getNames = (schemas: Array<{ name: string }>) => schemas.map(({ name }) => name);

describe("SchemaProvider", () => {
  beforeEach(() => {
    const schema: LoadedSchema = {
      main: "hash-a",
      nodes: [generateEnterpriseObjectPermissionSchema(), globalPermissionSchema, contractSchema],
    };
    vi.mocked(getSchemaHash).mockResolvedValue("hash-a");
    vi.mocked(loadSchema).mockResolvedValue(structuredClone(schema));
  });

  afterEach(async () => {
    await cleanup();
    store.set(nodeSchemasAtom, []);
    store.set(genericSchemasAtom, []);
    store.set(profileSchemasAtom, []);
    store.set(templateSchemasAtom, []);
    store.set(namespacesAtom, []);
    store.set(schemaKindNameState, {});
    store.set(schemaKindLabelState, {});
    vi.resetAllMocks();
  });

  test("the app waits for the schema", async () => {
    // GIVEN
    vi.mocked(loadSchema).mockReturnValue(new Promise(() => {}));

    // WHEN
    const component = await render(<App />);

    // THEN
    await expect.poll(() => loadSchema).toHaveBeenCalled();
    await expect.element(component.getByText("Loading schemas...")).toBeVisible();
    await expect.element(component.getByText("App", { exact: true })).not.toBeInTheDocument();
  });

  test("every part of the schema is ready once the app opens", async () => {
    // GIVEN
    const schema: LoadedSchema = {
      main: "hash-a",
      nodes: [
        generateNodeSchema({ kind: "InfraSite", name: "Site", label: "Location" }),
        generateNodeSchema({
          kind: "InfraDevice",
          name: "device",
          label: "Network device",
          attributes: [
            generateAttributeSchema({ name: "status", order_weight: 2000 }),
            generateAttributeSchema({ name: "hostname", order_weight: 1000 }),
          ],
          relationships: [
            generateRelationshipSchema({ name: "tags", order_weight: 4000 }),
            generateRelationshipSchema({ name: "site", order_weight: 3000 }),
          ],
        }),
      ],
      generics: [
        generateGenericSchema({ kind: "InfraService", name: "Service", label: "Service" }),
        generateGenericSchema({ kind: "InfraEndpoint", name: "Endpoint", label: "Any endpoint" }),
      ],
      profiles: [
        generateProfileSchema({
          kind: "ProfileInfraSite",
          name: "InfraSite",
          label: "Site profile",
        }),
        generateProfileSchema({
          kind: "ProfileInfraDevice",
          name: "InfraDevice",
          label: "Device profile",
        }),
      ],
      templates: [
        generateTemplateSchema({
          kind: "TemplateInfraSite",
          name: "InfraSite",
          label: "Site template",
        }),
        generateTemplateSchema({
          kind: "TemplateInfraDevice",
          name: "InfraDevice",
          label: "Device template",
        }),
      ],
      namespaces: [
        { name: "Infra", user_editable: true },
        { name: "Builtin", user_editable: false },
      ],
    };
    vi.mocked(loadSchema).mockResolvedValue(schema);

    // WHEN
    const component = await render(<App />);

    // THEN
    await expect.element(component.getByText("App", { exact: true })).toBeVisible();
    expect(getNames(store.get(nodeSchemasAtom))).toEqual(["device", "Site"]);
    expect(getNames(store.get(genericSchemasAtom))).toEqual(["Endpoint", "Service"]);
    expect(getNames(store.get(profileSchemasAtom))).toEqual(["InfraDevice", "InfraSite"]);
    expect(getNames(store.get(templateSchemasAtom))).toEqual(["InfraDevice", "InfraSite"]);
    expect(getNames(store.get(namespacesAtom))).toEqual(["Builtin", "Infra"]);
    const [device] = store.get(nodeSchemasAtom);
    expect(getNames(device?.attributes ?? [])).toEqual(["hostname", "status"]);
    expect(getNames(device?.relationships ?? [])).toEqual(["site", "tags"]);
    expect(store.get(schemaKindNameState)).toEqual({
      InfraDevice: "device",
      InfraSite: "Site",
      InfraEndpoint: "Endpoint",
      InfraService: "Service",
      ProfileInfraDevice: "InfraDevice",
      ProfileInfraSite: "InfraSite",
      TemplateInfraDevice: "InfraDevice",
      TemplateInfraSite: "InfraSite",
      SchemaAttribute: "Attribute",
      SchemaRelationship: "Relationship",
      NodeKind: "Node",
    });
    expect(store.get(schemaKindLabelState)).toEqual({
      InfraDevice: "Network device",
      InfraSite: "Location",
      InfraEndpoint: "Any endpoint",
      InfraService: "Service",
      ProfileInfraDevice: "Device profile",
      ProfileInfraSite: "Site profile",
      TemplateInfraDevice: "Device template",
      TemplateInfraSite: "Site template",
    });
  });

  test("a schema with missing parts still opens the app", async () => {
    // GIVEN
    store.set(genericSchemasAtom, [generateGenericSchema()]);
    vi.mocked(loadSchema).mockResolvedValue({
      main: "hash-a",
      nodes: [generateNodeSchema({ attributes: undefined, relationships: undefined })],
    });

    // WHEN
    const component = await render(<App />);

    // THEN
    await expect.element(component.getByText("App", { exact: true })).toBeVisible();
    expect(store.get(nodeSchemasAtom)).toMatchObject([{ attributes: [], relationships: [] }]);
    expect(store.get(genericSchemasAtom)).toEqual([]);
    expect(store.get(profileSchemasAtom)).toEqual([]);
    expect(store.get(templateSchemasAtom)).toEqual([]);
    expect(store.get(namespacesAtom)).toEqual([]);
  });

  test.each([
    { request: "hash", useCase: getSchemaHash },
    { request: "schema", useCase: loadSchema },
  ])("a failed $request load shows the reason instead of the app", async ({ useCase }) => {
    // GIVEN
    vi.mocked(useCase).mockRejectedValue(new Error("The server is not reachable"));

    // WHEN
    const component = await render(<App />);

    // THEN
    await expect.element(component.getByText("The server is not reachable")).toBeVisible();
    await expect.element(component.getByText("App", { exact: true })).not.toBeInTheDocument();
  });

  test("switching to a branch with the same schema keeps the page as it was", async () => {
    // GIVEN
    const page = <input aria-label="Draft" />;
    const component = await render(<App branchName="branch-a">{page}</App>);
    await component.getByLabelText("Draft").fill("Half-written name");

    // WHEN
    await component.rerender(<App branchName="branch-b">{page}</App>);

    // THEN
    await expect
      .poll(() => loadSchema)
      .toHaveBeenCalledWith(expect.objectContaining({ branchName: "branch-b" }));
    await expect.element(component.getByLabelText("Draft")).toHaveValue("Half-written name");
  });

  test("an edit query waits for the new branch's template target", async () => {
    const template = generateTemplateSchema({ name: "InfraDevice", kind: "TemplateInfraDevice" });
    function Editor() {
      useGetObjectForEditing({
        objectKind: "TemplateInfraDevice",
        objectId: "test",
        schema: template,
      });
      return null;
    }
    vi.mocked(getObjectForEditing).mockReturnValue(new Promise(() => {}));
    const component = await render(
      <App>
        <Editor />
      </App>
    );
    await expect
      .poll(() => getObjectForEditing)
      .toHaveBeenCalledWith(expect.objectContaining({ branchName: "branch-a" }));
    vi.mocked(getObjectForEditing).mockClear();
    vi.mocked(getSchemaHash).mockResolvedValue("hash-b");
    const target = generateNodeSchema({
      kind: "InfraDevice",
      relationships: [generateRelationshipSchema({ name: "profiles" })],
    });
    vi.mocked(loadSchema).mockResolvedValue({ main: "hash-b", nodes: [target] });
    await component.rerender(
      <App branchName="branch-b">
        <Editor />
      </App>
    );
    await expect
      .poll(() => vi.mocked(getObjectForEditing).mock.calls[0]?.[0])
      .toMatchObject({
        branchName: "branch-b",
        templateTarget: { kind: "InfraDevice", relationships: [{ name: "profiles" }] },
      });
  });

  test("switching to a branch with another schema hides the page until that schema loads", async () => {
    // GIVEN
    const component = await render(<App branchName="branch-a" />);
    await expect.element(component.getByText("App", { exact: true })).toBeVisible();
    vi.mocked(getSchemaHash).mockResolvedValue("hash-b");
    vi.mocked(loadSchema).mockReturnValue(new Promise(() => {}));

    // WHEN
    await component.rerender(<App branchName="branch-b" />);

    // THEN
    await expect.element(component.getByText("Loading schemas...")).toBeVisible();
    await expect.element(component.getByText("App", { exact: true })).not.toBeInTheDocument();
  });

  test("the new branch's schema replaces the old one", async () => {
    // GIVEN
    const component = await render(<App branchName="branch-a" />);
    await expect.element(component.getByText("App", { exact: true })).toBeVisible();
    vi.mocked(getSchemaHash).mockImplementation(async ({ branchName }) =>
      branchName === "branch-b" ? "hash-b" : "hash-a"
    );
    vi.mocked(loadSchema).mockImplementation(async ({ branchName }) =>
      branchName === "branch-b"
        ? { main: "hash-b", nodes: [generateNodeSchema({ kind: "InfraCircuit", name: "Circuit" })] }
        : { main: "hash-a", nodes: [contractSchema] }
    );

    // WHEN
    await component.rerender(<App branchName="branch-b" />);

    // THEN
    await expect.poll(() => getNames(store.get(nodeSchemasAtom))).toEqual(["Circuit"]);
    await expect.element(component.getByText("App", { exact: true })).toBeVisible();
    expect(store.get(schemaKindNameState)).not.toHaveProperty("InfraContract");
  });

  test.each([
    { edition: "enterprise", isOffered: true },
    { edition: "community", isOffered: false },
  ])(
    "offers owner-based object permissions only where they can be saved ($edition)",
    async ({ edition, isOffered }) => {
      // GIVEN
      const kind = "CoreObjectPermission";

      // WHEN
      const component = await render(<App edition={edition} />);

      // THEN
      await expect.element(component.getByText("App", { exact: true })).toBeVisible();
      const attributes = getAttributes(kind);
      const action = attributes.find(({ name }) => name === "action");
      expect(action?.enum).toContain("update");
      expect(action?.enum?.includes("hand_over")).toBe(isOffered);
      expect(attributes.some(({ name }) => name === "applies_to")).toBe(isOffered);
    }
  );

  test.each([
    { edition: "enterprise", actions: ["merge_branch", "manage_ownership"] },
    { edition: "community", actions: ["merge_branch"] },
  ])(
    "offers the right to manage ownership only where it can be saved ($edition)",
    async ({ edition, actions }) => {
      // GIVEN
      const kind = "CoreGlobalPermission";

      // WHEN
      const component = await render(<App edition={edition} />);

      // THEN
      await expect.element(component.getByText("App", { exact: true })).toBeVisible();
      const [action] = getAttributes(kind);
      expect(action?.choices?.map(({ name }) => name)).toEqual(actions);
    }
  );

  test("Community keeps the same names on other kinds", async () => {
    // GIVEN
    const kind = "InfraContract";

    // WHEN
    const component = await render(<App edition="community" />);

    // THEN
    await expect.element(component.getByText("App", { exact: true })).toBeVisible();
    const attributes = getAttributes(kind);
    expect(getNames(attributes)).toEqual(["action", "applies_to"]);
    expect(attributes[0]?.enum).toEqual(["renew", "hand_over"]);
  });
});
