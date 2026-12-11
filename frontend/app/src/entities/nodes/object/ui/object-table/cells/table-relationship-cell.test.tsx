import type { ColumnDef } from "@tanstack/react-table";
import { beforeEach, describe, expect, test } from "vitest";
import { userEvent } from "vitest/browser";

import { DataTable } from "@/shared/components/table/data-table";
import { TableCell } from "@/shared/components/table/table-cell";
import { store } from "@/shared/stores";

import type { NodeRelationshipMany } from "@/entities/nodes/object/domain/model/node";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../../tests/components/render";
import {
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../../tests/fake/schema";
import { TableRelationshipCell } from "./table-relationship-cell";

const PEER_KIND = "TestingClusterNode";

const peerSchema = generateNodeSchema({
  kind: PEER_KIND,
  namespace: "Testing",
  name: "ClusterNode",
  display_label: "{{ name__value }}",
});

const nodesRelationship = generateRelationshipSchema({
  name: "nodes",
  label: "Nodes",
  peer: PEER_KIND,
  cardinality: "many",
});

interface ClusterRow {
  id: string;
  __typename: string;
  nodes: NodeRelationshipMany;
}

const MIN_READABLE_LABEL_PX = 40;

const LONG_PEER_LABEL = "ethernet1-1-uplink-to-spine-01-in-the-amsterdam-east-campus-datacenter";

const buildCluster = (peerCount: number, labels: string[] = []): ClusterRow => ({
  id: "cluster-1",
  __typename: "TestingCluster",
  nodes: {
    edges: Array.from({ length: peerCount }, (_, index) => ({
      node: {
        id: `peer-${index}`,
        __typename: PEER_KIND,
        display_label: labels[index] ?? `cluster-node-${String(index + 1).padStart(2, "0")}`,
      },
    })),
  },
});

const columns: ColumnDef<ClusterRow>[] = [
  {
    id: "name",
    header: () => <div>Name</div>,
    cell: () => <TableCell>cluster-1</TableCell>,
  },
  {
    id: "nodes",
    header: () => <div>Nodes</div>,
    cell: ({ row }) => (
      <TableCell data-testid="nodes-cell">
        <TableRelationshipCell
          relationshipSchema={nodesRelationship}
          relationshipData={row.original.nodes}
        />
      </TableCell>
    ),
  },
  {
    id: "witness",
    header: () => <div>Witness</div>,
    cell: () => <TableCell>witness-1</TableCell>,
  },
  {
    id: "actions",
    header: () => <div />,
    cell: () => <TableCell />,
  },
];

const renderClusterTable = (peerCount: number, labels?: string[]) =>
  render(
    <div className="w-400">
      <DataTable columns={columns} data={[buildCluster(peerCount, labels)]} />
    </div>
  );

const nodesCell = () => document.querySelector<HTMLElement>('[data-testid="nodes-cell"]')!;

describe("TableRelationshipCell with many peers in a capped column", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [peerSchema]);
  });

  test("keeps the peer pills inside the cell instead of covering the next column", async () => {
    // GIVEN
    const peerCount = 13;

    // WHEN
    await renderClusterTable(peerCount);

    // THEN
    const cell = nodesCell();
    expect(cell.querySelectorAll("a")).toHaveLength(2);
    expect(cell.querySelector("button")?.textContent).toBe("+11");
    expect(cell.scrollWidth).toBeLessThanOrEqual(cell.clientWidth);
  });

  test("truncates a long first peer name inside the cell and keeps the second peer readable", async () => {
    // GIVEN
    const peerCount = 3;

    // WHEN
    const component = await renderClusterTable(peerCount, [LONG_PEER_LABEL]);

    // THEN
    const cell = nodesCell();
    expect(cell.scrollWidth).toBeLessThanOrEqual(cell.clientWidth);

    const firstLabel = component.getByText(LONG_PEER_LABEL).element() as HTMLElement;
    expect(firstLabel.scrollWidth).toBeGreaterThan(firstLabel.clientWidth);
    expect(getComputedStyle(firstLabel).textOverflow).toBe("ellipsis");

    // About five characters at text-sm; below that the label is only an ellipsis.
    const secondLabel = component.getByText("cluster-node-02").element();
    expect(secondLabel.clientWidth).toBeGreaterThanOrEqual(MIN_READABLE_LABEL_PX);
  });

  test("shows two peers in full when both fit, even if the first is long", async () => {
    // GIVEN
    const labels = ["ethernet1-1-uplink-to-spine-01", "B"];

    // WHEN
    const component = await renderClusterTable(labels.length, labels);

    // THEN
    for (const label of labels) {
      const element = component.getByText(label, { exact: true }).element();
      expect(element.scrollWidth).toBeLessThanOrEqual(element.clientWidth);
    }
  });

  test("lists the peers that do not fit when the count is activated with the keyboard", async () => {
    // GIVEN
    const component = await renderClusterTable(13);
    const moreButton = component.getByRole("button", { name: "Show 11 more" });
    moreButton.element().focus();

    // WHEN
    await userEvent.keyboard("{Enter}");

    // THEN
    await expect.element(component.getByRole("link", { name: "cluster-node-13" })).toBeVisible();
  });

  test("lists the peers that do not fit when the count is clicked", async () => {
    // GIVEN
    const component = await renderClusterTable(13);

    // WHEN
    await component.getByRole("button", { name: "Show 11 more" }).click();

    // THEN
    await expect.element(component.getByRole("link", { name: "cluster-node-13" })).toBeVisible();
  });

  test("shows the full label of the first peer when the cell has several peers", async () => {
    // GIVEN
    const peerCount = 6;

    // WHEN
    const component = await renderClusterTable(peerCount);

    // THEN
    const firstLabel = component.getByText("cluster-node-01").element();
    expect(firstLabel.scrollWidth).toBeLessThanOrEqual(firstLabel.clientWidth);
  });
});
