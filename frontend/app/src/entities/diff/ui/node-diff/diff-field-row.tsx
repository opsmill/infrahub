import { useContext } from "react";
import { useParams } from "react-router";

import { Row } from "@/shared/components/container";

import type { DiffStatus } from "@/entities/diff/domain/model/diff-node";
import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import { ConflictPicker, ShowConflictPickerContext } from "@/entities/diff/ui/node-diff/conflict";
import {
  DiffNodeProperty,
  getNewValue,
  getPreviousValue,
} from "@/entities/diff/ui/node-diff/node-property";
import { DiffThread } from "@/entities/diff/ui/node-diff/thread";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";

import type { DiffCardRow } from "./build-diff-card-rows";
import { DiffLineageMetadataRows, hasLineageMetadataConflict } from "./diff-lineage-metadata-rows";

interface DiffFieldRowProps {
  field: Extract<DiffCardRow, { kind: "field" }>;
  status: DiffStatus;
}

export function DiffFieldRow({ field, status }: DiffFieldRowProps) {
  const { "*": branchName } = useParams();
  const { value, metadata, properties, conflict, path } = field;
  const showPicker = useContext(ShowConflictPickerContext);
  const hasConflicts = field.containsConflict || hasLineageMetadataConflict(metadata);
  return (
    <DiffRow
      status={status}
      hasConflicts={hasConflicts}
      title={
        <Row className="justify-between pr-2">
          <Row className="py-3 font-semibold">
            {field.title}
            {conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </Row>

          {!branchName && path && <DiffThread path={path} />}
        </Row>
      }
      left={value && getPreviousValue(value)}
      right={value && getNewValue(value)}
    >
      <div className="divide-y border-t">
        {showPicker && conflict && <ConflictPicker conflict={conflict} />}

        {properties.map((property, index: number) => (
          <DiffNodeProperty key={index} property={property} status={status} />
        ))}

        <DiffLineageMetadataRows metadata={metadata} status={status} />
      </div>
    </DiffRow>
  );
}
