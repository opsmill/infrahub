import type React from "react";
import { useParams } from "react-router";

import { Row } from "@/shared/components/container";

import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import {
  attributeListsOf,
  hasListConflict,
  isOwnerListProperty,
  type OwnerList,
} from "@/entities/diff/ui/node-diff/card-rows";
import { ConflictPicker } from "@/entities/diff/ui/node-diff/conflict";
import { DiffNodeProperty } from "@/entities/diff/ui/node-diff/node-property";
import { OwnerListRow } from "@/entities/diff/ui/node-diff/owner-list-row";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import type { DiffAttribute, DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

interface DiffNodeAttributeProps {
  attribute: DiffAttribute;
  status: DiffStatus;
  previousValue?: React.ReactNode;
  newValue?: React.ReactNode;
  // The lists that the diff sends as fields of their own, such as the owners given to this field.
  fieldLists?: OwnerList[];
}

export function DiffNodeAttribute({
  attribute,
  previousValue,
  newValue,
  status,
  fieldLists = [],
}: DiffNodeAttributeProps) {
  const { "*": branchName } = useParams();

  const lists = [...attributeListsOf(attribute), ...fieldLists];
  const otherProperties = attribute.properties.filter((property) => !isOwnerListProperty(property));
  const hasConflicts = attribute.contains_conflict || hasListConflict(fieldLists);

  return (
    <DiffRow
      status={status}
      hasConflicts={hasConflicts}
      title={
        <Row className="justify-between pr-2">
          <Row className="py-3 font-semibold">
            {attribute.name}
            {attribute.conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </Row>

          {!branchName && attribute.path_identifier && (
            <DiffThread path={attribute.path_identifier} />
          )}
        </Row>
      }
      left={previousValue}
      right={newValue}
    >
      <div className="divide-y border-t">
        {attribute.conflict && <ConflictPicker conflict={attribute.conflict} />}

        {otherProperties.map((property, index: number) => (
          <DiffNodeProperty key={index} property={property} status={status} />
        ))}

        {lists.map((ownerList, index) => (
          <OwnerListRow key={`${ownerList.list}-${index}`} {...ownerList} status={status} />
        ))}
      </div>
    </DiffRow>
  );
}
