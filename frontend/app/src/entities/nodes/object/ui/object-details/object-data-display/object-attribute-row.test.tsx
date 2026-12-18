import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { userEvent } from "vitest/browser";

import { store } from "@/shared/stores";

import type {
  NodeAttributeWithMetadata,
  NodeCore,
  NodeObjectWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";
import { nodeSchemasAtom, profileSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../../tests/components/render";
import { visibleOpacity } from "../../../../../../../tests/components/utils";
import { generateNodeAttributeWithMetadata } from "../../../../../../../tests/fake/node";
import { generatePermission } from "../../../../../../../tests/fake/permission";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
} from "../../../../../../../tests/fake/schema";
import { ObjectAttributeRow } from "./object-attribute-row";

const node = (id: string, displayLabel: string, kind: string): NodeCore => ({
  id,
  display_label: displayLabel,
  __typename: kind,
});

const NETOPS = node("group-netops", "NetOps", "CoreAccountGroup");
const SECURITY = node("group-security", "Security", "CoreAccountGroup");
const REPOSITORY = node("repo-1", "infrahub-demo", "CoreRepository");
const POOL = node("pool-1", "Device ASN pool", "CoreNumberPool");
const PROFILE = node("profile-1", "Edge defaults", "ProfileTestDevice");
const JANE = node("account-jane", "Jane Smith", "CoreAccount");

const attributeSchema = generateAttributeSchema({ name: "name", label: "Name" });
const permission = generatePermission();

const objectWith = (attributeData: NodeAttributeWithMetadata): NodeObjectWithMetadata => ({
  id: "device-1",
  display_label: "Device name",
  __typename: "TestDevice",
  name: attributeData,
});

const renderRow = (
  attributeData: NodeAttributeWithMetadata,
  schema: AttributeSchema = attributeSchema
) =>
  render(
    <ObjectAttributeRow
      attributeSchema={schema}
      attributeData={attributeData}
      permission={permission}
      objectData={objectWith(attributeData)}
    />
  );

const openPopover = async (
  attributeData: NodeAttributeWithMetadata,
  schema: AttributeSchema = attributeSchema
) => {
  const component = await renderRow(attributeData, schema);
  await component.getByRole("button", { name: "View metadata" }).click();
  return component;
};

const linkNames = (component: Awaited<ReturnType<typeof render>>) =>
  component
    .getByTestId("metadata-tooltip")
    .getByRole("link")
    .elements()
    .map((link) => link.textContent?.trim());

describe("ObjectAttributeRow", () => {
  const initialNodeSchemas = store.get(nodeSchemasAtom);
  const initialProfileSchemas = store.get(profileSchemasAtom);

  beforeAll(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreRepository", name: "Repository", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreNumberPool", name: "NumberPool", namespace: "Core" }),
    ]);
    store.set(profileSchemasAtom, [
      generateProfileSchema({
        kind: "ProfileTestDevice",
        name: "TestDevice",
        namespace: "Profile",
      }),
    ]);
  });

  afterAll(() => {
    store.set(nodeSchemasAtom, initialNodeSchemas);
    store.set(profileSchemasAtom, initialProfileSchemas);
  });

  it("shows the metadata icon while the pointer is over the row", async () => {
    // GIVEN
    const component = await renderRow(generateNodeAttributeWithMetadata({ value: "Device name" }));
    const icon = component
      .getByRole("button", { name: "View metadata" })
      .element()
      .querySelector("iconify-icon");
    if (!icon) throw new Error("Missing metadata icon");
    await userEvent.hover(document.body, { position: { x: 1200, y: 700 } });
    await expect.poll(() => visibleOpacity(icon)).toBe(0);

    // WHEN
    await component.getByText("Name", { exact: true }).hover();

    // THEN
    await expect.poll(() => visibleOpacity(icon)).toBe(1);
  });

  it("shows the lock before the metadata button when the user cannot edit the attribute", async () => {
    // WHEN
    const component = await renderRow(
      generateNodeAttributeWithMetadata({ permissions: { edit: "DENY" } })
    );

    // THEN
    const buttonNames = component
      .getByRole("button")
      .elements()
      .map((button) => button.getAttribute("aria-label"));
    expect(buttonNames).toEqual(["Why can't I edit Name?", "View metadata"]);
  });

  it("shows no lock when the user can edit the attribute", async () => {
    // WHEN
    const component = await renderRow(
      generateNodeAttributeWithMetadata({ permissions: { edit: "ALLOW" } })
    );

    // THEN
    await expect
      .element(component.getByRole("button", { name: "View metadata" }))
      .toBeInTheDocument();
    await expect
      .element(component.getByRole("button", { name: "Why can't I edit Name?" }))
      .not.toBeInTheDocument();
  });

  it("shows no lock on an attribute that is read only in the schema", async () => {
    // WHEN
    const component = await renderRow(
      generateNodeAttributeWithMetadata({ permissions: { edit: "DENY" } }),
      generateAttributeSchema({ name: "name", label: "Name", read_only: true })
    );

    // THEN
    await expect
      .element(component.getByRole("button", { name: "View metadata" }))
      .toBeInTheDocument();
    await expect
      .element(component.getByRole("button", { name: "Why can't I edit Name?" }))
      .not.toBeInTheDocument();
  });

  describe("metadata popover", () => {
    it("shows the last update, then the owners, then the source, under the label", async () => {
      // GIVEN
      const attributeData = generateNodeAttributeWithMetadata({
        updated_at: "2026-12-02T10:00:00Z",
        updated_by: JANE,
        ownership: {
          status: "owners",
          origin: { from: "profile", node: PROFILE },
          owners: { nodes: [SECURITY, NETOPS], deletedCount: 0 },
        },
        sources: { nodes: [REPOSITORY], deletedCount: 0 },
      });

      // WHEN
      const component = await openPopover(attributeData);

      // THEN
      const popover = component.getByTestId("metadata-tooltip");
      await expect.element(popover.getByText("Name", { exact: true })).toBeVisible();
      expect(
        popover
          .getByRole("term")
          .elements()
          .map((term) => term.textContent)
      ).toEqual(["Updated", "Owners", "Source"]);
      await expect
        .element(popover.getByRole("link", { name: "Jane Smith" }))
        .toHaveAttribute("href", "/objects/CoreAccount/account-jane");
      await expect.element(popover.getByRole("button", { name: "2 owners" })).toBeVisible();
      await expect
        .element(popover.getByRole("link", { name: "infrahub-demo" }))
        .toHaveAttribute("href", "/objects/CoreRepository/repo-1");
    });

    it("shows one Updated row", async () => {
      // GIVEN
      const attributeData = generateNodeAttributeWithMetadata();

      // WHEN
      const component = await openPopover(attributeData);

      // THEN
      const popover = component.getByTestId("metadata-tooltip");
      await expect.element(popover.getByText("Updated", { exact: true })).toBeVisible();
      await expect.element(popover.getByText("Update time")).not.toBeInTheDocument();
      await expect.element(popover.getByText("Updated at")).not.toBeInTheDocument();
    });

    it("lists the owners under the profile that gives them", async () => {
      // GIVEN
      const component = await openPopover(
        generateNodeAttributeWithMetadata({
          ownership: {
            status: "owners",
            origin: { from: "profile", node: PROFILE },
            owners: { nodes: [SECURITY, NETOPS], deletedCount: 0 },
          },
        })
      );

      // WHEN
      await component.getByRole("button", { name: "2 owners" }).click();

      // THEN
      await expect.element(component.getByText("Inherited from")).toBeVisible();
      const profileLink = component.getByRole("link", { name: "Edge defaults" });
      expect(
        profileLink.element().querySelector('iconify-icon[icon="mdi:shape-plus-outline"]')
      ).not.toBeNull();
      expect(linkNames(component)).toEqual(["Edge defaults", "Security", "NetOps"]);
    });

    it('says "Set directly" for an attribute set to no owner on itself', async () => {
      // GIVEN
      const component = await openPopover(
        generateNodeAttributeWithMetadata({
          ownership: { status: "no-owner", origin: { from: "self" } },
        })
      );

      // WHEN
      await component.getByRole("button", { name: "No owner" }).click();

      // THEN
      await expect.element(component.getByText("Set directly")).toBeVisible();
    });

    it("says that owners are inherited from the object, without a link to the page already open", async () => {
      // GIVEN
      const component = await openPopover(
        generateNodeAttributeWithMetadata({
          ownership: {
            status: "owners",
            origin: { from: "object" },
            owners: { nodes: [NETOPS], deletedCount: 0 },
          },
        })
      );

      // WHEN
      await component.getByRole("button", { name: "NetOps" }).click();

      // THEN
      await expect.element(component.getByText("Inherited from the object")).toBeVisible();
      expect(linkNames(component)).toEqual(["NetOps"]);
    });

    it("shows a dash for the owners and the source when nothing is set", async () => {
      // GIVEN
      const attributeData = generateNodeAttributeWithMetadata({ ownership: { status: "not-set" } });

      // WHEN
      const component = await openPopover(attributeData);

      // THEN
      expect(
        component.getByTestId("metadata-tooltip").getByText("-", { exact: true }).elements()
      ).toHaveLength(2);
    });

    it("shows only the update when the attribute has no ownership", async () => {
      // GIVEN
      const attributeData = generateNodeAttributeWithMetadata({ ownership: null });

      // WHEN
      const component = await openPopover(attributeData);

      // THEN
      expect(
        component
          .getByTestId("metadata-tooltip")
          .getByRole("term")
          .elements()
          .map((term) => term.textContent)
      ).toEqual(["Updated"]);
    });

    it("lists the number pool that tracks the value first among the sources", async () => {
      // GIVEN
      const component = await openPopover(
        generateNodeAttributeWithMetadata({
          ownership: { status: "not-set" },
          sources: { nodes: [POOL, REPOSITORY], deletedCount: 0 },
        })
      );

      // WHEN
      await component.getByRole("button", { name: "2 sources" }).click();

      // THEN
      expect(linkNames(component)).toEqual(["Device ASN pool", "infrahub-demo"]);
    });

    it("shows the label of a read-only attribute without the edit button", async () => {
      // GIVEN
      const readOnlySchema = generateAttributeSchema({
        name: "name",
        label: "Name",
        read_only: true,
      });

      // WHEN
      const component = await openPopover(generateNodeAttributeWithMetadata(), readOnlySchema);

      // THEN
      const popover = component.getByTestId("metadata-tooltip");
      await expect.element(popover.getByText("Name", { exact: true })).toBeVisible();
      await expect
        .element(popover.getByRole("button", { name: "Edit metadata" }))
        .not.toBeInTheDocument();
    });
  });
});
