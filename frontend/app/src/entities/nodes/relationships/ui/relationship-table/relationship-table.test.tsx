import { afterAll, beforeAll, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { store } from "@/shared/stores";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getObjectRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-object-relationships";
import { getRelationshipCount } from "@/entities/nodes/relationships/domain/use-cases/get-relationship-count";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import { generateRelationshipNode } from "../../../../../../tests/fake/node";
import { generatePermission } from "../../../../../../tests/fake/permission";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { RelationshipTable } from "./relationship-table";

vi.mock("@/entities/nodes/relationships/domain/use-cases/get-object-relationships");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationship-count");
vi.mock("@/entities/permission/domain/use-cases/get-object-permissions");

const PARENT_KIND = "TestingDevice";
const PEER_KIND = "TestingInterface";
const RELATIONSHIP_NAME = "interfaces";
const DESCRIPTION_VALUE = "uplink to spine";
const RESPONSE_TIME_MS = 20;

// `internal_note` is `display: "extra"`, so the relationship fetch path never selects it. It is the
// probe for the surface: the object surface would offer it, this one must not.
const peerSchema = generateNodeSchema({
  kind: PEER_KIND,
  name: "Interface",
  label: "Interface",
  attributes: [
    generateAttributeSchema({ name: "name", label: "Name", kind: "Text", order_weight: 1000 }),
    generateAttributeSchema({
      name: "description",
      label: "Description",
      kind: "Text",
      order_weight: 2000,
    }),
    generateAttributeSchema({
      name: "internal_note",
      label: "Internal note",
      kind: "Text",
      display: "extra",
      order_weight: 3000,
    }),
  ],
  relationships: [],
});

const parentSchema = generateNodeSchema({
  kind: PARENT_KIND,
  name: "Device",
  label: "Device",
  attributes: [],
  relationships: [
    generateRelationshipSchema({
      name: RELATIONSHIP_NAME,
      peer: PEER_KIND,
      kind: "Component",
      cardinality: "many",
    }),
  ],
});

const relationshipRows = [
  {
    id: "interface-1",
    __typename: PEER_KIND,
    display_label: "Ethernet1",
    name: { value: "Ethernet1" },
    description: { value: DESCRIPTION_VALUE },
    internal_note: { value: "not fetched here" },
  },
] as unknown as NodeObject[];

const seedColumnsInUrl = ({ hidden, shown }: { hidden?: string; shown?: string }) => {
  const search = new URLSearchParams();
  if (hidden) search.set("hide_columns", hidden);
  if (shown) search.set("show_columns", shown);

  window.history.replaceState(null, "", `${window.location.pathname}?${search}`);
};

const renderLoadedRelationshipTable = async ({ hostHeight = 400 } = {}) => {
  const component = await render(
    <div className="flex flex-col overflow-hidden" style={{ height: hostHeight }}>
      <RelationshipTable
        relationshipSchema={peerSchema}
        parentId="device-1"
        parentKind={PARENT_KIND}
        relationshipName={RELATIONSHIP_NAME}
      />
    </div>
  );
  await expect
    .element(component.getByRole("link", { name: "Ethernet1", exact: true }))
    .toBeVisible();

  return component;
};

const scrollToEnd = (component: Awaited<ReturnType<typeof render>>) =>
  userEvent.wheel(component.getByText("Name", { exact: true }), { delta: { y: 5000 } });

const mockPeers = (peers: NodeObject[]) => {
  vi.mocked(getRelationshipCount).mockResolvedValue(peers.length);
  vi.mocked(getObjectRelationships).mockImplementation(async ({ offset = 0, limit }) => {
    // An answer in the same tick would skip the loading state that every real request renders.
    await new Promise((resolve) => setTimeout(resolve, RESPONSE_TIME_MS));
    return peers.slice(offset, limit && offset + limit);
  });
};

const getRequestedOffsets = () =>
  vi.mocked(getObjectRelationships).mock.calls.map(([{ offset }]) => offset);

const nodeSchemasBeforeSuite = store.get(nodeSchemasAtom);

beforeAll(() => {
  store.set(nodeSchemasAtom, [parentSchema, peerSchema]);
});

afterAll(() => {
  store.set(nodeSchemasAtom, nodeSchemasBeforeSuite);
});

beforeEach(() => {
  window.history.replaceState(null, "", window.location.pathname);
  vi.mocked(getObjectPermissions).mockResolvedValue(generatePermission());
});

describe("RelationshipTable columns", () => {
  beforeEach(() => {
    mockPeers(relationshipRows);
  });

  test("hides a column the hide param names, header and body cells alike", async () => {
    // GIVEN
    seedColumnsInUrl({ hidden: "description" });

    // WHEN
    const component = await renderLoadedRelationshipTable();

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.getByText("Description")).not.toBeInTheDocument();
    await expect.element(component.getByText(DESCRIPTION_VALUE)).not.toBeInTheDocument();
  });

  test("ignores a show param naming a field the relationship fetch never requests", async () => {
    // GIVEN
    seedColumnsInUrl({ shown: "internal_note" });

    // WHEN
    const component = await renderLoadedRelationshipTable();

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.getByText("Internal note")).not.toBeInTheDocument();
  });

  // With every rendered field column hidden, the table hands one back rather than rendering none.
  test("keeps a field column when the params ask to hide every one it renders", async () => {
    // GIVEN
    seedColumnsInUrl({ hidden: "name,description", shown: "internal_note" });

    // WHEN
    const component = await renderLoadedRelationshipTable();

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.getByText("Description")).not.toBeInTheDocument();
  });

  test("offers only the columns this table renders in its toolbar picker", async () => {
    // GIVEN
    const component = await renderLoadedRelationshipTable();

    // WHEN
    await component.getByRole("button", { name: "Columns" }).click();

    // THEN
    await expect.element(component.getByRole("menuitem", { name: "Name" })).toBeVisible();
    await expect.element(component.getByRole("menuitem", { name: "Description" })).toBeVisible();
    await expect
      .element(component.getByRole("menuitem", { name: "Internal note" }))
      .not.toBeInTheDocument();
  });
});

