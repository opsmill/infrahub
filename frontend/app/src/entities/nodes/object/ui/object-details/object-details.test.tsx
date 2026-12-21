import { beforeEach, describe, expect, it, vi } from "vitest";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { ObjectDetails } from "@/entities/nodes/object/ui/object-details/object-details";
import { getRepositoryBranchStatus } from "@/entities/repository/domain/use-cases/get-repository-branch-status";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

import { render } from "../../../../../../tests/components/render";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNodeWithMetadata,
} from "../../../../../../tests/fake/node";
import { generatePermission } from "../../../../../../tests/fake/permission";
import {
  generateAttributeSchema,
  generateDetailsSectionSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
  generateSectionSchema,
  generateTemplateSchema,
} from "../../../../../../tests/fake/schema";

vi.mock("@/entities/repository/domain/use-cases/get-repository-branch-status");
vi.mock("@/entities/repository/ui/repository-push-to-remote-card", () => ({
  RepositoryPushToRemoteCard: () => <p>Push to remote</p>,
}));

const branchStatusMock = vi.mocked(getRepositoryBranchStatus);

const permission = generatePermission();

const attributes = [
  generateAttributeSchema({ name: "name", label: "Name", branch: "agnostic", order_weight: 1000 }),
  generateAttributeSchema({ name: "commit", label: "Commit", branch: "local", order_weight: 2000 }),
];

const tagSchema: ModelSchema = generateNodeSchema({
  kind: "BuiltinTag",
  name: "Tag",
  namespace: "Builtin",
  label: "Tag",
  branch: "aware",
  inherit_from: [],
  attributes,
  relationships: [],
});

const repositorySchema: ModelSchema = generateNodeSchema({
  kind: "CoreRepository",
  name: "Repository",
  namespace: "Core",
  label: "Repository",
  branch: "agnostic",
  inherit_from: ["CoreGenericRepository"],
  attributes,
  relationships: [],
});

const readOnlyRepositorySchema: ModelSchema = generateNodeSchema({
  ...repositorySchema,
  kind: "CoreReadOnlyRepository",
  name: "ReadOnlyRepository",
  label: "Read-only repository",
});

const objectData: NodeObjectWithMetadata = {
  id: "object-1",
  display_label: "demo-object",
  __typename: "BuiltinTag",
  name: generateNodeAttributeWithMetadata({ value: "demo-object" }),
  commit: generateNodeAttributeWithMetadata({ value: "abc1234" }),
};

beforeEach(() => {
  branchStatusMock.mockResolvedValue({ rows: [], count: 0 });
});

describe("ObjectDetails repository kind gate", () => {
  it("renders a single details card for a non-repository kind", async () => {
    const component = await render(
      <ObjectDetails objectSchema={tagSchema} objectData={objectData} permission={permission} />
    );

    await expect.element(component.getByText("Details", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Name", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();

    expect(component.getByText("Details", { exact: true }).elements()).toHaveLength(1);
    expect(component.getByText("On this branch", { exact: true }).elements()).toHaveLength(0);
    expect(component.getByRole("region", { name: "Details" }).elements()).toHaveLength(1);
  });

  it("renders the two-card split for the read-write repository kind", async () => {
    const component = await render(
      <ObjectDetails
        objectSchema={repositorySchema}
        objectData={{ ...objectData, __typename: "CoreRepository" }}
        permission={permission}
      />
    );

    await expect.element(component.getByRole("region", { name: "Details" })).toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "On this branch test-branch" }))
      .toBeVisible();
  });

  it("renders the two-card split for a kind that inherits from the repository generic", async () => {
    const component = await render(
      <ObjectDetails
        objectSchema={readOnlyRepositorySchema}
        objectData={{ ...objectData, __typename: "CoreReadOnlyRepository" }}
        permission={permission}
      />
    );

    await expect.element(component.getByRole("region", { name: "Details" })).toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "On this branch test-branch" }))
      .toBeVisible();
  });
});

