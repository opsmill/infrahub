import { afterAll, afterEach, beforeAll, describe, expect, test } from "vitest";

import { store } from "@/shared/stores";

import { mapDiffLineageMetadata } from "@/entities/diff/api/diff-lineage-metadata.mappers";
import type {
  DiffAttribute,
  DiffNode as DiffNodeType,
  DiffProperty,
} from "@/entities/diff/domain/model/diff-node";
import { DiffNode } from "@/entities/diff/ui/node-diff/node";
import { proposedChangedState } from "@/entities/proposed-changes/stores/proposedChanges.atom";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import { generateProposedChange } from "../../../../../tests/fake/proposed-change";
import { generateNodeSchema, generateRelationshipSchema } from "../../../../../tests/fake/schema";
import { ShowConflictPickerContext } from "./conflict";

const NET_ENG = { id: "id-1", label: "Network Engineering" };
const NOC = { id: "id-2", label: "NOC on-call" };
const ALICE = { id: "id-3", label: "Alice Martin" };

type Item = { id: string; label: string };

const listOf = (items: Item[] | null) => ({
  value: items && JSON.stringify(items.map(({ id }) => id)),
  label: items?.length ? items.map(({ label }) => label).join(", ") : null,
});

const listProperty = (
  propertyType: "HAS_OWNER" | "HAS_SOURCE",
  previous: Item[] | null,
  next: Item[] | null,
  overrides: Partial<DiffProperty> = {}
): DiffProperty => ({
  property_type: propertyType,
  previous_value: listOf(previous).value,
  previous_label: listOf(previous).label,
  new_value: listOf(next).value,
  new_label: listOf(next).label,
  status: "UPDATED",
  conflict: null,
  path_identifier: "",
  last_changed_at: "2026-12-18T00:00:00Z",
  ...overrides,
});

const attribute = (name: string, properties: DiffProperty[]): DiffAttribute => ({
  uuid: `${name}-uuid`,
  name,
  properties,
  contains_conflict: properties.some(({ conflict }) => !!conflict),
  conflict: null,
  path_identifier: "",
});

const diffNode = (overrides: Partial<DiffNodeType>) => {
  const raw: DiffNodeType = {
    uuid: "device-1",
    kind: "TestDevice",
    label: "atl1-edge1",
    status: "UPDATED",
    parent: null,
    attributes: [],
    relationships: [],
    contains_conflict: false,
    conflict: null,
    path_identifier: "",
    ...overrides,
  };
  return { ...raw, ...mapDiffLineageMetadata(raw) };
};

// The card starts open when the URL selects its object.
const renderDiffNode = (node: ReturnType<typeof diffNode>) => {
  window.history.replaceState(null, "", `#${node.uuid}`);
  return render(<DiffNode node={node} sourceBranch="main" destinationBranch="test-branch" />);
};

