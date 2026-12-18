import { useLocation, useParams } from "react-router";

import { classNames } from "@/shared/utils/common";

import type { MetadataListType } from "@/entities/diff/domain/model/metadata-list";
import {
  branchListItems,
  hasSameItems,
  metadataListEnd,
} from "@/entities/diff/domain/rules/metadata-list";
import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import { Conflict } from "@/entities/diff/ui/node-diff/conflict";
import { MetadataListValue } from "@/entities/diff/ui/node-diff/metadata-list-value";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import type { DiffProperty, DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

export interface DiffMetadataList {
  list: MetadataListType;
  property: DiffProperty;
}

const LIST_TITLES: Record<MetadataListType, string> = {
  owners: "owners",
  sources: "sources",
  given_owners: "owners given to object",
};

interface DiffMetadataListRowProps extends DiffMetadataList {
  /** The status of the object, which leaves out the end of a list that an added or removed object does not have. */
  status: DiffStatus;
  className?: string;
}

export function DiffMetadataListRow({
  list,
  property,
  status,
  className,
}: DiffMetadataListRowProps) {
  const { "*": branchName } = useParams();
  const { pathname } = useLocation();
  const { conflict } = property;

  return (
    <DiffRow
      status={status}
      iconClassName="left-4"
      hasConflicts={!!conflict}
      title={
        <div className={classNames("flex items-center justify-between pr-2 pl-4", className)}>
          <div className="flex items-center gap-2 py-3">
            {LIST_TITLES[list]}
            {conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </div>

          {!branchName && property.path_identifier && (
            <DiffThread path={property.path_identifier} />
          )}
        </div>
      }
      left={
        status === "ADDED" ? null : (
          <MetadataListValue
            list={list}
            end={metadataListEnd({
              value: property.previous_value,
              label: property.previous_label,
            })}
          />
        )
      }
      right={status === "REMOVED" ? null : <BranchListValue list={list} property={property} />}
      leftClassName="font-normal"
      rightClassName="font-normal"
    >
      {conflict && (
        <div className="divide-y border-t">
          <div className="grid grid-cols-3 pl-8 text-xs">
            <div className="py-3 pl-4 text-foreground-muted">
              Also changed on the default branch
            </div>
            <div className="col-span-2 flex items-center p-2">
              <MetadataListValue
                list={list}
                end={metadataListEnd({
                  value: conflict.base_branch_value,
                  label: conflict.base_branch_label,
                })}
              />
            </div>
          </div>

          {pathname.includes("/proposed-changes") && (
            <Conflict id={conflict.uuid} selectedBranch={conflict.selected_branch} />
          )}
        </div>
      )}
    </DiffRow>
  );
}

const SAME_ITEMS_TEXTS: Record<MetadataListType, string> = {
  owners: "Same owners, no longer copied from the template",
  sources: "Same sources, no longer copied from the template",
  given_owners: "Same owners, no longer copied from the template",
};

function BranchListValue({ list, property }: DiffMetadataList) {
  const previous = metadataListEnd({
    value: property.previous_value,
    label: property.previous_label,
  });
  const next = metadataListEnd({ value: property.new_value, label: property.new_label });

  if (hasSameItems(previous, next)) return <span>{SAME_ITEMS_TEXTS[list]}</span>;

  if (previous.state === "items" && next.state === "items") {
    const changedItems = branchListItems({ previous: previous.items, next: next.items });
    return <MetadataListValue list={list} end={next} changedItems={changedItems} />;
  }

  return <MetadataListValue list={list} end={next} />;
}

interface DiffMetadataListsRowProps {
  title: string;
  lists: DiffMetadataList[];
  status: DiffStatus;
}

/** A row that groups changed lists, for the object itself or for a field that has no other change. */
export function DiffMetadataListsRow({ title, lists, status }: DiffMetadataListsRowProps) {
  const hasConflicts = lists.some(({ property }) => !!property.conflict);

  return (
    <DiffRow
      status={status}
      hasConflicts={hasConflicts}
      title={
        <div className="flex items-center gap-2 py-3 pr-2 font-semibold">
          {title}
          {hasConflicts && <BadgeConflict>Conflict</BadgeConflict>}
        </div>
      }
    >
      <div className="divide-y border-t">
        {lists.map((metadataList) => (
          <DiffMetadataListRow key={metadataList.list} {...metadataList} status={status} />
        ))}
      </div>
    </DiffRow>
  );
}
