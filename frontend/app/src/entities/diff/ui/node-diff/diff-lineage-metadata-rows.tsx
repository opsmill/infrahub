import { useContext } from "react";
import { useParams } from "react-router";

import { Row } from "@/shared/components/container";
import { classNames } from "@/shared/utils/common";

import type {
  DiffLineageMetadataChange,
  LineageMetadataProperty,
} from "@/entities/diff/domain/model/diff-lineage-metadata";
import type { DiffStatus } from "@/entities/diff/domain/model/diff-node";
import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import { ConflictPicker, ShowConflictPickerContext } from "@/entities/diff/ui/node-diff/conflict";
import {
  buildLineageMetadataColumn,
  buildLineageMetadataColumns,
} from "@/entities/diff/ui/node-diff/diff-lineage-metadata-columns";
import { DiffLineageMetadataListColumn } from "@/entities/diff/ui/node-diff/diff-lineage-metadata-list-column";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

const LIST_TITLES: Record<LineageMetadataProperty, string> = {
  owners: "owners",
  sources: "sources",
  target_sources: "sources given to object",
  target_owners: "owners given to object",
};

export function hasLineageMetadataConflict(metadata: DiffLineageMetadataChange[]) {
  return metadata.some((change) => !!change.conflict);
}

interface DiffLineageMetadataRowsProps {
  metadata: DiffLineageMetadataChange[];
  status: DiffStatus;
  className?: string;
}

export function DiffLineageMetadataRows({
  metadata,
  status,
  className,
}: DiffLineageMetadataRowsProps) {
  return metadata.map((change) => (
    <DiffLineageMetadataChangeRow
      key={change.propertyPath || change.lineageMetadataProperty}
      change={change}
      status={status}
      className={className}
    />
  ));
}

interface DiffLineageMetadataChangeRowProps {
  change: DiffLineageMetadataChange;
  status: DiffStatus;
  className?: string;
}

function DiffLineageMetadataChangeRow({
  change,
  status,
  className,
}: DiffLineageMetadataChangeRowProps) {
  const { "*": branchName } = useParams();
  const { lineageMetadataProperty, conflict, attributePath, propertyPath } = change;
  const showPicker = useContext(ShowConflictPickerContext);
  const columns = buildLineageMetadataColumns(change);
  return (
    <DiffRow
      status={status}
      iconClassName="left-4"
      hasConflicts={!!conflict}
      title={
        <Row className={classNames("justify-between pr-2 pl-4", className)}>
          <Row className="py-3">
            {LIST_TITLES[lineageMetadataProperty]}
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
      left={status === "ADDED" ? null : <DiffLineageMetadataListColumn column={columns.previous} />}
      right={status === "REMOVED" ? null : <DiffLineageMetadataListColumn column={columns.next} />}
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
              <DiffLineageMetadataListColumn
                column={buildLineageMetadataColumn(lineageMetadataProperty, conflict.base)}
              />
            </Row>
          </div>

          {showPicker && <ConflictPicker conflict={conflict} />}
        </div>
      )}
    </DiffRow>
  );
}

interface DiffLineageMetadataGroupRowProps extends DiffLineageMetadataRowsProps {
  title: string;
}

export function DiffLineageMetadataGroupRow({
  title,
  metadata,
  status,
}: DiffLineageMetadataGroupRowProps) {
  const hasConflicts = hasLineageMetadataConflict(metadata);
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
        <DiffLineageMetadataRows metadata={metadata} status={status} />
      </div>
    </DiffRow>
  );
}
