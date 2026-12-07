import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { FormContext } from "@/shared/components/form/utils/form-context";

import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

import { render } from "../../../tests/components/render";
import { generateNodeSchema } from "../../../tests/fake/schema";
import { Component as IpamDetailsTreeMapPage } from "./ipam-details-tree-map-page";

vi.mock("@/entities/permission/ui/require-object-permissions", () => ({
  RequireObjectPermissions: ({
    children,
  }: {
    children: (props: { permission: unknown }) => React.ReactNode;
  }) => children({ permission: {} }),
}));

vi.mock("@/entities/ipam/ip-prefixes/ui/ip-prefix-tree-map", () => ({
  IpPrefixTreeMap: ({ parentId }: { parentId: string }) => <p>Tree map of {parentId}</p>,
}));

const renderPage = (parentSchema: ModelSchema, parentData: NodeObject) =>
  render(
    <FormContext value={{ parentSchema, parentData }}>
      <IpamDetailsTreeMapPage />
    </FormContext>
  );

describe("IPAM details Tree Map page", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders the tree map for an IP prefix", async () => {
    const prefixSchema = generateNodeSchema({
      kind: "IpamIPPrefix",
      inherit_from: [IP_PREFIX_GENERIC],
    });

    const component = await renderPage(prefixSchema, { id: "prefix-1" } as NodeObject);

    await expect.element(component.getByText("Tree map of prefix-1")).toBeVisible();
  });

  it("shows an error for an IPAM object that is not an IP prefix", async () => {
    const addressSchema = generateNodeSchema({
      kind: "IpamIPAddress",
      inherit_from: ["BuiltinIPAddress"],
    });

    const component = await renderPage(addressSchema, { id: "address-1" } as NodeObject);

    await expect
      .element(component.getByText("The Tree Map is only available for IP prefixes"))
      .toBeVisible();
    await expect.element(component.getByText("Tree map of address-1")).not.toBeInTheDocument();
  });
});
