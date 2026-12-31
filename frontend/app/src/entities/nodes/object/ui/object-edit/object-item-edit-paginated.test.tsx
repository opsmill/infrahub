import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { FILE_OBJECT_KIND } from "@/entities/nodes/object/domain/model/object-kinds";
import {
  getObjectForEditing,
  type ObjectForEditing,
} from "@/entities/nodes/object/domain/use-cases/get-object-for-editing";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import ObjectEdit from "@/entities/nodes/object/ui/object-edit/object-item-edit-paginated";
import { getProfiles } from "@/entities/nodes/profiles/domain/use-cases/get-profiles";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { getNumberPools } from "@/entities/resource-manager/domain/use-cases/get-number-pools";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import {
  createPendingResponse,
  openPage,
  passTime,
  useMovableClock,
} from "../../../../../../tests/components/application-query-client";
import { renderOnWorkingBranch as render } from "../../../../../../tests/components/render";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
} from "../../../../../../tests/fake/node";
import { generateAttributeSchema, generateNodeSchema } from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/get-object-for-editing");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/resource-manager/domain/use-cases/get-number-pools");

vi.mock("@/entities/nodes/profiles/domain/use-cases/get-profiles");
const NETOPS = generateRelationshipNode({
  id: "group-netops",
  display_label: "NetOps",
  __typename: "CoreAccountGroup",
});
const CRM = generateRelationshipNode({
  id: "account-crm",
  display_label: "CRM Synchronization",
  __typename: "CoreAccount",
});
const NETBOX = generateRelationshipNode({
  id: "account-netbox",
  display_label: "NetBox Synchronization",
  __typename: "CoreAccount",
});

const DNS = generateRelationshipNode({
  id: "account-dns",
  display_label: "DNS Synchronization",
  __typename: "CoreAccount",
});

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  name: "Device",
  label: "Device",
  namespace: "Test",
  generate_profile: false,
  attributes: [
    generateAttributeSchema({ name: "description", label: "Description", optional: true }),
  ],
  relationships: [],
});

const lineageSchemas = [
  generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
  generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
];

const deviceOwnedByNetopsWithCrmSource: ObjectForEditing = {
  objectDetails: {
    id: "device-1",
    display_label: "atl1-core1",
    __typename: "TestDevice",
    description: generateNodeAttributeWithMetadata({ value: "Core router" }),
  },
  objectLineageMetadata: {
    ownership: {
      status: "has-owners",
      origin: { from: "self" },
      owners: { nodes: [NETOPS], deletedIds: [] },
    },
    sources: { nodes: [CRM], deletedIds: [] },
  },
  targetLineageMetadata: null,
  profiles: [],
};

const renderDeviceEditForm = () =>
  render(<ObjectEdit objectKind="TestDevice" objectId="device-1" closeDrawer={vi.fn()} />);

const objectChipOf = (component: Awaited<ReturnType<typeof renderDeviceEditForm>>) =>
  component.getByTestId("object-metadata");

