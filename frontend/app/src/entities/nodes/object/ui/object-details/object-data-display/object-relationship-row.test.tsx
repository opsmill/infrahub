import { beforeEach, describe, expect, it } from "vitest";
import { userEvent } from "vitest/browser";

import { BranchStatus } from "@/shared/api/graphql/generated/types";
import { store } from "@/shared/stores";

import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import type {
  NodeCore,
  NodeObjectWithMetadata,
  NodeRelationshipManyWithMetadata,
  NodeRelationshipOneWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import type { PermissionDecisionData } from "@/entities/permission/domain/model/permission";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { nodeSchemasAtom, profileSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../../tests/components/render";
import { visibleOpacity } from "../../../../../../../tests/components/utils";
import { generateBranch } from "../../../../../../../tests/fake/branch";
import { generateFieldMetadata } from "../../../../../../../tests/fake/node";
import {
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
} from "../../../../../../../tests/fake/schema";
import { ObjectRelationshipRow } from "./object-relationship-row";

const node = (id: string, displayLabel: string, kind: string): NodeCore => ({
  id,
  display_label: displayLabel,
  __typename: kind,
});

const NETOPS = node("group-netops", "NetOps", "CoreAccountGroup");
const REPOSITORY = node("repo-1", "infrahub-demo", "CoreRepository");
const PROFILE = node("profile-1", "Edge devices", "ProfileTestDevice");

const linkProperties = {
  updated_at: "2024-01-01T00:00:00Z",
  source: null,
  owner: null,
};

const objectData: NodeObjectWithMetadata = {
  id: "device-1",
  display_label: "atl1-core1",
  __typename: "TestDevice",
};

const ownersFromProfile: LineageMetadata = {
  ownership: {
    status: "has-owners",
    origin: { from: "profile", node: PROFILE },
    owners: { nodes: [NETOPS], deletedIds: [] },
  },
  sources: { nodes: [REPOSITORY], deletedIds: [] },
};

const renderRow = ({
  relationshipSchema,
  relationshipData,
  branchStatus = BranchStatus.OPEN,
}: {
  relationshipSchema: RelationshipSchema;
  relationshipData: NodeRelationshipOneWithMetadata | NodeRelationshipManyWithMetadata;
  branchStatus?: BranchStatus;
}) =>
  render(
    <CurrentBranchProvider
      value={{
        currentBranch: generateBranch({ status: branchStatus }),
        setCurrentBranch: () => {},
      }}
    >
      <ObjectRelationshipRow
        objectData={objectData}
        relationshipSchema={relationshipSchema}
        relationshipData={relationshipData}
      />
    </CurrentBranchProvider>
  );

const termNames = (component: Awaited<ReturnType<typeof render>>) =>
  component
    .getByTestId("metadata-tooltip")
    .getByRole("term")
    .elements()
    .map((term) => term.textContent);

describe("ObjectRelationshipRow", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({
        kind: "TestPeer",
        name: "Peer",
        namespace: "Test",
        display_labels: ["name__value"],
      }),
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreRepository", name: "Repository", namespace: "Core" }),
    ]);
    store.set(profileSchemasAtom, [
      generateProfileSchema({
        kind: "ProfileTestDevice",
        name: "TestDevice",
        namespace: "Profile",
      }),
    ]);
  });

  describe("Cardinality one", () => {
    const relationshipSchemaOne: RelationshipSchema = generateRelationshipSchema({
      name: "site",
      label: "Site",
      peer: "TestPeer",
      cardinality: "one",
      read_only: false,
    });

    const relationshipDataWithNode: NodeRelationshipOneWithMetadata = {
      node: { id: "node-123", display_label: "atl1", __typename: "TestPeer" },
      properties: linkProperties,
      ...generateFieldMetadata(),
    };

    const relationshipDataWithoutNode: NodeRelationshipOneWithMetadata = {
      node: null,
      properties: linkProperties,
      ...generateFieldMetadata(),
    };

    it("renders relationship label and link to related node", async () => {
      // GIVEN
      const props = {
        relationshipSchema: relationshipSchemaOne,
        relationshipData: relationshipDataWithNode,
      };

      // WHEN
      const component = await renderRow(props);

      // THEN
      await expect.element(component.getByText("Site", { exact: true })).toBeVisible();
      const link = component.getByRole("link", { name: "atl1" });
      await expect.element(link).toBeVisible();
      await expect
        .element(link)
        .toHaveAttribute("href", "/objects/TestPeer/node-123?branch=test-branch");
    });

    it("shows a dash and the owners of a relationship without peer", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithoutNode, ...ownersFromProfile },
      });

      // WHEN
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      await expect.element(component.getByText("-", { exact: true })).toBeVisible();
      expect(termNames(component)).toEqual(["Owner", "Source"]);
      await expect
        .element(component.getByTestId("metadata-tooltip").getByRole("button", { name: "NetOps" }))
        .toBeVisible();
    });

    it("offers to edit the owners and sources of a relationship without peer", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithoutNode, permissions: { edit: "ALLOW" } },
      });

      // WHEN
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      await expect.element(component.getByRole("button", { name: "Edit metadata" })).toBeEnabled();
    });

    it("shows the owners, then the source, under the label, and not the metadata of the link", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithNode, ...ownersFromProfile },
      });

      // WHEN
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      const popover = component.getByTestId("metadata-tooltip");
      await expect.element(popover.getByText("Site", { exact: true })).toBeVisible();
      expect(termNames(component)).toEqual(["Owner", "Source"]);
      await expect.element(popover.getByRole("button", { name: "NetOps" })).toBeVisible();
      await expect
        .element(popover.getByRole("link", { name: "infrahub-demo" }))
        .toHaveAttribute("href", "/objects/CoreRepository/repo-1?branch=test-branch");
      await expect.element(popover.getByText("Updated at")).not.toBeInTheDocument();
      await expect.element(popover.getByText("Update time")).not.toBeInTheDocument();
    });

    it("lists the owners under the profile that gives them", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithNode, ...ownersFromProfile },
      });
      await component.getByRole("button", { name: "View metadata" }).click();

      // WHEN
      await component.getByRole("button", { name: "NetOps" }).click();

      // THEN
      await expect.element(component.getByText("Inherited from")).toBeVisible();
      await expect
        .element(component.getByRole("link", { name: "Edge devices" }))
        .toHaveAttribute("href", "/objects/ProfileTestDevice/profile-1?branch=test-branch");
      await expect
        .element(component.getByRole("link", { name: "NetOps" }))
        .toHaveAttribute("href", "/objects/CoreAccountGroup/group-netops?branch=test-branch");
    });

    it.each<{ case: string; edit: PermissionDecisionData | null; isEnabled: boolean }>([
      { case: "can edit the relationship", edit: "ALLOW", isEnabled: true },
      { case: "cannot edit the relationship", edit: "DENY", isEnabled: false },
      { case: "has no permissions in the data", edit: null, isEnabled: false },
    ])("offers to edit the metadata only when the user $case", async ({ edit, isEnabled }) => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithNode, permissions: edit ? { edit } : null },
      });

      // WHEN
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      const editButton = component.getByRole("button", { name: "Edit metadata" });
      await expect.element(editButton).toBeVisible();
      if (isEnabled) {
        await expect.element(editButton).toBeEnabled();
      } else {
        await expect.element(editButton).toBeDisabled();
      }
    });

    it("does not offer to edit the metadata on a merged branch", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithNode, permissions: { edit: "ALLOW" } },
        branchStatus: BranchStatus.MERGED,
      });

      // WHEN
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      await expect.element(component.getByRole("button", { name: "Edit metadata" })).toBeDisabled();
    });

    it("shows the lock when the user cannot edit the relationship", async () => {
      // WHEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithNode, permissions: { edit: "DENY" } },
      });

      // THEN
      await expect
        .element(component.getByRole("button", { name: "Why can't I edit Site?" }))
        .toBeVisible();
    });

    it("shows the lock of a relationship without a peer", async () => {
      // WHEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithoutNode, permissions: { edit: "DENY" } },
      });

      // THEN
      await expect
        .element(component.getByRole("button", { name: "Why can't I edit Site?" }))
        .toBeVisible();
    });

    it("shows no lock when the user can edit the relationship", async () => {
      // WHEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: { ...relationshipDataWithNode, permissions: { edit: "ALLOW" } },
      });

      // THEN
      await expect.element(component.getByRole("button", { name: "View metadata" })).toBeVisible();
      await expect
        .element(component.getByRole("button", { name: "Why can't I edit Site?" }))
        .not.toBeInTheDocument();
    });

    it("shows no lock on a relationship that is read only in the schema", async () => {
      // WHEN
      const component = await renderRow({
        relationshipSchema: { ...relationshipSchemaOne, read_only: true },
        relationshipData: { ...relationshipDataWithNode, permissions: { edit: "DENY" } },
      });

      // THEN
      await expect.element(component.getByRole("button", { name: "View metadata" })).toBeVisible();
      await expect
        .element(component.getByRole("button", { name: "Why can't I edit Site?" }))
        .not.toBeInTheDocument();
    });

    it("keeps the metadata icon visible while its details are open", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaOne,
        relationshipData: relationshipDataWithNode,
      });
      const metadataButton = component.getByRole("button", { name: "View metadata" });

      // WHEN
      await metadataButton.click();

      // THEN
      await expect.element(component.getByTestId("metadata-tooltip")).toBeVisible();
      const metadataIcon = metadataButton.element().querySelector("iconify-icon");
      await expect.poll(() => visibleOpacity(metadataIcon)).toBe(1);
    });
  });

  describe("Cardinality many", () => {
    const relationshipSchemaMany: RelationshipSchema = generateRelationshipSchema({
      name: "tags",
      label: "Tags",
      peer: "TestPeer",
      cardinality: "many",
      read_only: false,
    });

    const relationshipDataEmpty: NodeRelationshipManyWithMetadata = {
      edges: [],
      ...generateFieldMetadata(),
    };

    const relationshipDataWithEdges: NodeRelationshipManyWithMetadata = {
      edges: [
        {
          node: { id: "tag-1", display_label: "Tag One", __typename: "TestPeer" },
          properties: linkProperties,
        },
        {
          node: { id: "tag-2", display_label: "Tag Two", __typename: "TestPeer" },
          properties: linkProperties,
        },
        {
          node: { id: "tag-3", display_label: "Tag Three", __typename: "TestPeer" },
          properties: linkProperties,
        },
      ],
      ...generateFieldMetadata(),
    };

    it("shows one lock for a relationship with several peers that the user cannot edit", async () => {
      // WHEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaMany,
        relationshipData: { ...relationshipDataWithEdges, permissions: { edit: "DENY" } },
      });

      // THEN
      expect(
        component.getByRole("button", { name: "Why can't I edit Tags?" }).elements()
      ).toHaveLength(1);
    });

    it("renders multiple related node links when edges exist", async () => {
      // GIVEN
      const props = {
        relationshipSchema: relationshipSchemaMany,
        relationshipData: relationshipDataWithEdges,
      };

      // WHEN
      const component = await renderRow(props);

      // THEN
      await expect.element(component.getByText("Tags")).toBeVisible();

      const linkOne = component.getByRole("link", { name: "Tag One" });
      await expect.element(linkOne).toBeVisible();
      await expect
        .element(linkOne)
        .toHaveAttribute("href", "/objects/TestPeer/tag-1?branch=test-branch");

      const linkTwo = component.getByRole("link", { name: "Tag Two" });
      await expect.element(linkTwo).toBeVisible();
      await expect
        .element(linkTwo)
        .toHaveAttribute("href", "/objects/TestPeer/tag-2?branch=test-branch");
    });

    it("has one metadata button for the whole relationship, and no lock icon beside a peer", async () => {
      // GIVEN
      const props = {
        relationshipSchema: relationshipSchemaMany,
        relationshipData: relationshipDataWithEdges,
      };

      // WHEN
      const component = await renderRow(props);

      // THEN
      expect(component.getByRole("button", { name: "View metadata" }).elements()).toHaveLength(1);
      expect(component.container.querySelector("svg.lucide-lock")).toBeNull();
    });

    it("shows the label of the relationship and offers to edit its owners and sources", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaMany,
        relationshipData: { ...relationshipDataWithEdges, ...ownersFromProfile },
      });

      // WHEN
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      const popover = component.getByTestId("metadata-tooltip");
      await expect.element(popover.getByText("Tags", { exact: true })).toBeVisible();
      expect(termNames(component)).toEqual(["Owner", "Source"]);
      await expect.element(popover.getByRole("button", { name: "Edit metadata" })).toBeVisible();
    });

    it("shows a dash and the metadata button for a relationship without peers", async () => {
      // GIVEN
      const props = {
        relationshipSchema: relationshipSchemaMany,
        relationshipData: relationshipDataEmpty,
      };

      // WHEN
      const component = await renderRow(props);

      // THEN
      await expect.element(component.getByText("-", { exact: true })).toBeVisible();
      await expect
        .element(component.getByRole("button", { name: "View metadata" }))
        .toBeInTheDocument();
    });

    it("says that a relationship without peers takes its owners from the object", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaMany,
        relationshipData: {
          ...relationshipDataEmpty,
          ownership: {
            status: "has-owners",
            origin: { from: "object" },
            owners: { nodes: [NETOPS], deletedIds: [] },
          },
        },
      });
      await component.getByRole("button", { name: "View metadata" }).click();

      // WHEN
      await component.getByRole("button", { name: "NetOps" }).click();

      // THEN
      await expect.element(component.getByText("Inherited from the object")).toBeVisible();
    });

    it("shows a dash for the owners and the source when nothing is set", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaMany,
        relationshipData: { ...relationshipDataWithEdges, ownership: { status: "not-set" } },
      });

      // WHEN
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      expect(
        component.getByTestId("metadata-tooltip").getByText("-", { exact: true }).elements()
      ).toHaveLength(2);
    });

    it("shows the metadata button only while the pointer is over the row", async () => {
      // GIVEN
      const component = await renderRow({
        relationshipSchema: relationshipSchemaMany,
        relationshipData: relationshipDataWithEdges,
      });
      const icon = component
        .getByRole("button", { name: "View metadata" })
        .element()
        .querySelector("iconify-icon");
      await userEvent.hover(document.body, { position: { x: 1200, y: 700 } });
      await expect.poll(() => visibleOpacity(icon)).toBe(0);

      // WHEN
      await component.getByText("Tags", { exact: true }).hover();

      // THEN
      await expect.poll(() => visibleOpacity(icon)).toBe(1);
    });
  });
});
