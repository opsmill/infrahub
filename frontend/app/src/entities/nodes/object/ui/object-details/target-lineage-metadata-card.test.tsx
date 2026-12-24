import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterAll, beforeEach, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { TargetLineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import { getTargetLineageMetadata } from "@/entities/nodes/object/domain/use-cases/get-target-lineage-metadata";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import {
  generateFieldMetadata,
  generateLineageMetadata,
  generateNodeAttributeWithMetadata,
  generateNodeCore,
  generateOwnersLineageMetadata,
  generateRelationshipNodeWithMetadata,
} from "../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { TargetLineageMetadataCard } from "./target-lineage-metadata-card";

vi.mock("@/entities/nodes/object/domain/use-cases/get-target-lineage-metadata");

const profileSchema = generateProfileSchema({
  kind: "ProfileInfraDevice",
  name: "InfraDevice",
  attributes: [
    generateAttributeSchema({ name: "profile_name", label: "Profile Name", order_weight: 1000 }),
    generateAttributeSchema({ name: "description", label: "Description", order_weight: 2000 }),
    generateAttributeSchema({ name: "role", label: "Role", order_weight: 3000 }),
    generateAttributeSchema({
      name: "serial",
      label: "Serial",
      order_weight: 4000,
      display: "extra",
    }),
  ],
  relationships: [
    generateRelationshipSchema({
      name: "site",
      label: "Site",
      peer: "LocationSite",
      cardinality: "one",
      order_weight: 5000,
    }),
    generateRelationshipSchema({
      name: "tags",
      label: "Tags",
      peer: "BuiltinTag",
      cardinality: "many",
      order_weight: 6000,
    }),
    generateRelationshipSchema({
      name: "primary_address",
      label: "Primary address",
      peer: "IpamIPAddress",
      cardinality: "one",
      order_weight: 7000,
    }),
  ],
});

const deviceSchema = generateNodeSchema({
  kind: "InfraDevice",
  name: "Device",
  namespace: "Infra",
  attributes: [
    generateAttributeSchema({ name: "description" }),
    generateAttributeSchema({ name: "role" }),
    generateAttributeSchema({ name: "serial" }),
  ],
  relationships: [
    generateRelationshipSchema({ name: "site", peer: "LocationSite", cardinality: "one" }),
    generateRelationshipSchema({ name: "tags", peer: "BuiltinTag", cardinality: "many" }),
    generateRelationshipSchema({
      name: "primary_address",
      peer: "IpamIPAddress",
      cardinality: "one",
      read_only: true,
    }),
  ],
});

const profileData: NodeObjectWithMetadata = {
  id: "profile-1",
  display_label: "Edge devices",
  __typename: "ProfileInfraDevice",
  profile_name: generateNodeAttributeWithMetadata({ value: "Edge devices" }),
  description: generateNodeAttributeWithMetadata({ value: "Defaults for edge devices" }),
  role: generateNodeAttributeWithMetadata({ value: "edge" }),
  serial: generateNodeAttributeWithMetadata({ value: "SN-1" }),
  site: generateRelationshipNodeWithMetadata({
    node: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
  }),
  tags: {
    edges: [
      {
        node: { id: "tag-1", display_label: "blue", __typename: "BuiltinTag" },
        properties: { updated_at: null, source: null, owner: null },
      },
    ],
    ...generateFieldMetadata(),
  },
  primary_address: generateRelationshipNodeWithMetadata({
    node: { id: "address-1", display_label: "10.0.0.1/32", __typename: "IpamIPAddress" },
  }),
};

const netops = generateNodeCore();
const security = generateNodeCore({ id: "group-security", display_label: "Security" });
const repository = generateNodeCore({
  id: "repository-1",
  display_label: "edge-configuration",
  __typename: "CoreRepository",
});

const NOTHING_GIVEN = generateLineageMetadata({ ownership: { status: "not-set" } });

const generateTargetLineageMetadata = (
  overrides?: Partial<TargetLineageMetadata>
): TargetLineageMetadata => ({
  object: NOTHING_GIVEN,
  fields: {
    description: NOTHING_GIVEN,
    role: NOTHING_GIVEN,
    serial: NOTHING_GIVEN,
    site: NOTHING_GIVEN,
    tags: NOTHING_GIVEN,
    primary_address: NOTHING_GIVEN,
  },
  ...overrides,
});

const renderCard = () =>
  render(<TargetLineageMetadataCard objectSchema={profileSchema} objectData={profileData} />);

const GIVEN_TO_A_FIELD = /given to target objects/;

const givenToTargetObjects = (fieldLabel: string) =>
  new RegExp(`^${fieldLabel}, given to target objects:`);

describe("TargetLineageMetadataCard", () => {
  const initialNodeSchemas = store.get(nodeSchemasAtom);

  beforeEach(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreRepository", name: "Repository", namespace: "Core" }),
      generateNodeSchema({ kind: "LocationSite", name: "Site", namespace: "Location" }),
      generateNodeSchema({ kind: "BuiltinTag", name: "Tag", namespace: "Builtin" }),
      generateNodeSchema({ kind: "IpamIPAddress", name: "IPAddress", namespace: "Ipam" }),
      deviceSchema,
    ]);
  });

  afterAll(() => store.set(nodeSchemasAtom, initialNodeSchemas));

  beforeEach(() => {
    vi.mocked(getTargetLineageMetadata).mockReset();
  });

  it("requests what the profile gives, on the current branch", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(generateTargetLineageMetadata());

    // WHEN
    const component = await renderCard();

    // THEN
    await expect.element(component.getByRole("button", { name: /^Target object/ })).toBeVisible();
    expect(getTargetLineageMetadata).toHaveBeenCalledExactlyOnceWith({
      objectKind: "ProfileInfraDevice",
      objectId: "profile-1",
      branchName: "test-branch",
      atDate: null,
    });
  });

  it("shows what the profile gives to each target object, above the fields", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(
      generateTargetLineageMetadata({
        object: generateOwnersLineageMetadata([netops, security], {
          sources: { nodes: [repository], deletedIds: [] },
        }),
      })
    );

    // WHEN
    const component = await renderCard();

    // THEN
    const targetObject = component.getByRole("button", {
      name: "Target object Owners 2 Source 1",
      exact: true,
    });
    await expect.element(targetObject).toBeVisible();
    const firstField = component.getByText("Profile Name", { exact: true });
    expect(targetObject.element().getBoundingClientRect().bottom).toBeLessThanOrEqual(
      firstField.element().getBoundingClientRect().top
    );
  });

  it("lists the owners and the sources given to each target object when opened", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(
      generateTargetLineageMetadata({
        object: generateOwnersLineageMetadata([netops, security], {
          sources: { nodes: [repository], deletedIds: [] },
        }),
      })
    );
    const component = await renderCard();

    // WHEN
    await component.getByRole("button", { name: /^Target object/ }).click();

    // THEN
    await expect.element(component.getByRole("link", { name: "NetOps" })).toBeVisible();
    await expect.element(component.getByRole("link", { name: "Security" })).toBeVisible();
    await expect.element(component.getByRole("link", { name: "edge-configuration" })).toBeVisible();
  });

  it("shows what an attribute, a relationship of cardinality one and one of cardinality many give", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(
      generateTargetLineageMetadata({
        fields: {
          description: generateOwnersLineageMetadata([netops]),
          role: NOTHING_GIVEN,
          site: generateLineageMetadata({
            ownership: { status: "no-owner", origin: { from: "self" } },
          }),
          tags: generateLineageMetadata({
            ownership: { status: "not-set" },
            sources: { nodes: [repository], deletedIds: [] },
          }),
        },
      })
    );

    // WHEN
    const component = await renderCard();

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Description, given to target objects: Owner 1 Source 0",
          exact: true,
        })
      )
      .toBeVisible();
    await expect
      .element(
        component.getByRole("button", {
          name: "Site, given to target objects: Owner 0 Source 0",
          exact: true,
        })
      )
      .toBeVisible();
    await expect
      .element(
        component.getByRole("button", {
          name: "Tags, given to target objects: Owner inherited Source 1",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("lists the owners that a field gives when opened", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(
      generateTargetLineageMetadata({
        fields: { description: generateOwnersLineageMetadata([netops]) },
      })
    );
    const component = await renderCard();

    // WHEN
    await component.getByRole("button", { name: givenToTargetObjects("Description") }).click();

    // THEN
    await expect.element(component.getByRole("link", { name: "NetOps" })).toBeVisible();
  });

  it("shows a field that gives neither owners nor sources, with inherited owners and no source", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(generateTargetLineageMetadata());

    // WHEN
    const component = await renderCard();

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Role, given to target objects: Owner inherited Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("shows nothing under a relationship that the profile does not set on its target objects", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(generateTargetLineageMetadata());

    // WHEN
    const component = await renderCard();

    // THEN
    await expect
      .element(component.getByRole("button", { name: givenToTargetObjects("Role") }))
      .toBeVisible();
    await expect.element(component.getByText("10.0.0.1/32")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: givenToTargetObjects("Primary address") }))
      .not.toBeInTheDocument();
  });

  it("shows only what each target object gets when the schema of the target objects is not loaded", async () => {
    // GIVEN
    store.set(
      nodeSchemasAtom,
      store.get(nodeSchemasAtom).filter(({ kind }) => kind !== "InfraDevice")
    );
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(generateTargetLineageMetadata());

    // WHEN
    const component = await renderCard();

    // THEN
    await expect.element(component.getByRole("button", { name: /^Target object/ })).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: GIVEN_TO_A_FIELD }))
      .not.toBeInTheDocument();
  });

  it("shows nothing under a field that only the profile has", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(
      generateTargetLineageMetadata({
        fields: { description: generateOwnersLineageMetadata([netops]) },
      })
    );

    // WHEN
    const component = await renderCard();

    // THEN
    await expect
      .element(component.getByRole("button", { name: givenToTargetObjects("Description") }))
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: givenToTargetObjects("Profile Name") }))
      .not.toBeInTheDocument();
  });

  it("shows what an extra field gives once extra fields are shown", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue(
      generateTargetLineageMetadata({ fields: { serial: generateOwnersLineageMetadata([netops]) } })
    );
    const component = await renderCard();

    // WHEN
    await component.getByRole("button", { name: "Extra" }).click();

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Serial, given to target objects: Owner 1 Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("shows the fields of the profile while what it gives loads", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockReturnValue(new Promise(() => {}));

    // WHEN
    const component = await renderCard();

    // THEN
    await expect.element(component.getByText("Defaults for edge devices")).toBeVisible();
    await expect
      .element(component.getByRole("status", { name: "Loading what target objects are given" }))
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: /^Target object/ }))
      .not.toBeInTheDocument();
  });

  it("shows the fields of the profile and the error when what it gives cannot load", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockRejectedValue(new Error("Permission denied"));

    // WHEN
    const component = await renderCard();

    // THEN
    await expect
      .element(component.getByRole("alert"))
      .toHaveTextContent(
        "Cannot load the owners and sources given to target objects: Permission denied"
      );
    await expect.element(component.getByText("Defaults for edge devices")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: GIVEN_TO_A_FIELD }))
      .not.toBeInTheDocument();
  });

  it("replaces what the profile gives with the error when a later request fails", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata)
      .mockResolvedValueOnce(
        generateTargetLineageMetadata({
          fields: { description: generateOwnersLineageMetadata([netops]) },
        })
      )
      .mockRejectedValue(new Error("Permission denied"));
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const component = await render(
      <QueryClientProvider client={queryClient}>
        <TargetLineageMetadataCard objectSchema={profileSchema} objectData={profileData} />
      </QueryClientProvider>
    );
    await expect
      .element(component.getByRole("button", { name: givenToTargetObjects("Description") }))
      .toBeVisible();

    // WHEN
    await queryClient.invalidateQueries();

    // THEN
    await expect
      .element(component.getByRole("alert"))
      .toHaveTextContent(
        "Cannot load the owners and sources given to target objects: Permission denied"
      );
    await expect
      .element(component.getByRole("button", { name: GIVEN_TO_A_FIELD }))
      .not.toBeInTheDocument();
    await expect
      .element(component.getByRole("button", { name: /^Target object/ }))
      .not.toBeInTheDocument();
  });

  it("shows only the fields where owners do not apply", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadata).mockResolvedValue({
      object: generateLineageMetadata({ ownership: null }),
      fields: {},
    });

    // WHEN
    const component = await renderCard();

    // THEN
    await expect.element(component.getByText("Defaults for edge devices")).toBeVisible();
    await expect
      .element(component.getByRole("status", { name: "Loading what target objects are given" }))
      .not.toBeInTheDocument();
    await expect
      .element(component.getByRole("button", { name: /^Target object/ }))
      .not.toBeInTheDocument();
  });
});
