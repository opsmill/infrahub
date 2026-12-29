import { Button } from "@infrahub/ui";
import React from "react";

import { Col, Row } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import type { RelationshipNode } from "@/entities/nodes/relationships/domain/model/relationships";
import { RelationshipComboboxList } from "@/entities/nodes/relationships/ui/relationship-combobox-list";

export interface TargetGroupMemberSelectionFormProps {
  groupId: string;
  submitLabel: string;
  onSubmit: (targetNodeIds: string[]) => void;
  onCancel?: () => void;
}

export function TargetGroupMemberSelectionForm({
  groupId,
  submitLabel,
  onSubmit,
  onCancel,
}: TargetGroupMemberSelectionFormProps) {
  const [selectedTargetNodes, setSelectedTargetNodes] = React.useState<RelationshipNode[]>([]);

  const handleRemoveTarget = (nodeId: string) => {
    setSelectedTargetNodes((prev) => prev.filter((node) => node.id !== nodeId));
  };

  const handleSelect = (selectedRelationship: RelationshipNode) => {
    setSelectedTargetNodes((prev) => [...prev, selectedRelationship]);
  };

  const handleSubmit = () => {
    onSubmit(selectedTargetNodes.map((node) => node.id));
  };

  return (
    <Col className="gap-1">
      <Row className="mb-1 justify-between">
        <h3 className="font-medium text-sm">Select target nodes</h3>
        <Button
          variant="ghost"
          size="xs"
          onPress={onCancel}
          className="h-5 p-1 text-subtle-muted text-xs data-hovered:text-subtle"
        >
          Back
        </Button>
      </Row>

      <div className="rounded-sm border p-2">
        {selectedTargetNodes.length > 0 ? (
          <Row className="flex-wrap gap-1">
            {selectedTargetNodes.map((node) => {
              const label = getNodeLabel(node);

              return (
                <Badge key={node.id} className="flex items-center gap-1">
                  {label}
                  <button
                    type="button"
                    onClick={() => handleRemoveTarget(node.id)}
                    className={classNames(
                      focusVisibleStyle,
                      "flex size-3.5 items-center justify-center rounded-full border border-transparent text-xs hover:text-foreground"
                    )}
                    aria-label={`Remove ${label}`}
                  >
                    ×
                  </button>
                </Badge>
              );
            })}
          </Row>
        ) : (
          <span className="text-subtle-muted">No targets selected</span>
        )}
      </div>

      <RelationshipComboboxList
        autoFocus
        className="rounded-sm border"
        peer="CoreNode"
        onSelect={handleSelect}
        enforceFilterQueryOnIdSearch
        filterQuery={{
          member_of_groups__ids: groupId,
        }}
        filterItem={(node) => !selectedTargetNodes.some((v) => v.id === node.id)}
      />

      <Button isDisabled={selectedTargetNodes.length === 0} variant="active" onPress={handleSubmit}>
        {submitLabel}
      </Button>
    </Col>
  );
}