describe("DiffNode owners and sources", () => {
  const initialNodeSchemas = store.get(nodeSchemasAtom);

  beforeAll(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({
        kind: "TestDevice",
        label: "Device",
        relationships: [generateRelationshipSchema({ name: "interfaces", label: "Interfaces" })],
      }),
    ]);
  });

  afterAll(() => {
    store.set(nodeSchemasAtom, initialNodeSchemas);
  });

  afterEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  test.each([
    { name: "node_metadata__target_sources", title: "Object metadata" },
    { name: "description__target_sources", title: "description" },
    { name: "interfaces__target_sources", title: "Interfaces" },
  ])(
    "groups $name and distinguishes assigned sources from direct sources",
    async ({ name, title }) => {
      // GIVEN
      const node = diffNode({
        attributes: [attribute(name, [listProperty("HAS_SOURCE", [], [ALICE])])],
      });

      // WHEN
      const component = await renderDiffNode(node);
      await component.getByText(title, { exact: true }).click();

      // THEN
      await expect.element(component.getByText(name)).not.toBeInTheDocument();
      await expect.element(component.getByText("sources given to object")).toBeVisible();
      await expect.element(component.getByText("Alice Martin(added)")).toBeVisible();
    }
  );

  test("shows the explicit empty state alongside the last removed owner", async () => {
    // GIVEN
    const node = diffNode({
      attributes: [attribute("node_metadata__owners", [listProperty("HAS_OWNER", [ALICE], [])])],
    });

    // WHEN
    const component = await renderDiffNode(node);
    await component.getByText("Object metadata").click();

    // THEN
    await expect.element(component.getByText("No owner")).toBeVisible();
    await expect.element(component.getByText("Alice Martin(removed)")).toBeVisible();
  });

  test.each(["ADDED", "REMOVED"] as const)(
    "hides the absent column of a %s object",
    async (status) => {
      // GIVEN
      const node = diffNode({
        status,
        attributes: [
          attribute("node_metadata__owners", [
            listProperty(
              "HAS_OWNER",
              status === "ADDED" ? null : [ALICE],
              status === "ADDED" ? [ALICE] : null
            ),
          ]),
        ],
      });

      // WHEN
      const component = await renderDiffNode(node);
      await component.getByText("Object metadata").click();

      // THEN
      await expect.element(component.getByText("Alice Martin")).toBeVisible();
      await expect.element(component.getByText("Inherited")).not.toBeInTheDocument();
    }
  );

  test("keeps the object's own owners and sources in a closed Object metadata row", async () => {
    // GIVEN
    const node = diffNode({
      attributes: [
        attribute("node_metadata__owners", [listProperty("HAS_OWNER", [NET_ENG], [NOC])]),
      ],
    });

    // WHEN
    const component = await renderDiffNode(node);

    // THEN
    await expect.element(component.getByText("Object metadata")).toBeVisible();
    await expect.element(component.getByText("NOC on-call")).not.toBeInTheDocument();
  });

  test("groups the object's own owners and sources in the Object metadata row", async () => {
    // GIVEN
    const node = diffNode({
      attributes: [
        attribute("node_metadata__owners", [
          listProperty("HAS_OWNER", [NET_ENG, NOC], [NOC, ALICE]),
        ]),
        attribute("node_metadata__sources", [listProperty("HAS_SOURCE", null, [NET_ENG])]),
      ],
    });
    const component = await renderDiffNode(node);

    // WHEN
    await component.getByText("Object metadata").click();

    // THEN
    await expect.element(component.getByText("owners", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Alice Martin(added)")).toBeVisible();
    await expect.element(component.getByText("Network Engineering(removed)")).toBeVisible();
    await expect.element(component.getByText("No sources")).toBeVisible();
  });

  test("names the owner states instead of showing empty values", async () => {
    // GIVEN
    const node = diffNode({
      attributes: [
        attribute("node_metadata__owners", [
          listProperty("HAS_OWNER", null, [], { status: "ADDED" }),
        ]),
        attribute("node_metadata__target_owners", [
          listProperty("HAS_OWNER", null, [NET_ENG], { status: "ADDED" }),
        ]),
      ],
    });
    const component = await renderDiffNode(node);

    // WHEN
    await component.getByText("Object metadata").click();

    // THEN
    await expect.element(component.getByText("Inherited")).toBeVisible();
    await expect.element(component.getByText("No owner")).toBeVisible();
    await expect.element(component.getByText("owners given to object")).toBeVisible();
    await expect.element(component.getByText("-", { exact: true })).toBeVisible();
  });

  test("shows the owners of an attribute and the owners given to it in the attribute row", async () => {
    // GIVEN
    const node = diffNode({
      attributes: [
        attribute("description", [
          {
            property_type: "HAS_VALUE",
            previous_value: "old description",
            new_value: "new description",
            status: "UPDATED",
            conflict: null,
            path_identifier: "",
            last_changed_at: "2026-12-18T00:00:00Z",
          },
          listProperty("HAS_OWNER", [NET_ENG], [NOC]),
        ]),
        attribute("description__target_owners", [
          listProperty("HAS_OWNER", null, [ALICE], { status: "ADDED" }),
        ]),
      ],
    });
    const component = await renderDiffNode(node);

    // WHEN
    await component.getByText("description", { exact: true }).click();

    // THEN
    await expect.element(component.getByText("description__target_owners")).not.toBeInTheDocument();
    await expect.element(component.getByText("NOC on-call(added)")).toBeVisible();
    await expect.element(component.getByText("owners given to object")).toBeVisible();
  });

  test("titles the owners of a relationship that has no other change with the relationship label", async () => {
    // GIVEN
    const node = diffNode({
      attributes: [
        attribute("interfaces__owners", [
          listProperty("HAS_OWNER", [NET_ENG], null, { status: "REMOVED" }),
        ]),
      ],
    });
    const component = await renderDiffNode(node);

    // WHEN
    await component.getByText("Interfaces").click();

    // THEN
    await expect.element(component.getByText("interfaces__owners")).not.toBeInTheDocument();
    await expect.element(component.getByText("Network Engineering")).toBeVisible();
    await expect.element(component.getByText("Inherited")).toBeVisible();
  });

  test("tells that a list kept its owners but is no longer a copy of the template", async () => {
    // GIVEN
    const node = diffNode({
      attributes: [
        attribute("node_metadata__owners", [listProperty("HAS_OWNER", [NET_ENG], [NET_ENG])]),
      ],
    });
    const component = await renderDiffNode(node);

    // WHEN
    await component.getByText("Object metadata").click();

    // THEN
    await expect
      .element(component.getByText("Same owners, no longer copied from the template"))
      .toBeVisible();
  });

  test("opens a conflict on owners with the owners that the default branch set", async () => {
    // GIVEN
    const node = diffNode({
      contains_conflict: true,
      attributes: [
        attribute("node_metadata__owners", [
          listProperty("HAS_OWNER", [NET_ENG], [NOC], {
            conflict: {
              uuid: "conflict-1",
              base_branch_action: "UPDATED",
              base_branch_changed_at: "2026-12-18T00:00:00Z",
              base_branch_value: JSON.stringify([ALICE.id]),
              base_branch_label: ALICE.label,
              diff_branch_action: "UPDATED",
              diff_branch_changed_at: "2026-12-18T00:00:00Z",
              diff_branch_value: JSON.stringify([NOC.id]),
              diff_branch_label: NOC.label,
              selected_branch: null,
            },
          }),
        ]),
      ],
    });

    // WHEN
    const component = await renderDiffNode(node);

    // THEN
    await expect.element(component.getByText("Also changed on the default branch")).toBeVisible();
    await expect.element(component.getByText("Alice Martin", { exact: true })).toBeVisible();
  });

  test("keeps the labels of a list as text when they cannot be matched to its owners", async () => {
    // GIVEN
    const node = diffNode({
      status: "ADDED",
      attributes: [
        attribute("node_metadata__owners", [
          listProperty("HAS_OWNER", null, null, {
            status: "ADDED",
            new_value: JSON.stringify([NET_ENG.id, ALICE.id]),
            new_label: "Network Engineering, Martin, Alice",
          }),
        ]),
      ],
    });
    const component = await renderDiffNode(node);

    // WHEN
    await component.getByText("Object metadata").click();

    // THEN
    await expect.element(component.getByText("Network Engineering, Martin, Alice")).toBeVisible();
    await expect.element(component.getByText("Inherited")).not.toBeInTheDocument();
  });

  test("shows a deleted owner with the label that the diff gives it", async () => {
    // GIVEN
    const node = diffNode({
      attributes: [
        attribute("node_metadata__owners", [
          listProperty("HAS_OWNER", [NET_ENG, { id: "id-9", label: "deleted owner" }], [NET_ENG]),
        ]),
      ],
    });
    const component = await renderDiffNode(node);

    // WHEN
    await component.getByText("Object metadata").click();

    // THEN
    await expect.element(component.getByText("deleted owner(removed)")).toBeVisible();
  });
});

