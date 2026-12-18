import { useLocation, useParams } from "react-router";

import { Row } from "@/shared/components/container";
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
import type { DiffMetadataList } from "@/entities/diff/ui/node-diff/metadata-lists";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import type { DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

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
            <Row className="col-span-2 p-2">
              <MetadataListValue
                list={list}
                end={metadataListEnd({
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

  if (hasSameItems({ previous, next })) return <span>{SAME_ITEMS_TEXTS[list]}</span>;

  if (previous.state === "items" && next.state === "items") {
    const changedItems = branchListItems({ previous: previous.items, next: next.items });
    return <MetadataListValue list={list} end={next} changedItems={changedItems} />;
  }

  return <MetadataListValue list={list} end={next} />;
}

interface DiffMetadataGroupRowProps {
  title: string;
  lists: DiffMetadataList[];
  status: DiffStatus;
}

export function DiffMetadataGroupRow({ title, lists, status }: DiffMetadataGroupRowProps) {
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
        {lists.map((metadataList) => (
          <DiffMetadataListRow key={metadataList.list} {...metadataList} status={status} />
        ))}
      </div>
    </DiffRow>
  );
}
