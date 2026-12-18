import { useLocation, useParams } from "react-router";

import { Row } from "@/shared/components/container";
import { classNames } from "@/shared/utils/common";

import type { OwnerListType } from "@/entities/diff/domain/model/owner-list";
import { listColumn, listColumns } from "@/entities/diff/domain/rules/owner-list";
import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import type { OwnerList } from "@/entities/diff/ui/node-diff/card-rows";
import { Conflict } from "@/entities/diff/ui/node-diff/conflict";
import { OwnerListColumn } from "@/entities/diff/ui/node-diff/owner-list-column";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import type { DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

const LIST_TITLES: Record<OwnerListType, string> = {
  owners: "owners",
  sources: "sources",
  given_owners: "owners given to object",
};

interface OwnerListRowProps extends OwnerList {
  // The status of the object: an added object has no default branch column, a removed one no branch column.
  status: DiffStatus;
  className?: string;
}

export function OwnerListRow({ list, property, status, className }: OwnerListRowProps) {
  const { "*": branchName } = useParams();
  const { pathname } = useLocation();
  const { conflict } = property;
  const columns = listColumns({
    list,
    previous: { value: property.previous_value, label: property.previous_label },
    next: { value: property.new_value, label: property.new_label },
  });

  return (
    <DiffRow
      status={status}
      iconClassName="left-4"
      hasConflicts={!!conflict}
      title={
        <Row className={classNames("justify-between pr-2 pl-4", className)}>
          <Row className="py-3">
            {LIST_TITLES[list]}
            {conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </Row>

          {!branchName && property.path_identifier && (
            <DiffThread path={property.path_identifier} />
          )}
        </Row>
      }
      left={status === "ADDED" ? null : <OwnerListColumn column={columns.previous} />}
      right={status === "REMOVED" ? null : <OwnerListColumn column={columns.next} />}
      leftClassName="font-normal"
      rightClassName="font-normal"
    >
      {conflict && (
        <div className="divide-y border-t">
          <div className="grid grid-cols-3 pl-8 text-xs">
            <div className="py-3 pl-4 text-foreground-muted">
              Also changed on the default branch
            </div>
            <Row className="col-span-2 p-2">
              <OwnerListColumn
                column={listColumn({
                  list,
                  value: conflict.base_branch_value,
                  label: conflict.base_branch_label,
                })}
              />
            </Row>
          </div>

          {pathname.includes("/proposed-changes") && (
            <Conflict id={conflict.uuid} selectedBranch={conflict.selected_branch} />
          )}
        </div>
      )}
    </DiffRow>
  );
}

interface ObjectMetadataRowProps {
  lists: OwnerList[];
  status: DiffStatus;
}

export function ObjectMetadataRow({ lists, status }: ObjectMetadataRowProps) {
  return <ListGroupRow title="Object metadata" lists={lists} status={status} />;
}

interface FieldListsRowProps {
  title: string;
  lists: OwnerList[];
  status: DiffStatus;
}

// For a field whose only change is its owners or sources.
export function FieldListsRow({ title, lists, status }: FieldListsRowProps) {
  return <ListGroupRow title={title} lists={lists} status={status} />;
}

interface ListGroupRowProps {
  title: string;
  lists: OwnerList[];
  status: DiffStatus;
}

function ListGroupRow({ title, lists, status }: ListGroupRowProps) {
  const hasConflicts = lists.some(({ property }) => !!property.conflict);

  return (
    <DiffRow
      status={status}
      hasConflicts={hasConflicts}
      title={
        <Row className="py-3 pr-2 font-semibold">
          {title}
          {hasConflicts && <BadgeConflict>Conflict</BadgeConflict>}
        </Row>
      }
    >
      <div className="divide-y border-t">
        {lists.map((ownerList) => (
          <OwnerListRow key={ownerList.list} {...ownerList} status={status} />
        ))}
      </div>
    </DiffRow>
  );
}
