import { useParams } from "react-router";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";

import { hasListConflict, type OwnerList } from "@/entities/diff/ui/node-diff/card-rows";
import { OwnerListRow } from "@/entities/diff/ui/node-diff/owner-list-row";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import type { DiffRelationship, DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

import { DiffNodeRelationshipElement } from "./node-relationship-element";

interface DiffNodeRelationshipProps {
  relationship: DiffRelationship;
  status: DiffStatus;
  // The lists of the relationship, which the diff sends as fields of their own.
  fieldLists?: OwnerList[];
}

export function DiffNodeRelationship({
  status,
  relationship,
  fieldLists = [],
}: DiffNodeRelationshipProps) {
  const { "*": branchName } = useParams();

  const AddedCount = relationship.elements.filter(({ status }) => status === "ADDED").length;
  const RemovedCount = relationship.elements.filter(({ status }) => status === "REMOVED").length;
  const UpdatedCount = relationship.elements.filter(({ status }) => status === "UPDATED").length;
  return (
    <DiffRow
      status={status}
      hasConflicts={relationship.contains_conflict || hasListConflict(fieldLists)}
      title={
        <Row className="justify-between pr-2">
          <div className="py-2 font-semibold">{relationship.label}</div>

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
        {fieldLists.map((ownerList, index) => (
          <OwnerListRow key={`${ownerList.list}-${index}`} {...ownerList} status={status} />
        ))}
        {relationship.elements.map((element, index: number) => (
          <DiffNodeRelationshipElement key={index} element={element} status={status} />
        ))}
      </div>
    </DiffRow>
  );
}
