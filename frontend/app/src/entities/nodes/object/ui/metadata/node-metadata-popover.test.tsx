import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { graphqlClient } from "@/shared/api/graphql/client";
import { OwnerOrigin } from "@/shared/api/graphql/generated/types";
import { store } from "@/shared/stores";

import type {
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
  generateDeletedMetadataNode,
  generateMetadataNode,
} from "../../../../../../tests/fake/node";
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

const DEVICE = generateMetadataNode({
  id: "device-1",
  display_label: "atl1-edge1",
  kind: "InfraDevice",
});
const SITE = generateMetadataNode({ id: "site-1", display_label: "atl1", kind: "LocationSite" });
const NETOPS = generateMetadataNode({ id: "group-netops", display_label: "NetOps" });
const SECURITY = generateMetadataNode({ id: "group-security", display_label: "Security" });
const ROUTING = generateMetadataNode({ id: "group-routing", display_label: "Routing" });
const REPOSITORY = generateMetadataNode({
  id: "repo-1",
  display_label: "infrahub-demo",
  kind: "CoreRepository",
});
const ADMIN = generateMetadataNode({
  id: "account-admin",
  display_label: "admin",
  kind: "CoreAccount",
});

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
  await component.getByRole("button", { name: "View object metadata" }).click();
  return component;
};

const linkNames = (component: Awaited<ReturnType<typeof render>>, names: string[]) =>
  component
    .getByRole("link")
    .elements()
    .map((link) => link.textContent ?? "")
    .filter((name) => names.includes(name));

const rowValue = (component: Awaited<ReturnType<typeof render>>, label: string) =>
  component.getByText(label, { exact: true }).element().nextElementSibling;

const isAfter = (element: Element, other: Element) =>
  other.compareDocumentPosition(element) === Node.DOCUMENT_POSITION_FOLLOWING;

describe("NodeMetadataPopover", () => {
  const initialNodeSchemas = store.get(nodeSchemasAtom);
  const initialProfileSchemas = store.get(profileSchemasAtom);
  const initialTemplateSchemas = store.get(templateSchemasAtom);

  beforeAll(() => {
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

  afterAll(() => {
    store.set(nodeSchemasAtom, initialNodeSchemas);
    store.set(profileSchemasAtom, initialProfileSchemas);
    store.set(templateSchemasAtom, initialTemplateSchemas);
  });

  beforeEach(() => {
    vi.mocked(graphqlClient.query).mockReset();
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

    it("keeps a long account name on one line, with the full name on hover", async () => {
      // GIVEN
      const longName = "service_account_".repeat(8);
      respondWith(
        nodeMetadata({
          created_by: {
            id: "account-long",
            display_label: longName,
            hfid: null,
            __typename: "CoreAccount",
          },
        })
      );

      // WHEN
      const component = await openPopover();

      // THEN
      await expect
        .element(component.getByRole("link", { name: longName }))
        .toHaveAttribute("title", longName);
      const popover = component.getByRole("dialog").element();
      expect(popover.scrollWidth).toBe(popover.clientWidth);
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
      await expect.element(component.getByText("Set directly")).toBeVisible();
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
        originNode: generateMetadataNode({
          id: "profile-1",
          display_label: "Edge defaults",
          kind: "ProfileInfraDevice",
        }),
      },
      {
        origin: OwnerOrigin.TEMPLATE,
        originNode: generateMetadataNode({
          id: "template-1",
          display_label: "Edge defaults",
          kind: "TemplateInfraDevice",
        }),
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
      expect(rowValue(component, "Owner")?.textContent).toBe("-");
      expect(component.getByRole("button", { expanded: false }).elements()).toHaveLength(0);
    });

    it("scrolls a long list of owners inside its card, keeping where they come from in view", async () => {
      // GIVEN
      const owners = Array.from({ length: 12 }, (_, index) =>
        generateMetadataNode({
          id: `group-${index}`,
          display_label: `Team ${String(index + 1).padStart(2, "0")}`,
        })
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
      expect(ownerList?.contains(component.getByText("Set directly").element())).toBe(false);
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
      await component.getByRole("button", { name: "View object metadata" }).click();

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
      expect(rowValue(component, "Source")?.textContent).toBe("-");
    });

    it("links a single source even when ownership is unavailable", async () => {
      // GIVEN
      respondWith(nodeMetadata({ ownership: null, sources: [REPOSITORY] }));

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Owner", { exact: true })).not.toBeInTheDocument();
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
          sources: [
            generateMetadataNode({
              id: "profile-1",
              display_label: "Edge profile",
              kind: "ProfileInfraDevice",
            }),
          ],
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

    it("keeps a long profile name on one line, with the full name on hover", async () => {
      // GIVEN
      const longName = "edge_profile_".repeat(10);
      respondWith(
        nodeMetadata({
          sources: [
            generateMetadataNode({
              id: "profile-1",
              display_label: longName,
              kind: "ProfileInfraDevice",
            }),
          ],
        })
      );

      // WHEN
      const component = await openPopover();

      // THEN
      await expect
        .element(component.getByRole("link", { name: longName }))
        .toHaveAttribute("title", longName);
      const popover = component.getByRole("dialog").element();
      expect(popover.scrollWidth).toBe(popover.clientWidth);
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
      await expect.element(component.getByText("Set directly")).toBeVisible();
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
            owners: [NETOPS, generateDeletedMetadataNode({ id: "group-old" }), SECURITY],
          },
        })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "3 owners" }).click();

      // THEN
      const deletedLine = component.getByText("1 deleted owner");
      await expect.element(deletedLine).toBeVisible();
      expect(
        isAfter(deletedLine.element(), component.getByRole("link", { name: "Security" }).element())
      ).toBe(true);
    });

    it("shows a single deleted owner as a deleted owner", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({
          ownership: {
            origin: OwnerOrigin.SELF,
            origin_node: DEVICE,
            owners: [generateDeletedMetadataNode({ id: "group-old" })],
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
            origin_node: generateDeletedMetadataNode({ id: "template-old" }),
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
      respondWith(nodeMetadata({ sources: [generateDeletedMetadataNode({ id: "pool-old" })] }));

      // WHEN
      const component = await openPopover();

      // THEN
      await expect.element(component.getByText("Deleted source")).toBeVisible();
    });

    it("counts deleted sources in the total and lists them last", async () => {
      // GIVEN
      respondWith(
        nodeMetadata({ sources: [REPOSITORY, generateDeletedMetadataNode({ id: "pool-old" })] })
      );
      const component = await openPopover();

      // WHEN
      await component.getByRole("button", { name: "2 sources" }).click();

      // THEN
      const deletedLine = component.getByText("1 deleted source");
      await expect.element(deletedLine).toBeVisible();
      expect(
        isAfter(
          deletedLine.element(),
          component.getByRole("link", { name: "infrahub-demo" }).element()
        )
      ).toBe(true);
    });
  });
});