const sectionedAttributes = [
  generateAttributeSchema({ name: "name", label: "Name", order_weight: 1000 }),
  generateAttributeSchema({
    name: "lag_mode",
    label: "LAG mode",
    order_weight: 2000,
    section: "lacp",
  }),
  generateAttributeSchema({
    name: "lacp_rate",
    label: "LACP rate",
    order_weight: 3000,
    section: "lacp",
    display: "extra",
  }),
  generateAttributeSchema({
    name: "ip_address",
    label: "IP address",
    order_weight: 4000,
    section: "addressing",
  }),
  generateAttributeSchema({
    name: "internal_id",
    label: "Internal ID",
    order_weight: 5000,
    section: "management",
  }),
];

const sectionedRelationships = [
  generateRelationshipSchema({
    name: "site",
    label: "Site",
    peer: "LocationSite",
    kind: "Attribute",
    cardinality: "one",
    order_weight: 6000,
    section: "addressing",
  }),
  generateRelationshipSchema({
    name: "member_of_groups",
    label: "Groups",
    peer: "CoreGroup",
    kind: "Group",
    cardinality: "many",
    order_weight: 7000,
    section: "membership",
  }),
];

const declaredSections = [
  generateDetailsSectionSchema(),
  generateSectionSchema({ name: "lacp", label: "LACP", order_weight: 2000 }),
  generateSectionSchema({
    name: "addressing",
    label: "Addressing",
    order_weight: 1000,
    description: "Where the interface sits on the network",
  }),
  generateSectionSchema({ name: "membership", label: "Membership", order_weight: 3000 }),
  generateSectionSchema({
    name: "management",
    label: "Management",
    order_weight: 4000,
    collapsed: true,
  }),
];

const sectionedSchema: ModelSchema = generateNodeSchema({
  kind: "InfraInterface",
  name: "Interface",
  namespace: "Infra",
  label: "Interface",
  inherit_from: [],
  sections: declaredSections,
  attributes: sectionedAttributes,
  relationships: sectionedRelationships,
});

const sectionedData: NodeObjectWithMetadata = {
  id: "interface-1",
  display_label: "eth0",
  __typename: "InfraInterface",
  name: generateNodeAttributeWithMetadata({ value: "eth0" }),
  lag_mode: generateNodeAttributeWithMetadata({ value: "active" }),
  lacp_rate: generateNodeAttributeWithMetadata({ value: "fast" }),
  ip_address: generateNodeAttributeWithMetadata({ value: "10.0.0.1/24" }),
  internal_id: generateNodeAttributeWithMetadata({ value: "int-42" }),
  site: generateRelationshipNodeWithMetadata({
    node: { id: "site-1", display_label: "Paris", __typename: "LocationSite" },
  }),
  member_of_groups: { edges: [] },
};

const regionTitles = (component: Awaited<ReturnType<typeof render>>) =>
  component
    .getByRole("region")
    .elements()
    .map((region) => region.querySelector("h2")?.textContent);

const sectionCardNames = (component: Awaited<ReturnType<typeof render>>) =>
  component
    .getByTestId("object-details-section")
    .elements()
    .map((card) => card.getAttribute("data-section"));

const profileSection = generateSectionSchema({
  name: "builtin_profile",
  label: "Profile",
  order_weight: -100,
  collapsible: false,
  builtin: true,
});

const templateSection = generateSectionSchema({
  name: "builtin_template",
  label: "Template",
  order_weight: -100,
  collapsible: false,
  builtin: true,
});

