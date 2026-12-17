import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { ConfigContext } from "@/entities/config/ui/config-provider";
import { getSchemaHash } from "@/entities/schema/domain/use-cases/get-schema-hash";
import { loadSchema } from "@/entities/schema/domain/use-cases/load-schema";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";
import { SchemaProvider } from "@/entities/schema/ui/providers/schema-provider";

import { render } from "../../../../../tests/components/render";
import { generateConfig } from "../../../../../tests/fake/config";
import { generateEnterpriseObjectPermissionSchema } from "../../../../../tests/fake/object-permission";
import { generateAttributeSchema, generateNodeSchema } from "../../../../../tests/fake/schema";

vi.mock("@/entities/schema/domain/use-cases/get-schema-hash");
vi.mock("@/entities/schema/domain/use-cases/load-schema");

const generateGlobalPermissionSchema = () =>
  generateNodeSchema({
    kind: "CoreGlobalPermission",
    attributes: [
      generateAttributeSchema({
        name: "action",
        kind: "Dropdown",
        choices: [{ name: "merge_branch" }, { name: "manage_ownership" }],
      }),
    ],
  });

const loadSchemaIn = async (edition: string) => {
  const component = await render(
    <ConfigContext value={generateConfig({ installation_type: edition })}>
      <SchemaProvider>Schema loaded</SchemaProvider>
    </ConfigContext>
  );
  await expect.element(component.getByText("Schema loaded")).toBeVisible();
};

const getAttributes = (kind: string) =>
  store.get(nodeSchemasAtom).find((schema) => schema.kind === kind)?.attributes ?? [];

describe("SchemaProvider", () => {
  beforeEach(() => {
    vi.mocked(getSchemaHash).mockResolvedValue("schema-hash");
    vi.mocked(loadSchema).mockResolvedValue({
      main: "schema-hash",
      nodes: [generateEnterpriseObjectPermissionSchema(), generateGlobalPermissionSchema()],
      generics: [],
      profiles: [],
      templates: [],
      namespaces: [],
    } as unknown as Awaited<ReturnType<typeof loadSchema>>);
  });

  afterEach(async () => {
    await cleanup();
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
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
      await loadSchemaIn(edition);

      // THEN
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
      await loadSchemaIn(edition);

      // THEN
      const [action] = getAttributes(kind);
      expect(action?.choices?.map(({ name }) => name)).toEqual(actions);
    }
  );
});
