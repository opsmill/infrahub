import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import { getIpPrefixTreeMap } from "@/entities/ipam/ip-prefixes/domain/use-cases/get-ip-prefix-tree-map";
import { IpPrefixTreeMap } from "@/entities/ipam/ip-prefixes/ui/ip-prefix-tree-map";
import { PERMISSION_ALLOW_ALL } from "@/entities/permission/domain/model/permission";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import {
  generateSlash18ChildrenOfDemoSupernet,
  generateTreeMapParent,
} from "../../../../../tests/fake/ip-prefix-tree-map";
import { generateNodeSchema } from "../../../../../tests/fake/schema";

vi.mock("@/entities/ipam/ip-prefixes/domain/use-cases/get-ip-prefix-tree-map");

const PARENT_SCHEMA = generateNodeSchema({
  kind: "IpamIPPrefix",
  inherit_from: ["BuiltinIPPrefix"],
});

const initialNodeSchemas = store.get(nodeSchemasAtom);

beforeAll(() => {
  store.set(nodeSchemasAtom, [PARENT_SCHEMA]);
});

afterAll(() => {
  store.set(nodeSchemasAtom, initialNodeSchemas);
});

afterEach(() => {
  vi.resetAllMocks();
});

const renderMap = () =>
  render(
    <IpPrefixTreeMap
      parentId="parent-id"
      parentSchema={PARENT_SCHEMA}
      permission={PERMISSION_ALLOW_ALL}
    />
  );

describe("IpPrefixTreeMap", () => {
  it("announces how many children are shown when the parent has more than the cap", async () => {
    // GIVEN
    vi.mocked(getIpPrefixTreeMap).mockResolvedValue({
      parent: generateTreeMapParent({ cidr: "10.0.0.0/8" }),
      children: generateSlash18ChildrenOfDemoSupernet(1000),
      freeBlocks: [],
      totalChildCount: 1200,
      isCapped: true,
      droppedChildCount: 0,
    });

    // WHEN
    const component = await renderMap();

    // THEN
    await expect
      .element(component.getByRole("status"))
      .toMatchTextContent("Showing the first 1,000 of 1,200 children");
    await expect
      .element(component.getByRole("link", { name: /not loaded$/ }).first())
      .toBeVisible();
  });

  it("shows no cap notice when every child fits in the map", async () => {
    // GIVEN
    vi.mocked(getIpPrefixTreeMap).mockResolvedValue({
      parent: generateTreeMapParent({ cidr: "10.0.0.0/8" }),
      children: generateSlash18ChildrenOfDemoSupernet(2),
      freeBlocks: [],
      totalChildCount: 2,
      isCapped: false,
      droppedChildCount: 0,
    });

    // WHEN
    const component = await renderMap();

    // THEN
    await expect
      .element(component.getByRole("group", { name: "Tree map of 10.0.0.0/8" }))
      .toBeVisible();
    await expect.element(component.getByRole("status")).not.toBeInTheDocument();
  });

  it("tells the user how many children the map could not draw and links to the Children tab", async () => {
    // GIVEN
    vi.mocked(getIpPrefixTreeMap).mockResolvedValue({
      parent: generateTreeMapParent({ id: "parent-id", cidr: "10.0.0.0/8" }),
      children: generateSlash18ChildrenOfDemoSupernet(2),
      freeBlocks: [],
      totalChildCount: 2,
      isCapped: false,
      droppedChildCount: 2,
    });

    // WHEN
    const component = await renderMap();

    // THEN
    await expect
      .element(component.getByRole("status"))
      .toMatchTextContent(
        "2 child prefixes could not be drawn and their space is left blank. View them in the Children tab."
      );
    await expect
      .element(component.getByRole("link", { name: "Children tab" }))
      .toHaveAttribute("href", "/ipam/IpamIPPrefix/parent-id/children");
  });

  it("uses the singular wording when the map could not draw one child", async () => {
    // GIVEN
    vi.mocked(getIpPrefixTreeMap).mockResolvedValue({
      parent: generateTreeMapParent({ cidr: "10.0.0.0/8" }),
      children: generateSlash18ChildrenOfDemoSupernet(2),
      freeBlocks: [],
      totalChildCount: 2,
      isCapped: false,
      droppedChildCount: 1,
    });

    // WHEN
    const component = await renderMap();

    // THEN
    await expect
      .element(component.getByRole("status"))
      .toMatchTextContent(
        "1 child prefix could not be drawn and its space is left blank. View it in the Children tab."
      );
  });

  it("shows the empty state for an address prefix with no child prefixes", async () => {
    // GIVEN
    vi.mocked(getIpPrefixTreeMap).mockResolvedValue({
      parent: generateTreeMapParent({
        cidr: "10.0.0.0/16",
        memberType: "address",
        utilization: 12,
      }),
      children: [],
      freeBlocks: [],
      totalChildCount: 0,
      isCapped: false,
      droppedChildCount: 0,
    });

    // WHEN
    const component = await renderMap();

    // THEN
    await expect.element(component.getByTestId("ip-prefix-tree-map-empty")).toBeVisible();
    await expect.element(component.getByTestId("ip-prefix-tree-map")).not.toBeInTheDocument();
  });

  it("shows the map for an address prefix that still holds child prefixes", async () => {
    // GIVEN
    vi.mocked(getIpPrefixTreeMap).mockResolvedValue({
      parent: generateTreeMapParent({ cidr: "10.0.0.0/8", memberType: "address" }),
      children: generateSlash18ChildrenOfDemoSupernet(3),
      freeBlocks: [],
      totalChildCount: 3,
      isCapped: false,
      droppedChildCount: 0,
    });

    // WHEN
    const component = await renderMap();

    // THEN
    await expect
      .element(component.getByRole("group", { name: "Tree map of 10.0.0.0/8" }))
      .toBeVisible();
    await expect.element(component.getByTestId("ip-prefix-tree-map-empty")).not.toBeInTheDocument();
  });
});
