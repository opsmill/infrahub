import { useContext } from "react";
import { useParams } from "react-router";

import { Row } from "@/shared/components/container";
import { classNames } from "@/shared/utils/common";

import type {
  MetadataListChange,
  MetadataListKind,
} from "@/entities/diff/domain/model/diff-metadata";
import type { DiffStatus } from "@/entities/diff/domain/model/diff-node";
import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import { ConflictPicker, ShowConflictPickerContext } from "@/entities/diff/ui/node-diff/conflict";
import {
  buildMetadataColumn,
  buildMetadataColumns,
} from "@/entities/diff/ui/node-diff/metadata-columns";
import { MetadataListColumn } from "@/entities/diff/ui/node-diff/metadata-list-column";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

const LIST_TITLES: Record<MetadataListKind, string> = {
  owners: "owners",
  sources: "sources",
  target_sources: "sources given to object",
  target_owners: "owners given to object",
};

export function hasMetadataConflict(metadata: MetadataListChange[]) {
  return metadata.some((change) => !!change.conflict);
}

interface MetadataRowsProps {
  metadata: MetadataListChange[];
  status: DiffStatus;
  className?: string;
}

export function MetadataRows({ metadata, status, className }: MetadataRowsProps) {
  return metadata.map((change) => (
    <MetadataListRow
      key={change.propertyPath || change.kind}
      change={change}
      status={status}
      className={className}
    />
  ));
}

interface MetadataListRowProps {
  change: MetadataListChange;
  status: DiffStatus;
  className?: string;
}

function MetadataListRow({ change, status, className }: MetadataListRowProps) {
  const { "*": branchName } = useParams();
  const { kind, conflict, attributePath, propertyPath } = change;
  const showPicker = useContext(ShowConflictPickerContext);
  const columns = buildMetadataColumns(change);
  return (
    <DiffRow
      status={status}
      iconClassName="left-4"
      hasConflicts={!!conflict}
      title={
        <Row className={classNames("justify-between pr-2 pl-4", className)}>
          <Row className="py-3">
            {LIST_TITLES[kind]}
            {conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </Row>

          {!branchName && (
            <Row>
              {/* Keep existing field discussions readable while new comments go on the property. */}
              {attributePath && attributePath !== propertyPath && (
                <DiffThread path={attributePath} existingOnly />
              )}
              {propertyPath && <DiffThread path={propertyPath} />}
            </Row>
          )}
        </Row>
      }
      left={status === "ADDED" ? null : <MetadataListColumn column={columns.previous} />}
      right={status === "REMOVED" ? null : <MetadataListColumn column={columns.next} />}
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
              <MetadataListColumn column={buildMetadataColumn(kind, conflict.base)} />
            </Row>
          </div>

          {showPicker && <ConflictPicker conflict={conflict} />}
        </div>
      )}
    </DiffRow>
  );
}

interface MetadataGroupRowProps extends MetadataRowsProps {
  title: string;
}

export function MetadataGroupRow({ title, metadata, status }: MetadataGroupRowProps) {
  const hasConflicts = hasMetadataConflict(metadata);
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
        <MetadataRows metadata={metadata} status={status} />
      </div>
    </DiffRow>
  );
}
