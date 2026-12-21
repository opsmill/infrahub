import { useParams } from "react-router";

import { Row } from "@/shared/components/container";

import type { DiffPeer } from "@/entities/diff/domain/model/diff-lineage-metadata";
import type { DiffStatus } from "@/entities/diff/domain/model/diff-node";
import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import { DiffBadge, DiffRow } from "@/entities/diff/ui/node-diff/utils";

import { DiffLineageMetadataRows, hasLineageMetadataConflict } from "./diff-lineage-metadata-rows";
import { DiffNodeProperty } from "./node-property";

interface DiffNodeRelationshipElementProps {
  element: DiffPeer;
  status: DiffStatus;
}

export function DiffNodeRelationshipElement({ element, status }: DiffNodeRelationshipElementProps) {
  const { "*": branchName } = useParams();

  return (
    <DiffRow
      status={status}
      hasConflicts={element.contains_conflict || hasLineageMetadataConflict(element.metadata)}
      iconClassName="left-4"
      title={
        <Row className="justify-between pr-2 pl-4">
          <Row className="gap-1 py-2">
            <DiffBadge size="icon" status={element.status} className="p-0.5" /> {element.peer_label}
            {element.conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </Row>

          {!branchName && element.path_identifier && <DiffThread path={element.path_identifier} />}
        </Row>
      }
      right={element.status === "ADDED" && element.peer_label}
      left={element.status === "REMOVED" && element.peer_label}
    >
      <div className="divide-y border-t">
        {element.properties
          .filter((property) => property.status !== "UNCHANGED")
          .map((property, index) => (
            <DiffNodeProperty key={index} property={property} status={status} className="pl-8" />
          ))}
        <DiffLineageMetadataRows
          metadata={element.metadata}
          status={element.status}
          className="pl-8"
        />
      </div>
    </DiffRow>
  );
}
