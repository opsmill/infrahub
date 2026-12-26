import { useContext } from "react";
import { useParams } from "react-router";

import { Row } from "@/shared/components/container";
import { BadgeConflict, DiffRow } from "@/shared/components/display/diff";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import type { DiffProperty, DiffStatus } from "@/entities/diff/domain/model/diff-node";
import { ConflictPicker, ShowConflictPickerContext } from "@/entities/diff/ui/node-diff/conflict";
import { formatPropertyName, formatValue } from "@/entities/diff/ui/node-diff/utils";

import { DiffThread } from "./thread";

interface DiffNodePropertyProps {
  className?: string;
  property: DiffProperty;
  status: DiffStatus;
}

export const getPreviousValue = (property: Pick<DiffProperty, "previous_value" | "conflict">) => {
  const previousValue = formatValue(property.previous_value);
  if (previousValue === null) return null;

  if (!property.conflict) {
    return previousValue;
  }

  const conflictValue = formatValue(
    property.conflict.base_branch_label || property.conflict.base_branch_value
  );
  return (
    <Row>
      {previousValue}
      <Icon icon="mdi:chevron-right" />
      <Badge variant="yellow" className="font-medium">
        {conflictValue}
      </Badge>
    </Row>
  );
};

export const getNewValue = (property: Pick<DiffProperty, "new_value" | "conflict">) => {
  const newValue = formatValue(property.new_value);
  if (newValue === null) return null;

  if (!property.conflict) {
    return newValue;
  }

  const conflictValue = formatValue(
    property.conflict.diff_branch_label || property.conflict.diff_branch_value
  );
  return (
    <Badge variant="yellow" className="font-medium">
      {conflictValue}
    </Badge>
  );
};

export function DiffNodeProperty({ status, property, className }: DiffNodePropertyProps) {
  const { "*": branchName } = useParams();
  const showPicker = useContext(ShowConflictPickerContext);

  return (
    <DiffRow
      status={status}
      iconClassName="left-4"
      hasConflicts={!!property.conflict}
      title={
        <Row className={classNames("justify-between pr-2 pl-4", className)}>
          <Row className="py-3">
            {formatPropertyName(property.property_type)}
            {property.conflict && <BadgeConflict>Conflict</BadgeConflict>}
          </Row>

          {!branchName && property.path_identifier && (
            <DiffThread path={property.path_identifier} />
          )}
        </Row>
      }
      left={getPreviousValue(property)}
      leftClassName="font-normal"
      rightClassName="font-normal"
      right={getNewValue(property)}
    >
      {showPicker && property.conflict && <ConflictPicker conflict={property.conflict} />}
    </DiffRow>
  );
}
