import { beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { graphqlClient } from "@/shared/api/graphql/client";
import { store } from "@/shared/stores";

import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import { generateNodeSchema } from "../../../../tests/fake/schema";
import { RelationshipInput } from "./relationship-one";

vi.mock("@/shared/api/graphql/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api/graphql/client")>()),
  graphql: (query: string) => query,
  graphqlClient: { query: vi.fn() },
}));

const deviceSchema = generateNodeSchema({
  kind: "InfraDevice",
  name: "Device",
  label: "Device",
  attributes: [],
  relationships: [],
});

const devices = ["spine1", "leaf1"].map((name) => ({
  id: name,
  hfid: [name],
  display_label: name,
  __typename: deviceSchema.kind,
}));

type ListVariables = { limit: number; offset: number; search?: string };

const listRequests = () =>
  vi
    .mocked(graphqlClient.query)
    .mock.calls.map(([request]) => request)
    .filter((request) => String(request.query).includes("GetRelationshipList"))
    .map((request) => request.variables as ListVariables);

describe("RelationshipInput", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    store.set(nodeSchemasAtom, [deviceSchema]);
    vi.mocked(graphqlClient.query).mockImplementation((async ({ variables }: any) => {
      const found = devices.filter(({ id }) => id.includes(variables?.search ?? ""));
      return {
        data: { InfraDevice: { count: found.length, edges: found.map((node) => ({ node })) } },
      };
    }) as any);
  });

  test("lists every node without a search filter when the user opens the dropdown", async () => {
    // GIVEN
    const component = await render(
      <RelationshipInput peer="InfraDevice" value={null} onChange={vi.fn()} />
    );

    // WHEN
    await component.getByText("Select an object").click();

    // THEN
    await expect.element(component.getByRole("option", { name: "spine1" })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "leaf1" })).toBeVisible();
    expect(listRequests()).toHaveLength(1);
    expect(listRequests()[0]).not.toHaveProperty("search");
  });

  test("lists every node again when the user clears the search", async () => {
    // GIVEN
    const component = await render(
      <RelationshipInput peer="InfraDevice" value={null} onChange={vi.fn()} />
    );
    await component.getByText("Select an object").click();
    const searchInput = component.getByRole("combobox").last();
    await searchInput.fill("spine");
    await expect.element(component.getByRole("option", { name: "leaf1" })).not.toBeInTheDocument();
    await expect.element(component.getByRole("option", { name: "spine1" })).toBeVisible();

    // WHEN
    await userEvent.clear(searchInput);

    // THEN
    await expect.element(component.getByRole("option", { name: "leaf1" })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "spine1" })).toBeVisible();
    expect(listRequests().map(({ search }) => search)).not.toContain("");
  });
});
