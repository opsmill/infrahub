import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

import { Row } from "@/shared/components/container";
import { store } from "@/shared/stores";

import type { NodeRelationshipMetadata } from "@/entities/nodes/object/domain/model/node";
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
import { RelationshipPropertiesList } from "./relationship-properties-list";

describe("RelationshipPropertiesList", () => {
  const emptyMetadata: NodeRelationshipMetadata = {
    updated_at: null,
    source: null,
    owner: null,
  };

  const initialNodeSchemas = store.get(nodeSchemasAtom);
  const initialProfileSchemas = store.get(profileSchemasAtom);
  const initialTemplateSchemas = store.get(templateSchemasAtom);

  beforeAll(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "TestPeer", name: "Peer", namespace: "Test" }),
      generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
    ]);
    store.set(profileSchemasAtom, [
      generateProfileSchema({ kind: "ProfileTestPeer", name: "TestPeer", namespace: "Profile" }),
    ]);
    store.set(templateSchemasAtom, [
      generateTemplateSchema({ kind: "TemplateTestPeer", name: "TestPeer", namespace: "Template" }),
    ]);
  });

  afterAll(() => {
    store.set(nodeSchemasAtom, initialNodeSchemas);
    store.set(profileSchemasAtom, initialProfileSchemas);
    store.set(templateSchemasAtom, initialTemplateSchemas);
  });

  const renderList = (metadata: NodeRelationshipMetadata) =>
    render(<RelationshipPropertiesList properties={metadata} />);

  it("shows a dash for each value the field does not have", async () => {
    // GIVEN
    const metadata = emptyMetadata;

    // WHEN
    const component = await renderList(metadata);

    // THEN
    await expect.element(component.getByText("Source")).toBeVisible();
    await expect.element(component.getByText("Owner")).toBeVisible();
    expect(component.getByText("-").elements()).toHaveLength(4);
  });

  it("links the source and the owner to their objects", async () => {
    // GIVEN
    const metadata: NodeRelationshipMetadata = {
      ...emptyMetadata,
      source: { id: "peer-1", display_label: "Peer One", __typename: "TestPeer" },
      owner: { id: "account-1", display_label: "Ops Team", __typename: "CoreAccount" },
    };

    // WHEN
    const onEdit = vi.fn();
    const component = await render(
      <Row onClick={onEdit}>
        <RelationshipPropertiesList properties={metadata} />
      </Row>
    );

    // THEN
    await expect
      .element(component.getByRole("link", { name: "Peer One" }))
      .toHaveAttribute("href", "/objects/TestPeer/peer-1");
    await expect
      .element(component.getByRole("link", { name: "Ops Team" }))
      .toHaveAttribute("href", "/objects/CoreAccount/account-1");
    await component.getByRole("link", { name: "Peer One" }).click();
    await component.getByRole("link", { name: "Ops Team" }).click();
    expect(onEdit).not.toHaveBeenCalled();
  });

  it("marks a source that is a Profile with the Profile icon", async () => {
    // GIVEN
    const metadata: NodeRelationshipMetadata = {
      ...emptyMetadata,
      source: { id: "profile-1", display_label: "Edge profile", __typename: "ProfileTestPeer" },
    };

    // WHEN
    const component = await renderList(metadata);

    // THEN
    const sourceLink = component.getByRole("link", { name: "Edge profile" });
    await expect.element(sourceLink).toBeVisible();
    expect(
      sourceLink.element().querySelector('iconify-icon[icon="mdi:shape-plus-outline"]')
    ).not.toBeNull();
  });

  it("marks a source that is a Template with the Template icon", async () => {
    // GIVEN
    const metadata: NodeRelationshipMetadata = {
      ...emptyMetadata,
      source: { id: "template-1", display_label: "Edge template", __typename: "TemplateTestPeer" },
    };

    // WHEN
    const component = await renderList(metadata);

    // THEN
    const sourceLink = component.getByRole("link", { name: "Edge template" });
    await expect.element(sourceLink).toBeVisible();
    expect(sourceLink.element().querySelector("svg.lucide-file-box")).not.toBeNull();
  });
});
