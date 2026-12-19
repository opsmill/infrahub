import { beforeEach, describe, expect, test, vi } from "vitest";

import { DynamicField } from "@/shared/components/form/dynamic-form";
import type { DynamicFieldProps } from "@/shared/components/form/type";
import { store } from "@/shared/stores";

import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { TestForm } from "../../../../../tests/components/form.story";
import { render } from "../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const END_SLOT_NAME = "Field settings";

const poolFieldCases: Array<{ fieldType: string; field: DynamicFieldProps }> = [
  {
    fieldType: "text field backed by an IP address pool",
    field: {
      type: "Text",
      name: "address",
      label: "Address",
      pool: { kind: "CoreIPAddressPool", defaultAllocatedObjectKind: "IpamIPAddress" },
    },
  },
  {
    fieldType: "number field backed by a number pool",
    field: {
      type: "Number",
      name: "vlan_id",
      label: "VLAN ID",
      pool: { kind: "CoreNumberPool", defaultAllocatedObjectKind: "TestDevice", options: [] },
    },
  },
];

describe("PoolBackedField end slot", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestDevice", name: "Device" })]);
    vi.mocked(getRelationships).mockResolvedValue([]);
  });

  test.for(poolFieldCases)(
    "shows the end slot once on the tab row of a $fieldType",
    async ({ field }) => {
      // GIVEN
      const endSlot = <button type="button">{END_SLOT_NAME}</button>;

      // WHEN
      const component = await render(
        <TestForm>
          <DynamicField {...field} endSlot={endSlot} />
        </TestForm>
      );

      // THEN
      const endSlotButton = component.getByRole("button", { name: END_SLOT_NAME });
      await expect.element(endSlotButton).toBeVisible();
      expect(endSlotButton.elements()).toHaveLength(1);
    }
  );

  test.for(poolFieldCases)("adds no end slot to a $fieldType given none", async ({ field }) => {
    // WHEN
    const component = await render(
      <TestForm>
        <DynamicField {...field} />
      </TestForm>
    );

    // THEN
    await expect.element(component.getByRole("tab", { name: "Value" })).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: END_SLOT_NAME }))
      .not.toBeInTheDocument();
  });
});