describe("ObjectEdit", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [...lineageSchemas, deviceSchema]);
    store.set(genericSchemasAtom, []);
    vi.mocked(updateObject).mockResolvedValue({ id: "device-1", __typename: "TestDevice" });
    vi.mocked(getNumberPools).mockResolvedValue([]);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "LineageSource" ? [CRM, NETBOX] : [NETOPS]
    );
  });

  afterEach(async () => {
    // The form throws when its schema is missing, so it must be unmounted before the schemas are cleared.
    await cleanup();
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  test.each([
    { form: "object", inherit_from: [] },
    { form: "file", inherit_from: [FILE_OBJECT_KIND] },
  ])(
    "the $form form saves other edits without touching denied profile membership",
    async ({ inherit_from }) => {
      store.set(nodeSchemasAtom, [
        { ...deviceSchema, inherit_from, generate_profile: true },
        ...lineageSchemas,
      ]);
      vi.mocked(getProfiles).mockResolvedValue([
        { id: "p2", __typename: "ProfileTestDevice", display_label: "Other profile" },
      ]);
      vi.mocked(getObjectForEditing).mockResolvedValue({
        ...deviceOwnedByNetopsWithCrmSource,
        profilesDecision: { isAllowed: false, message: "Denied" },
        profiles: [{ id: "p1", __typename: "ProfileTestDevice", display_label: "Profile" }],
      });
      const component = await renderDeviceEditForm();
      await expect.element(component.getByText(/You cannot change profiles/)).toBeVisible();
      expect(component.getByText("Select profiles").query()).toBeNull();
      await component.getByRole("textbox", { name: "Description" }).fill("Updated");
      await component.getByRole("button", { name: "Save" }).click();
      await expect
        .poll(() => vi.mocked(updateObject).mock.calls[0]?.[0].data.description)
        .toEqual({ value: "Updated" });
      expect(vi.mocked(updateObject).mock.calls[0]?.[0].profileIds).toBeUndefined();
    }
  );

  test("the form starts from the owners and sources the object already has", async () => {
    // GIVEN
    vi.mocked(getObjectForEditing).mockResolvedValue(deviceOwnedByNetopsWithCrmSource);

    // WHEN
    const component = await renderDeviceEditForm();

    // THEN
    await expect
      .element(objectChipOf(component))
      .toHaveAccessibleDescription("Device metadata: 1 owner, 1 source");
  });

  test("saving a changed field sends none of the object's unchanged owners and sources", async () => {
    // GIVEN
    vi.mocked(getObjectForEditing).mockResolvedValue(deviceOwnedByNetopsWithCrmSource);
    const component = await renderDeviceEditForm();
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => updateObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          objectKind: "TestDevice",
          data: { id: "device-1", description: { value: "Edge router" } },
        })
      );
  });

  test("keeps sources read-only when only hand-over is allowed", async () => {
    vi.mocked(getObjectForEditing).mockResolvedValue({
      ...deviceOwnedByNetopsWithCrmSource,
      metadataPermissions: {
        owners: { isAllowed: true },
        sources: { isAllowed: false, message: "Cannot update object" },
      },
    });
    const component = await renderDeviceEditForm();
    await objectChipOf(component).click();
    await expect.element(component.getByText("Cannot update object")).toBeVisible();
    expect(component.getByRole("button", { name: "Sources", exact: true }).query()).toBeNull();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "No owner" }).click();
    await userEvent.keyboard("{Escape}");
    await component.getByRole("button", { name: "Save" }).click();
    await expect
      .poll(() => vi.mocked(updateObject).mock.calls[0]?.[0].data)
      .toEqual({ id: "device-1", node_metadata: { owners: [] } });
  });

  test("allows editing sources while keeping owners read-only when hand-over is denied", async () => {
    // GIVEN
    vi.mocked(getObjectForEditing).mockResolvedValue({
      ...deviceOwnedByNetopsWithCrmSource,
      metadataPermissions: {
        owners: { isAllowed: false, message: "Cannot transfer ownership" },
        sources: { isAllowed: true },
      },
    });
    const component = await renderDeviceEditForm();
    await objectChipOf(component).click();
    await expect.element(component.getByText("Cannot transfer ownership")).toBeVisible();
    expect(component.getByRole("button", { name: "Owners", exact: true }).query()).toBeNull();
    await component.getByRole("button", { name: "Sources", exact: true }).click();
    await component.getByRole("option", { name: "NetBox Synchronization" }).click();
    await userEvent.keyboard("{Escape}");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => updateObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          objectKind: "TestDevice",
          data: {
            id: "device-1",
            node_metadata: { sources: [{ id: "account-crm" }, { id: "account-netbox" }] },
          },
        })
      );
  });

  describe("when another user changed the object since the form was last open", () => {
    const deviceForm = (
      <ObjectEdit objectKind="TestDevice" objectId="device-1" closeDrawer={vi.fn()} />
    );
    const changedDevice: ObjectForEditing = {
      ...deviceOwnedByNetopsWithCrmSource,
      objectDetails: {
        ...deviceOwnedByNetopsWithCrmSource.objectDetails,
        description: generateNodeAttributeWithMetadata({ value: "Edge router" }),
      },
      objectLineageMetadata: {
        ...deviceOwnedByNetopsWithCrmSource.objectLineageMetadata!,
        sources: { nodes: [CRM, DNS], deletedIds: [] },
      },
    };

    beforeEach(async () => {
      useMovableClock();
      vi.mocked(getRelationships).mockResolvedValue([CRM, NETBOX, DNS]);
      vi.mocked(getObjectForEditing).mockResolvedValue(deviceOwnedByNetopsWithCrmSource);
      const firstForm = await openPage(deviceForm);
      await expect.element(firstForm.getByRole("textbox", { name: "Description" })).toBeVisible();
      await firstForm.unmount();
      passTime(1);
    });

    afterEach(() => {
      queryClient.clear();
      vi.useRealTimers();
    });

    test("displays no field before the current values arrive", async () => {
      // GIVEN
      const { response, respondWith } = createPendingResponse<ObjectForEditing>();
      vi.mocked(getObjectForEditing).mockClear().mockReturnValue(response);

      // WHEN
      const form = await openPage(deviceForm);

      // THEN
      await expect.poll(() => getObjectForEditing).toHaveBeenCalledOnce();
      expect(form.getByRole("textbox", { name: "Description" }).query()).toBeNull();
      respondWith(changedDevice);
      await expect
        .element(form.getByRole("textbox", { name: "Description" }))
        .toHaveValue("Edge router");
    });

    test("saves the source that the other user added together with the new one", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(changedDevice);
      const form = await openPage(deviceForm);
      await objectChipOf(form).click();
      await form.getByRole("button", { name: "Sources", exact: true }).click();
      await form.getByRole("option", { name: "NetBox Synchronization" }).click();
      await userEvent.keyboard("{Escape}");

      // WHEN
      await form.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect
        .poll(() => vi.mocked(updateObject).mock.calls[0]?.[0].data)
        .toEqual({
          id: "device-1",
          node_metadata: {
            sources: [{ id: "account-crm" }, { id: "account-dns" }, { id: "account-netbox" }],
          },
        });
    });
  });
});