describe("RelationshipTable pagination", () => {
  const threePagesOfPeers = Array.from({ length: 100 }, (_, index) =>
    generateRelationshipNode({
      id: `interface-${index + 1}`,
      __typename: PEER_KIND,
      display_label: `Ethernet${index + 1}`,
    })
  );

  beforeEach(() => {
    vi.mocked(getObjectRelationships).mockReset();
    mockPeers(threePagesOfPeers);
  });

  test("loads the third page when the user scrolls to the end of the second", async () => {
    // GIVEN
    const component = await renderLoadedRelationshipTable();
    await scrollToEnd(component);
    await expect.element(component.getByRole("link", { name: "Ethernet80" })).toBeInTheDocument();

    // WHEN
    await scrollToEnd(component);

    // THEN
    await expect.element(component.getByRole("link", { name: "Ethernet100" })).toBeInTheDocument();
    expect(getRequestedOffsets()).toEqual([0, 40, 80]);
  });

  test("requests a page once when the user scrolls past its placeholder rows", async () => {
    // GIVEN
    const component = await renderLoadedRelationshipTable();
    const lastRowOfFirstPage = component.getByRole("link", { name: "Ethernet40" });
    const placeholderRows = component.getByRole("checkbox", { disabled: true });
    let answerSecondPage: (peers: NodeObject[]) => void = () => {};
    vi.mocked(getObjectRelationships).mockReturnValue(
      new Promise((resolve) => {
        answerSecondPage = resolve;
      })
    );
    await scrollToEnd(component);
    await expect.element(placeholderRows.first()).toBeInTheDocument();

    // WHEN
    await scrollToEnd(component);

    // THEN
    await expect.element(lastRowOfFirstPage).not.toBeInViewport();
    answerSecondPage(threePagesOfPeers.slice(40, 80));
    await expect.element(component.getByRole("link", { name: "Ethernet80" })).toBeInTheDocument();
    expect(getRequestedOffsets()).toEqual([0, 40]);
  });

  test("loads every page when the table is taller than its rows", async () => {
    // GIVEN
    const hostHeight = 5000;

    // WHEN
    const component = await renderLoadedRelationshipTable({ hostHeight });

    // THEN
    await expect.element(component.getByRole("link", { name: "Ethernet100" })).toBeInTheDocument();
    const renderedLabels = component
      .getByRole("link", { name: /^Ethernet\d+$/ })
      .elements()
      .map((link) => link.textContent);
    expect(renderedLabels).toEqual(threePagesOfPeers.map(({ display_label }) => display_label));
  });
});
