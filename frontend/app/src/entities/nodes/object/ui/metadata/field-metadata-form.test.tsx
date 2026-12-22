import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import type {
  LineageMetadata,
  Ownership,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { nodeSchemasAtom, profileSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import { generateNodeAttributeWithMetadata } from "../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
} from "../../../../../../tests/fake/schema";
import { FieldMetadataForm } from "./field-metadata-form";

vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const node = (id: string, displayLabel: string, kind: string): NodeCore => ({
  id,
  display_label: displayLabel,
  __typename: kind,
});

const NETOPS = node("group-netops", "NetOps", "CoreAccountGroup");
const SECURITY = node("group-security", "Security", "CoreAccountGroup");
const JANE = node("account-jane", "Jane Smith", "CoreAccount");
const REPOSITORY = node("repo-1", "infrahub-demo", "CoreRepository");

const ownLineageMetadata = (owners: NodeCore[], deletedIds: string[] = []): LineageMetadata => ({
  ownership: {
    status: "has-owners",
    origin: { from: "self" },
    owners: { nodes: owners, deletedIds },
  },
  sources: { nodes: [REPOSITORY], deletedIds: [] },
});

const renderForm = (lineage: LineageMetadata, onCancel = vi.fn()) =>
  render(
    <FieldMetadataForm
      objectKind="TestDevice"
      objectId="device-1"
      fieldName="description"
      fieldData={generateNodeAttributeWithMetadata(lineage)}
      onCancel={onCancel}
      onSuccess={vi.fn()}
    />
  );

type Component = Awaited<ReturnType<typeof renderForm>>;

const tagNames = (component: Component, label: string) =>
  component
    .getByRole("grid", { name: label })
    .getByRole("row")
    .elements()
    .map((row) => row.textContent?.trim());

const sentUpdate = () => vi.mocked(updateObject).mock.calls[0]?.[0].data.description;

describe("FieldMetadataForm", () => {
  const initialNodeSchemas = store.get(nodeSchemasAtom);
  const initialProfileSchemas = store.get(profileSchemasAtom);

  beforeAll(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreRepository", name: "Repository", namespace: "Core" }),
      generateNodeSchema({
        kind: "TestDevice",
        name: "Device",
        namespace: "Test",
        attributes: [generateAttributeSchema({ name: "description", label: "Description" })],
      }),
    ]);
    store.set(profileSchemasAtom, [
      generateProfileSchema({
        kind: "ProfileTestDevice",
        name: "TestDevice",
        attributes: [generateAttributeSchema({ name: "description", label: "Description" })],
        relationships: [],
      }),
    ]);
  });

  afterAll(async () => {
    await cleanup();
    store.set(nodeSchemasAtom, initialNodeSchemas);
    store.set(profileSchemasAtom, initialProfileSchemas);
  });

  beforeEach(() => {
    vi.mocked(updateObject)
      .mockReset()
      .mockResolvedValue(node("device-1", "atl1-core1", "TestDevice"));
    vi.mocked(getObjectsCount).mockResolvedValue(3);
    vi.mocked(getRelationships).mockResolvedValue([NETOPS, SECURITY, JANE]);
  });

  it("starts from the field's own owners and sources", async () => {
    // WHEN
    const component = await renderForm(ownLineageMetadata([NETOPS, SECURITY]));

    // THEN
    await expect.poll(() => tagNames(component, "Owners")).toEqual(["NetOps", "Security"]);
    expect(tagNames(component, "Sources")).toEqual(["infrahub-demo"]);
  });

  it("shows only the picked choice while the field inherits its owners", async () => {
    // WHEN
    const component = await renderForm({
      ownership: {
        status: "has-owners",
        origin: { from: "object" },
        owners: { nodes: [NETOPS], deletedIds: [] },
      },
      sources: { nodes: [], deletedIds: [] },
    });

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Owners/ }))
      .toMatchTextContent(/^Inherited$/);
  });

  it.each<{ case: string; ownership: Ownership | null }>([
    {
      case: "owners inherited from the object",
      ownership: {
        status: "has-owners",
        origin: { from: "object" },
        owners: { nodes: [NETOPS], deletedIds: [] },
      },
    },
    {
      case: "no owner inherited from a profile",
      ownership: { status: "no-owner", origin: { from: "profile", node: null } },
    },
    { case: "nothing set anywhere", ownership: { status: "not-set" } },
    { case: "a field that cannot have owners", ownership: null },
  ])("does not take $case as the field's own owners", async ({ ownership }) => {
    // WHEN
    const component = await renderForm({ ownership, sources: { nodes: [], deletedIds: [] } });

    // THEN
    await expect.element(component.getByRole("button", { name: /Owners/ })).toBeVisible();
    expect(component.getByRole("grid", { name: "Owners" }).query()).toBeNull();
  });

  it("starts from no owner when the field itself says so", async () => {
    // WHEN
    const component = await renderForm({
      ownership: { status: "no-owner", origin: { from: "self" } },
      sources: { nodes: [], deletedIds: [] },
    });

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Owners/ }))
      .toMatchTextContent(/^No owner/);
  });

  it("removes an owner without opening the list", async () => {
    // GIVEN
    const component = await renderForm(ownLineageMetadata([NETOPS, SECURITY]));

    // WHEN
    await component.getByRole("button", { name: "Remove NetOps" }).click();
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(sentUpdate).toEqual({ owners: [{ id: "group-security" }] });
    expect(component.getByRole("listbox").query()).toBeNull();
  });

  it("saves the owners of a profile's field on that field, not as owners the profile gives to its objects", async () => {
    // GIVEN
    const component = await render(
      <FieldMetadataForm
        objectKind="ProfileTestDevice"
        objectId="profile-1"
        fieldName="description"
        fieldData={generateNodeAttributeWithMetadata(ownLineageMetadata([NETOPS, SECURITY]))}
        onCancel={vi.fn()}
        onSuccess={vi.fn()}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Remove NetOps" }).click();
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => vi.mocked(updateObject).mock.calls[0]?.[0].data)
      .toEqual({ id: "profile-1", description: { owners: [{ id: "group-security" }] } });
  });

  it("adds an owner picked from the list", async () => {
    // GIVEN
    const component = await renderForm(ownLineageMetadata([NETOPS]));

    // WHEN
    await component.getByRole("button", { name: /Owners/ }).click();
    await component.getByRole("option", { name: "Jane Smith" }).click();
    await userEvent.keyboard("{Escape}");
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(sentUpdate)
      .toEqual({ owners: [{ id: "group-netops" }, { id: "account-jane" }] });
  });

  it("shows a stored profile source without offering unrelated profiles", async () => {
    const profile = node("p1", "Applied profile", "ProfileTestDevice");
    vi.mocked(getRelationships).mockResolvedValue([
      JANE,
      node("p2", "Other profile", "ProfileTestDevice"),
    ]);
    const component = await renderForm({
      ...ownLineageMetadata([]),
      sources: { nodes: [profile], deletedIds: [] },
    });
    await expect.element(component.getByText("Applied profile")).toBeVisible();
    await component.getByRole("button", { name: /Sources/ }).click();
    await expect.element(component.getByRole("option", { name: "Jane Smith" })).toBeVisible();
    expect(component.getByRole("option", { name: "Other profile" }).query()).toBeNull();
  });

  it("does not offer repositories as owners, since Infrahub refuses them", async () => {
    // GIVEN
    vi.mocked(getRelationships).mockResolvedValue([NETOPS, REPOSITORY]);
    const component = await renderForm(ownLineageMetadata([]));

    // WHEN
    await component.getByRole("button", { name: /Owners/ }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    expect(component.getByRole("option", { name: "infrahub-demo" }).query()).toBeNull();
  });

  it("replaces the owners when No owner is picked", async () => {
    // GIVEN
    const component = await renderForm(ownLineageMetadata([NETOPS]));

    // WHEN
    await component.getByRole("button", { name: /Owners/ }).click();
    await component.getByRole("option", { name: "No owner" }).click();
    await userEvent.keyboard("{Escape}");
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(sentUpdate).toEqual({ owners: [] });
  });

  it("makes the field inherit its owners once its last owner is removed", async () => {
    // GIVEN
    const component = await renderForm(ownLineageMetadata([NETOPS]));

    // WHEN
    await component.getByRole("button", { name: "Remove NetOps" }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Owners/ }))
      .toMatchTextContent(/^Inherited$/);
    await component.getByRole("button", { name: "Save" }).click();
    await expect.poll(sentUpdate).toEqual({ owners: null });
  });

  it("keeps the deleted owners when another owner is removed", async () => {
    // GIVEN
    const component = await renderForm(ownLineageMetadata([NETOPS, SECURITY], ["group-old"]));
    await expect.poll(() => tagNames(component, "Owners")).toContain("1 deleted owner");

    // WHEN
    await component.getByRole("button", { name: "Remove NetOps" }).click();
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(sentUpdate)
      .toEqual({ owners: [{ id: "group-security" }, { id: "group-old" }] });
  });

  it("drops the deleted owners once their tag is removed", async () => {
    // GIVEN
    const component = await renderForm(ownLineageMetadata([NETOPS], ["group-old"]));

    // WHEN
    await component.getByRole("button", { name: "Remove 1 deleted owner" }).click();
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(sentUpdate).toEqual({ owners: [{ id: "group-netops" }] });
  });

  it("sends only the sources when only the sources changed", async () => {
    // GIVEN
    const component = await renderForm(ownLineageMetadata([NETOPS]));

    // WHEN
    await component.getByRole("button", { name: "Remove infrahub-demo" }).click();
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(sentUpdate).toEqual({ sources: [] });
  });

  it("does not send back sources that changed elsewhere while the form was open", async () => {
    // GIVEN
    const component = await renderForm(ownLineageMetadata([NETOPS, SECURITY]));
    await component.rerender(
      <FieldMetadataForm
        objectKind="TestDevice"
        objectId="device-1"
        fieldName="description"
        fieldData={generateNodeAttributeWithMetadata({
          ...ownLineageMetadata([NETOPS, SECURITY]),
          sources: { nodes: [], deletedIds: [] },
        })}
        onCancel={vi.fn()}
        onSuccess={vi.fn()}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Remove NetOps" }).click();
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(sentUpdate).toEqual({ owners: [{ id: "group-security" }] });
  });

  it("saves once and shows that it is saving while the change is on its way", async () => {
    // GIVEN
    vi.mocked(updateObject).mockReturnValue(new Promise(() => {}));
    const component = await renderForm(ownLineageMetadata([NETOPS, SECURITY]));
    await component.getByRole("button", { name: "Remove NetOps" }).click();
    const saveButton = component.getByRole("button", { name: /Save/ });

    // WHEN
    await saveButton.click();
    await saveButton.click({ force: true });
    await saveButton.click({ force: true });

    // THEN
    await expect.element(saveButton).toHaveAttribute("aria-disabled", "true");
    expect(vi.mocked(updateObject)).toHaveBeenCalledTimes(1);
  });

  it("cannot be saved before something changes", async () => {
    // WHEN
    const component = await renderForm(ownLineageMetadata([NETOPS]));

    // THEN
    await expect.element(component.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("shows the reason Infrahub refuses the change above the buttons", async () => {
    // GIVEN
    vi.mocked(updateObject).mockImplementation(async ({ processErrorMessage }) => {
      processErrorMessage?.("A profile cannot be one of several sources");
      throw new Error("A profile cannot be one of several sources");
    });
    const component = await renderForm(ownLineageMetadata([NETOPS]));

    // WHEN
    await component.getByRole("button", { name: "Remove NetOps" }).click();
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .element(component.getByRole("alert"))
      .toHaveTextContent("A profile cannot be one of several sources");
  });

  it("leaves the form on Escape", async () => {
    // GIVEN
    const onCancel = vi.fn();
    const component = await renderForm(ownLineageMetadata([NETOPS]), onCancel);
    await expect.element(component.getByRole("button", { name: /Owners/ })).toHaveFocus();

    // WHEN
    await userEvent.keyboard("{Escape}");

    // THEN
    expect(onCancel).toHaveBeenCalledOnce();
  });
});