describe("DiffNode conflicts", () => {
  const initialProposedChange = store.get(proposedChangedState);

  beforeAll(() => {
    store.set(proposedChangedState, generateProposedChange());
  });

  afterAll(() => {
    store.set(proposedChangedState, initialProposedChange);
  });

  afterEach(() => {
    window.history.replaceState(null, "", "/");
  });

  const nodeWithValueConflict = diffNode({
    contains_conflict: true,
    attributes: [
      attribute("description", [
        {
          property_type: "HAS_VALUE",
          previous_value: "Edge router",
          new_value: "Edge router, rack 4",
          status: "UPDATED",
          path_identifier: "",
          last_changed_at: "2026-12-18T00:00:00Z",
          conflict: {
            uuid: "conflict-1",
            base_branch_action: "UPDATED",
            base_branch_changed_at: "2026-12-18T00:00:00Z",
            base_branch_value: "Edge router, rack 2",
            diff_branch_action: "UPDATED",
            diff_branch_changed_at: "2026-12-18T00:00:00Z",
            diff_branch_value: "Edge router, rack 4",
            selected_branch: null,
          },
        },
      ]),
    ],
  });

  const targetSourceConflict = diffNode({
    contains_conflict: true,
    attributes: [
      attribute("interfaces__target_sources", [
        listProperty("HAS_SOURCE", [ALICE], [NOC], {
          conflict: {
            uuid: "conflict-source",
            base_branch_action: "UPDATED",
            base_branch_changed_at: "2026-12-18T00:00:00Z",
            base_branch_value: JSON.stringify([NET_ENG.id]),
            base_branch_label: NET_ENG.label,
            diff_branch_action: "UPDATED",
            diff_branch_changed_at: "2026-12-18T00:00:00Z",
            diff_branch_value: JSON.stringify([NOC.id]),
            diff_branch_label: NOC.label,
            selected_branch: "BASE_BRANCH",
          },
        }),
      ]),
    ],
  });

  test("shows the selected branch for a target source conflict in a proposed change", async () => {
    // GIVEN
    window.history.replaceState(null, "", "#" + targetSourceConflict.uuid);

    // WHEN
    const component = await render(
      <ShowConflictPickerContext value={true}>
        <DiffNode node={targetSourceConflict} sourceBranch="main" destinationBranch="test-branch" />
      </ShowConflictPickerContext>
    );

    // THEN
    await expect.element(component.getByText("sources given to object")).toBeVisible();
    await expect.element(component.getByText(NET_ENG.label, { exact: true })).toBeVisible();
    await expect.element(component.getByText("NOC on-call(added)")).toBeVisible();
    await expect.element(component.getByText("Alice Martin(removed)")).toBeVisible();
    const picker = component.getByTestId("conflict-resolution");
    await expect.element(picker).toBeVisible();
    await expect.element(picker.getByRole("checkbox").first()).toBeChecked();
    await expect.element(picker.getByRole("checkbox").last()).not.toBeChecked();
  });

  test("shows the conflicting target sources without a picker on a branch", async () => {
    // GIVEN
    const node = targetSourceConflict;

    // WHEN
    const component = await renderDiffNode(node);

    // THEN
    await expect.element(component.getByText("sources given to object")).toBeVisible();
    await expect.element(component.getByText(NET_ENG.label, { exact: true })).toBeVisible();
    await expect.element(component.getByText("NOC on-call(added)")).toBeVisible();
    await expect.element(component.getByText("Alice Martin(removed)")).toBeVisible();
    const picker = component.getByTestId("conflict-resolution");
    await expect.element(picker).not.toBeInTheDocument();
  });

  test("offers to resolve a conflict on a value in a proposed change", async () => {
    // GIVEN
    window.history.replaceState(
      null,
      "",
      `/proposed-changes/pc-1/data#${nodeWithValueConflict.uuid}`
    );

    // WHEN
    const component = await render(
      <ShowConflictPickerContext value={true}>
        <DiffNode
          node={nodeWithValueConflict}
          sourceBranch="main"
          destinationBranch="test-branch"
        />
      </ShowConflictPickerContext>
    );

    // THEN
    await expect
      .element(component.getByText("Choose the branch to resolve the conflict:"))
      .toBeVisible();
  });

  test("does not offer to resolve a conflict on the diff of a branch named like the proposed changes page", async () => {
    // GIVEN
    window.history.replaceState(
      null,
      "",
      `/branches/proposed-changes/data#${nodeWithValueConflict.uuid}`
    );

    // WHEN
    const component = await render(
      <DiffNode node={nodeWithValueConflict} sourceBranch="main" destinationBranch="test-branch" />
    );

    // THEN
    await expect.element(component.getByText("Edge router, rack 2")).toBeVisible();
    await expect
      .element(component.getByText("Choose the branch to resolve the conflict:"))
      .not.toBeInTheDocument();
  });
});
