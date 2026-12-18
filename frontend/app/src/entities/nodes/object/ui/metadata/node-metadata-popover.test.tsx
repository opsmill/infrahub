import { beforeEach, describe, expect, it, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { graphqlClient } from "@/shared/api/graphql/client";
import { OwnerOrigin } from "@/shared/api/graphql/generated/types";
import { store } from "@/shared/stores";

import type {
  MetadataNodeResponse,
  NodeMetadataResponse,
  OwnershipResponse,
} from "@/entities/nodes/object/api/get-node-metadata-from-api";
import {
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import {
  generateNodeSchema,
  generateProfileSchema,
  generateTemplateSchema,
} from "../../../../../../tests/fake/schema";
import { NodeMetadataPopover } from "./node-metadata-popover";

vi.mock("@/shared/api/graphql/client", () => ({
  graphql: (query: string) => query,
  graphqlClient: { query: vi.fn() },
}));

const metadataNode = (id: string, displayLabel: string, kind: string): MetadataNodeResponse => ({
  id,
  kind,
  display_label: displayLabel,
  hfid: null,
  is_deleted: false,
});

const deletedNode = (id: string): MetadataNodeResponse => ({
  id,
  kind: null,
  display_label: null,
  hfid: null,
  is_deleted: true,
});

const DEVICE = metadataNode("device-1", "atl1-edge1", "InfraDevice");
const SITE = metadataNode("site-1", "atl1", "LocationSite");
const NETOPS = metadataNode("group-netops", "NetOps", "CoreAccountGroup");
const SECURITY = metadataNode("group-security", "Security", "CoreAccountGroup");
const ROUTING = metadataNode("group-routing", "Routing", "CoreAccountGroup");
const REPOSITORY = metadataNode("repo-1", "infrahub-demo", "CoreRepository");
const ADMIN = metadataNode("account-admin", "admin", "CoreAccount");

const NOTHING_SET: OwnershipResponse = { origin: null, origin_node: null, owners: [] };

const nodeMetadata = (overrides: Partial<NodeMetadataResponse> = {}): NodeMetadataResponse => ({
  created_at: "2026-12-01T10:00:00Z",
  created_by: {
    id: "account-john",
    display_label: "John Doe",
    hfid: ["john-doe"],
    __typename: "CoreAccount",
  },
  updated_at: "2026-12-02T10:00:00Z",
  updated_by: {
    id: "account-jane",
    display_label: "Jane Smith",
    hfid: ["jane-smith"],
    __typename: "CoreAccount",
  },
  ownership: NOTHING_SET,
  sources: [],
  ...overrides,
});

const respondWith = (metadata: NodeMetadataResponse) => {
  vi.mocked(graphqlClient.query).mockResolvedValue({
    data: { InfraDevice: { edges: [{ node_metadata: metadata }] } },
  });
};

const openPopover = async () => {
  const component = await render(
    <NodeMetadataPopover objectKind="InfraDevice" objectId="device-1" />
  );
  await component.getByRole("button", { name: "View node metadata" }).click();
  return component;
};

const linkNames = (component: Awaited<ReturnType<typeof render>>, names: string[]) =>
  component
    .getByRole("link")
    .elements()
    .map((link) => link.textContent ?? "")
    .filter((name) => names.includes(name));

describe("NodeMetadataPopover", () => {
  beforeEach(() => {
    vi.mocked(graphqlClient.query).mockReset();
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreRepository", name: "Repository", namespace: "Core" }),
      generateNodeSchema({ kind: "InfraDevice", name: "Device", namespace: "Infra" }),
      generateNodeSchema({ kind: "LocationSite", name: "Site", namespace: "Location" }),
    ]);
    store.set(profileSchemasAtom, [
      generateProfileSchema({
        kind: "ProfileInfraDevice",
        name: "InfraDevice",
        namespace: "Profile",
      }),
    ]);
    store.set(templateSchemasAtom, [
      generateTemplateSchema({
        kind: "TemplateInfraDevice",
        name: "InfraDevice",
        namespace: "Template",
      }),
    ]);
  });

  describe("loading", () => {
    it("shows that the metadata is loading", async () => {
      // GIVEN
      vi.mocked(graphqlClient.query).mockReturnValue(new Promise(() => {}));

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Loading...").first()).toBeVisible();
    });

    it("shows the error when the metadata cannot load", async () => {
      // GIVEN
      vi.mocked(graphqlClient.query).mockResolvedValue({
        data: {},
        errors: [{ message: "Failed to fetch metadata" }],
      });

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Failed to fetch metadata")).toBeVisible();
    });
  });

  describe("dates", () => {
    it("links the accounts that created and updated the node", async () => {
      // GIVEN
      respondWith(nodeMetadata());

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Created", { exact: true })).toBeVisible();
      await expect.element(component.getByText("Updated", { exact: true })).toBeVisible();
      await expect
        .element(component.getByRole("link", { name: "John Doe" }))
        .toHaveAttribute("href", "/objects/CoreAccount/account-john");
      await expect
        .element(component.getByRole("link", { name: "Jane Smith" }))
        .toHaveAttribute("href", "/objects/CoreAccount/account-jane");
    });

    it("shows the system account without a link", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          created_by: {
            id: "__system__",
            display_label: "[Infrahub System]",
            hfid: ["__system__"],
            __typename: "CoreAccount",
          },
        })
      );

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("[Infrahub System]")).toBeVisible();
      await expect
        .element(component.getByRole("link", { name: "[Infrahub System]" }))
        .not.toBeInTheDocument();
    });
  });

  describe("owners", () => {
    it("counts several owners and lists them in the order Infrahub returns, with links", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          ownership: {
            origin: OwnerOrigin.SELF,
            origin_node: DEVICE,
            owners: [SECURITY, ROUTING, NETOPS],
          },
        })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "3 owners" }).click();

      // THEN
      await expect.element(component.getByText("Set on this object")).toBeVisible();
      expect(linkNames(component, ["NetOps", "Routing", "Security"])).toEqual([
        "Security",
        "Routing",
        "NetOps",
      ]);
      await expect
        .element(component.getByRole("link", { name: "NetOps" }))
        .toHaveAttribute("href", "/objects/CoreAccountGroup/group-netops");
    });

    it("shows a single owner by name", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          ownership: { origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [NETOPS] },
        })
      );

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByRole("button", { name: "NetOps" })).toBeVisible();
    });

    it.each([
      {
        origin: OwnerOrigin.PROFILE,
        originNode: metadataNode("profile-1", "Edge defaults", "ProfileInfraDevice"),
      },
      {
        origin: OwnerOrigin.TEMPLATE,
        originNode: metadataNode("template-1", "Edge defaults", "TemplateInfraDevice"),
      },
    ])("names the $origin that gives the owners", async ({ origin, originNode }) => {
      // GIVEN
      respondWith(
        nodeMetadata({ ownership: { origin, origin_node: originNode, owners: [NETOPS] } })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "NetOps" }).click();

      // THEN
      await expect.element(component.getByText("Inherited from")).toBeVisible();
      await expect
        .element(component.getByRole("link", { name: "Edge defaults" }))
        .toHaveAttribute("href", `/objects/${originNode.kind}/${originNode.id}`);
    });

    it("links the parent that gives the owners", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          ownership: { origin: OwnerOrigin.PARENT, origin_node: SITE, owners: [NETOPS] },
        })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "NetOps" }).click();

      // THEN
      await expect.element(component.getByText("Inherited from parent")).toBeVisible();
      expect(component.getByText("Inherited from parent").element().textContent).toBe(
        "Inherited from parent atl1"
      );
      await expect
        .element(component.getByRole("link", { name: "atl1" }))
        .toHaveAttribute("href", "/objects/LocationSite/site-1");
    });

    it("shows a dash with nothing to open when nothing sets an owner", async () => {
      // GIVEN
      respondWith(nodeMetadata({ ownership: NOTHING_SET }));

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Owner", { exact: true })).toBeVisible();
      expect(component.getByRole("button", { expanded: false }).elements()).toHaveLength(0);
    });

    it("scrolls a long list of owners inside its card, keeping where they come from in view", async () => {
      // GIVEN
      const owners = Array.from({ length: 12 }, (_, index) =>
        metadataNode(
          `group-${index}`,
          `Team ${String(index + 1).padStart(2, "0")}`,
          "CoreAccountGroup"
        )
      );
      respondWith(
        nodeMetadata({ ownership: { origin: OwnerOrigin.SELF, origin_node: DEVICE, owners } })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "12 owners" }).click();

      // THEN
      const ownerList = component
        .getByRole("link", { name: "Team 01" })
        .element()
        .closest("div.overflow-y-auto");
      expect(ownerList?.scrollHeight).toBeGreaterThan(ownerList?.clientHeight ?? Infinity);
      expect(ownerList?.contains(component.getByText("Set on this object").element())).toBe(false);
    });

    it("closes the card each time the popover opens", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          ownership: { origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [NETOPS, SECURITY] },
        })
      );
      const component = await openPopover();
      await component.getByRole("button", { name: "2 owners" }).click();
      await userEvent.keyboard("{Escape}");
      await expect
        .element(component.getByRole("button", { name: "2 owners" }))
        .not.toBeInTheDocument();

      // WHEN
      await component.getByRole("button", { name: "View node metadata" }).click();

      // THEN
      await expect
        .element(component.getByRole("button", { name: "2 owners" }))
        .toHaveAttribute("aria-expanded", "false");
    });

    it("shows only the dates for a node that cannot have owners", async () => {
      // GIVEN
      respondWith(nodeMetadata({ ownership: null }));

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Updated", { exact: true })).toBeVisible();
      await expect.element(component.getByText("Owner", { exact: true })).not.toBeInTheDocument();
      await expect.element(component.getByText("Source", { exact: true })).not.toBeInTheDocument();
    });
  });

  describe("sources", () => {
    it("shows a dash when the node has no source", async () => {
      // GIVEN
      respondWith(nodeMetadata({ sources: [] }));

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Source", { exact: true })).toBeVisible();
      expect(component.getByText("-", { exact: true }).elements()).toHaveLength(2);
    });

    it("links a single source without a card", async () => {
      // GIVEN
      respondWith(nodeMetadata({ sources: [REPOSITORY] }));

      // WHEN
      const component = await openPopover();

      // THEN
      await expect
        .element(component.getByRole("link", { name: "infrahub-demo" }))
        .toHaveAttribute("href", "/objects/CoreRepository/repo-1");
      expect(component.getByRole("button", { expanded: false }).elements()).toHaveLength(0);
    });

    it("counts several sources and lists them in the order Infrahub returns", async () => {
      // GIVEN
      respondWith(nodeMetadata({ sources: [REPOSITORY, ADMIN] }));
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "2 sources" }).click();

      // THEN
      expect(linkNames(component, ["admin", "infrahub-demo"])).toEqual(["infrahub-demo", "admin"]);
    });

    it("shows a profile source with its badge", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          sources: [metadataNode("profile-1", "Edge profile", "ProfileInfraDevice")],
        })
      );

      // WHEN
      const component = await openPopover();

      // THEN
      const sourceLink = component.getByRole("link", { name: "Edge profile" });
      await expect.element(sourceLink).toBeVisible();
      expect(
        sourceLink.element().querySelector('iconify-icon[icon="mdi:shape-plus-outline"]')
      ).not.toBeNull();
    });
  });

  describe("no owner and deleted nodes", () => {
    it("shows no owner set on the node apart from nothing set", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({ ownership: { origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [] } })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "No owner" }).click();

      // THEN
      await expect.element(component.getByText("Set on this object")).toBeVisible();
    });

    it("names the parent that gives no owner", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({ ownership: { origin: OwnerOrigin.PARENT, origin_node: SITE, owners: [] } })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "No owner" }).click();

      // THEN
      await expect.element(component.getByText("Inherited from parent")).toBeVisible();
      await expect.element(component.getByRole("link", { name: "atl1" })).toBeVisible();
    });

    it("counts deleted owners in the total and lists them last", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          ownership: {
            origin: OwnerOrigin.SELF,
            origin_node: DEVICE,
            owners: [NETOPS, deletedNode("group-old"), SECURITY],
          },
        })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "3 owners" }).click();

      // THEN
      await expect.element(component.getByText("1 deleted owner")).toBeVisible();
      await expect.element(component.getByRole("link", { name: "Security" })).toBeVisible();
    });

    it("shows a single deleted owner as a deleted owner", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          ownership: {
            origin: OwnerOrigin.SELF,
            origin_node: DEVICE,
            owners: [deletedNode("old")],
          },
        })
      );

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByRole("button", { name: "Deleted owner" })).toBeVisible();
    });

    it("says that the template that gave the owners was deleted", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          ownership: {
            origin: OwnerOrigin.TEMPLATE,
            origin_node: deletedNode("template-old"),
            owners: [NETOPS],
          },
        })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "NetOps" }).click();

      // THEN
      await expect.element(component.getByText("Inherited from a deleted template")).toBeVisible();
    });

    it("shows a single deleted source as a deleted source", async () => {
      // GIVEN
      respondWith(nodeMetadata({ sources: [deletedNode("pool-old")] }));

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Deleted source")).toBeVisible();
    });

    it("counts deleted sources in the total and lists them last", async () => {
      // GIVEN
      respondWith(nodeMetadata({ sources: [REPOSITORY, deletedNode("pool-old")] }));
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "2 sources" }).click();

      // THEN
      await expect.element(component.getByText("1 deleted source")).toBeVisible();
    });
  });
});
