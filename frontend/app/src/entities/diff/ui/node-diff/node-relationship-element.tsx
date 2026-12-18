import { useParams } from "react-router";

import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import { attributeListsOf, isOwnerListProperty } from "@/entities/diff/ui/node-diff/card-rows";
import { OwnerListRow } from "@/entities/diff/ui/node-diff/owner-list-row";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import type { DiffRelationshipElement, DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { DiffBadge, DiffRow } from "@/entities/diff/ui/node-diff/utils";

import { DiffNodeProperty } from "./node-property";

type DiffNodeElementProps = {
  element: DiffRelationshipElement;
  status: DiffStatus;
};

export const DiffNodeRelationshipElement = ({ element, status }: DiffNodeElementProps) => {
  const { "*": branchName } = useParams();

  return (
    <DiffRow
      status={status}
      iconClassName="left-4"
      title={
        <div className="flex items-center justify-between pr-2 pl-4">
          <div className="flex gap-1 py-2">
            <DiffBadge size="icon" status={element.status} className="p-0.5" /> {element.peer_label}
            {element.conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </div>

          {!branchName && element.path_identifier && <DiffThread path={element.path_identifier} />}
        </div>
      }
      right={element.status === "ADDED" && element.peer_label}
      left={element.status === "REMOVED" && element.peer_label}
    >
      <div className="divide-y border-t">
        {element.properties
          .filter((property) => property.status !== "UNCHANGED" && !isOwnerListProperty(property))
          .map((property, index) => (
            <DiffNodeProperty key={index} property={property} status={status} className="pl-8" />
          ))}
        {attributeListsOf(element).map((ownerList) => (
          <OwnerListRow key={ownerList.list} {...ownerList} status={status} className="pl-8" />
        ))}
      </div>
    </DiffRow>
  );
};
