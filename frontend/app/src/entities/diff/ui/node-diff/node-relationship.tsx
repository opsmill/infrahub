import { useParams } from "react-router";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";

import type {
  DiffLineageMetadataChange,
  DiffTreeRelationship,
} from "@/entities/diff/domain/model/diff-lineage-metadata";
import type { DiffStatus } from "@/entities/diff/domain/model/diff-node";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

import { DiffLineageMetadataRows, hasLineageMetadataConflict } from "./diff-lineage-metadata-rows";
import { DiffNodeRelationshipElement } from "./node-relationship-element";

interface DiffNodeRelationshipProps {
  relationship: DiffTreeRelationship;
  status: DiffStatus;
  // The lists of the relationship, which the diff sends as fields of their own.
  metadata: DiffLineageMetadataChange[];
}

export function DiffNodeRelationship({
  status,
  relationship,
  metadata,
}: DiffNodeRelationshipProps) {
  const { "*": branchName } = useParams();

  const AddedCount = relationship.elements.filter(({ status }) => status === "ADDED").length;
  const RemovedCount = relationship.elements.filter(({ status }) => status === "REMOVED").length;
  const UpdatedCount = relationship.elements.filter(({ status }) => status === "UPDATED").length;
  return (
    <DiffRow
      status={status}
      hasConflicts={relationship.contains_conflict || hasLineageMetadataConflict(metadata)}
      title={
        <Row className="justify-between pr-2">
          <div className="py-2 font-semibold">{relationship.label || relationship.name}</div>

          {!branchName && relationship.path_identifier && (
            <DiffThread path={relationship.path_identifier} />
          )}
        </Row>
      }
      right={
        <div className="space-x-1">
          {AddedCount > 0 && (
            <Badge variant="green" className="gap-1 font-medium">
              <Icon icon="mdi:plus-circle-outline" />
              {AddedCount}
            </Badge>
          )}
          {UpdatedCount > 0 && (
            <Badge variant="blue" className="gap-1 font-medium">
              <Icon icon="mdi:plus-circle-outline" />
              {UpdatedCount}
            </Badge>
          )}
          {RemovedCount > 0 && (
            <Badge variant="red" className="gap-1 font-medium">
              <Icon icon="mdi:minus-circle-outline" />
              {RemovedCount}
            </Badge>
          )}
        </div>
      }
    >
      <div className="divide-y border-t">
        <DiffLineageMetadataRows metadata={metadata} status={status} />
        {relationship.elements.map((element, index: number) => (
          <DiffNodeRelationshipElement key={index} element={element} status={status} />
        ))}
      </div>
    </DiffRow>
  );
}
