import { useLocation, useParams } from "react-router";

import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import { Conflict } from "@/entities/diff/ui/node-diff/conflict";
import {
  type DiffMetadataList,
  DiffMetadataListRow,
} from "@/entities/diff/ui/node-diff/metadata-list-row";
import {
  attributeListsOf,
  isMetadataListProperty,
} from "@/entities/diff/ui/node-diff/metadata-lists";
import { DiffNodeProperty } from "@/entities/diff/ui/node-diff/node-property";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import type { DiffAttribute, DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

type DiffNodeAttributeProps = {
  attribute: DiffAttribute;
  status: DiffStatus;
  previousValue?: string;
  newValue?: string;
  /** The lists that the diff sends as fields of their own, such as the owners given to this field. */
  metadataLists?: DiffMetadataList[];
};

export const DiffNodeAttribute = ({
  attribute,
  previousValue,
  newValue,
  status,
  metadataLists = [],
}: DiffNodeAttributeProps) => {
  const { "*": branchName } = useParams();
  const { pathname } = useLocation();

  const lists = [...attributeListsOf(attribute), ...metadataLists];
  const otherProperties = attribute.properties.filter(
    (property) => !isMetadataListProperty(property)
  );
  const hasConflicts =
    attribute.contains_conflict || metadataLists.some(({ property }) => !!property.conflict);

  return (
    <DiffRow
      status={status}
      hasConflicts={hasConflicts}
      title={
        <div className="flex items-center justify-between pr-2">
          <div className="flex items-center gap-2 py-3 font-semibold">
            {attribute.name}
            {attribute.conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </div>

          {!branchName && attribute.path_identifier && (
            <DiffThread path={attribute.path_identifier} />
          )}
        </div>
      }
      left={previousValue}
      right={newValue}
    >
      <div className="divide-y border-t">
        {attribute.conflict && pathname.includes("/proposed-changes") && (
          <Conflict
            id={attribute.conflict.uuid}
            selectedBranch={attribute.conflict.selected_branch}
          />
        )}

        {otherProperties.map((property, index: number) => (
          <DiffNodeProperty key={index} property={property} status={status} />
        ))}

        {lists.map((metadataList) => (
          <DiffMetadataListRow key={metadataList.list} {...metadataList} status={status} />
        ))}
      </div>
    </DiffRow>
  );
};
