import type { ColumnDef } from "@tanstack/react-table";
import { beforeEach, describe, expect, test } from "vitest";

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

const buildCluster = (peerCount: number): ClusterRow => ({
  id: "cluster-1",
  __typename: "TestingCluster",
  nodes: {
    edges: Array.from({ length: peerCount }, (_, index) => ({
      node: {
        id: `peer-${index}`,
        __typename: PEER_KIND,
        display_label: `cluster-node-${String(index + 1).padStart(2, "0")}`,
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

const renderClusterTable = (peerCount: number) =>
  render(
    <div className="w-400">
      <DataTable columns={columns} data={[buildCluster(peerCount)]} />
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
    expect(cell.querySelectorAll("a").length).toBeGreaterThan(0);
    expect(cell.scrollWidth).toBeLessThanOrEqual(cell.clientWidth);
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