describe("ObjectDetails sections", () => {
  it("renders Details, then the sections with a field by order weight", async () => {
    // GIVEN
    const props = { objectSchema: sectionedSchema, objectData: sectionedData, permission };

    // WHEN
    const component = await render(<ObjectDetails {...props} />);

    // THEN
    await expect.element(component.getByRole("region", { name: "Details" })).toBeVisible();
    expect(regionTitles(component)).toEqual(["Details", "Addressing", "LACP", "Management"]);
  });

  it("gives the Details card the shared test id and the other cards their section name", async () => {
    // GIVEN
    const props = { objectSchema: sectionedSchema, objectData: sectionedData, permission };

    // WHEN
    const component = await render(<ObjectDetails {...props} />);

    // THEN
    await expect.element(component.getByTestId("object-details")).toHaveAccessibleName("Details");
    expect(sectionCardNames(component)).toEqual(["addressing", "lacp", "management"]);
  });

  it("renders each field once, in the card of its section", async () => {
    // GIVEN
    const component = await render(
      <ObjectDetails
        objectSchema={sectionedSchema}
        objectData={sectionedData}
        permission={permission}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Management" }).click();

    // THEN
    for (const label of ["Name", "LAG mode", "IP address", "Site", "Internal ID"]) {
      expect(component.getByText(label, { exact: true }).elements()).toHaveLength(1);
    }
    await expect
      .element(
        component.getByRole("region", { name: "Addressing" }).getByRole("link", { name: "site-1" })
      )
      .toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "LACP" }).getByText("LAG mode"))
      .toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "Management" }).getByText("Internal ID"))
      .toBeVisible();
  });

  it("shows the Extra button only on the card with an extra field", async () => {
    // GIVEN
    const props = { objectSchema: sectionedSchema, objectData: sectionedData, permission };

    // WHEN
    const component = await render(<ObjectDetails {...props} />);

    // THEN
    const lacp = component.getByRole("region", { name: "LACP" });
    await expect.element(lacp.getByRole("button", { name: "Extra" })).toBeVisible();
    expect(component.getByRole("button", { name: "Extra" }).elements()).toHaveLength(1);
  });

  it("shows the extra fields of a card when its Extra button is pressed", async () => {
    // GIVEN
    const component = await render(
      <ObjectDetails
        objectSchema={sectionedSchema}
        objectData={sectionedData}
        permission={permission}
      />
    );
    const lacp = component.getByRole("region", { name: "LACP" });

    // WHEN
    await lacp.getByRole("button", { name: "Extra" }).click();

    // THEN
    await expect.element(lacp.getByText("LACP rate", { exact: true })).toBeVisible();
  });

  it("starts a card collapsed when its section is collapsed", async () => {
    // GIVEN
    const props = { objectSchema: sectionedSchema, objectData: sectionedData, permission };

    // WHEN
    const component = await render(<ObjectDetails {...props} />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Management" }))
      .toHaveAttribute("aria-expanded", "false");
    await expect
      .element(component.getByRole("button", { name: "LACP" }))
      .toHaveAttribute("aria-expanded", "true");
    await expect.element(component.getByText("Internal ID", { exact: true })).not.toBeVisible();
  });

  it("renders a single Details card that cannot collapse for a kind with only the Details section", async () => {
    // GIVEN
    const detailsOnlySchema = generateNodeSchema({
      ...sectionedSchema,
      sections: [generateDetailsSectionSchema()],
      attributes: sectionedAttributes.map((attribute) => ({ ...attribute, section: "details" })),
      relationships: sectionedRelationships.map((relationship) => ({
        ...relationship,
        section: "details",
      })),
    });

    // WHEN
    const component = await render(
      <ObjectDetails
        objectSchema={detailsOnlySchema}
        objectData={sectionedData}
        permission={permission}
      />
    );

    // THEN
    await expect.element(component.getByRole("region", { name: "Details" })).toBeVisible();
    expect(component.getByRole("region").elements()).toHaveLength(1);
    expect(component.getByRole("button", { name: "Details" }).elements()).toHaveLength(0);
  });

  it("renders no Details card when every field is in another section", async () => {
    // GIVEN
    const schemaWithoutDetailsFields = generateNodeSchema({
      ...sectionedSchema,
      attributes: sectionedAttributes.filter((attribute) => attribute.name !== "name"),
    });

    // WHEN
    const component = await render(
      <ObjectDetails
        objectSchema={schemaWithoutDetailsFields}
        objectData={sectionedData}
        permission={permission}
      />
    );

    // THEN
    await expect.element(component.getByRole("region", { name: "Addressing" })).toBeVisible();
    expect(component.getByRole("region", { name: "Details" }).elements()).toHaveLength(0);
  });

  it("shows a pool-allocated attribute inside a section with its pool row", async () => {
    // GIVEN
    const schemaWithPool = generateNodeSchema({
      ...sectionedSchema,
      attributes: [
        ...sectionedAttributes,
        generateAttributeSchema({
          name: "vlan_id",
          label: "VLAN ID",
          kind: "Number",
          order_weight: 2500,
          section: "lacp",
        }),
      ],
      relationships: [
        ...sectionedRelationships,
        generateRelationshipSchema({
          name: "vlan_id_from_resource_pool",
          label: "VLAN ID from pool",
          peer: "CoreNumberPool",
          kind: "Attribute",
          cardinality: "one",
        }),
      ],
    });
    const dataWithPool: NodeObjectWithMetadata = {
      ...sectionedData,
      vlan_id: generateNodeAttributeWithMetadata({ value: 100 }),
      vlan_id_from_resource_pool: generateRelationshipNodeWithMetadata({
        node: { id: "pool-1", display_label: "VLAN pool", __typename: "CoreNumberPool" },
      }),
    };

    // WHEN
    const component = await render(
      <ObjectDetails
        objectSchema={schemaWithPool}
        objectData={dataWithPool}
        permission={permission}
      />
    );

    // THEN
    const lacp = component.getByRole("region", { name: "LACP" });
    await expect.element(lacp.getByText("VLAN ID", { exact: true })).toBeVisible();
    await expect.element(lacp.getByRole("link", { name: "pool-1" })).toBeVisible();
    expect(component.getByText("VLAN ID from pool").elements()).toHaveLength(0);
  });

  it("renders the Profile section of a profile above Details, without a collapse button", async () => {
    // GIVEN
    const profileSchema = generateProfileSchema({
      sections: [...declaredSections, profileSection],
      attributes: [
        generateAttributeSchema({
          name: "profile_name",
          label: "Profile Name",
          order_weight: 100,
          section: "builtin_profile",
        }),
        generateAttributeSchema({
          name: "profile_priority",
          label: "Profile Priority",
          kind: "Number",
          order_weight: 200,
          section: "builtin_profile",
        }),
        ...sectionedAttributes,
      ],
      relationships: sectionedRelationships,
    });

    // WHEN
    const component = await render(
      <ObjectDetails
        objectSchema={profileSchema}
        objectData={{
          ...sectionedData,
          __typename: "ProfileInfraInterface",
          profile_name: generateNodeAttributeWithMetadata({ value: "access-ports" }),
          profile_priority: generateNodeAttributeWithMetadata({ value: 1000 }),
        }}
        permission={permission}
      />
    );

    // THEN
    const profile = component.getByRole("region", { name: "Profile", exact: true });
    await expect.element(profile.getByText("Profile Name", { exact: true })).toBeVisible();
    await expect.element(profile.getByText("Profile Priority", { exact: true })).toBeVisible();
    expect(component.getByRole("button", { name: "Profile", exact: true }).elements()).toHaveLength(
      0
    );
    expect(regionTitles(component)).toEqual([
      "Profile",
      "Details",
      "Addressing",
      "LACP",
      "Management",
    ]);
  });

  it("renders the Template section of an object template above Details, without a collapse button", async () => {
    // GIVEN
    const templateSchema = generateTemplateSchema({
      sections: [...declaredSections, templateSection],
      attributes: [
        generateAttributeSchema({
          name: "template_name",
          label: "Template Name",
          order_weight: 100,
          section: "builtin_template",
        }),
        ...sectionedAttributes,
      ],
      relationships: sectionedRelationships,
    });

    // WHEN
    const component = await render(
      <ObjectDetails
        objectSchema={templateSchema}
        objectData={{
          ...sectionedData,
          __typename: "TemplateInfraInterface",
          template_name: generateNodeAttributeWithMetadata({ value: "access-port" }),
        }}
        permission={permission}
      />
    );

    // THEN
    const template = component.getByRole("region", { name: "Template", exact: true });
    await expect.element(template.getByText("Template Name", { exact: true })).toBeVisible();
    expect(
      component.getByRole("button", { name: "Template", exact: true }).elements()
    ).toHaveLength(0);
    expect(regionTitles(component)).toEqual([
      "Template",
      "Details",
      "Addressing",
      "LACP",
      "Management",
    ]);
  });
});
