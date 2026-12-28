import { Button, LinkButton, Tooltip } from "@infrahub/ui";
import { PencilLineIcon } from "lucide-react";
import { useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { ARTIFACT_DEFINITION_KIND } from "@/entities/artifacts/domain/model/artifact";
import { ArtifactGenerateButton } from "@/entities/artifacts/ui/artifact-generate-button";
import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import { CheckDefinitionRunButton } from "@/entities/checks/ui/check-definition-run-button";
import {
  GENERATOR_DEFINITION_KIND,
  GENERATOR_INSTANCE_KIND,
} from "@/entities/generators/domain/model/generator";
import { GeneratorDefinitionRunButton } from "@/entities/generators/ui/generator-definition-run-button";
import { GeneratorRunButton } from "@/entities/generators/ui/generator-run-button";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { isNodeRelationshipOne } from "@/entities/nodes/object/domain/rules/is-node-relationship-one";
import { ObjectEditSheet } from "@/entities/nodes/object/ui/object-edit/object-edit-sheet";
import type { Permission } from "@/entities/permission/domain/model/permission";
import { getNodeDecision } from "@/entities/permission/domain/rules/get-node-decision";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";

type DetailsButtonsProps = {
  schema: ModelSchema;
  objectDetailsData: NodeObject;
  permission: Permission;
  className?: string;
};

export function DetailsButtons({
  schema,
  objectDetailsData,
  permission,
  className,
}: DetailsButtonsProps) {
  const href = useAppHref();

  const [isEditModalOpen, setIsEditModalOpen] = useState(false);

  const nodeLabel = getNodeLabel(objectDetailsData);
  const { isAllowed: isEditAllowed, message: editTooltipMessage } = getNodeDecision({
    permission,
    action: "update",
  });

  return (
    <>
      <div className={classNames("flex items-center gap-2", className)}>
        {schema.kind === ARTIFACT_DEFINITION_KIND && (
          <ArtifactGenerateButton artifactDefinitionId={objectDetailsData.id} size="sm" />
        )}

        {isOfKind(GENERATOR_DEFINITION_KIND, schema) && (
          <GeneratorDefinitionRunButton
            generatorId={objectDetailsData.id}
            groupId={objectDetailsData.targets.node.id}
            size="sm"
          />
        )}

        {isOfKind(CHECK_DEFINITION_KIND, schema) && (
          <CheckDefinitionRunButton
            checkDefinitionId={objectDetailsData.id}
            checkDefinitionLabel={nodeLabel}
            groupId={
              isNodeRelationshipOne(objectDetailsData.targets)
                ? objectDetailsData.targets.node?.id
                : undefined
            }
            size="sm"
          />
        )}

        {isOfKind(GENERATOR_INSTANCE_KIND, schema) && (
          <GeneratorRunButton
            generatorId={objectDetailsData.definition.node.id}
            targetNodeIds={[objectDetailsData.object.node.id]}
            size="sm"
          />
        )}

        <Tooltip message={editTooltipMessage}>
          <Button
            variant="outline"
            size="sm"
            isDisabledAndFocusable={!isEditAllowed}
            onPress={() => setIsEditModalOpen(true)}
            data-testid="edit-button"
          >
            <PencilLineIcon className="size-3.5" />
            Edit
          </Button>
        </Tooltip>

        <LinkButton
          variant="outline"
          size="sm"
          href={href("/schema", { query: { kind: schema.kind } })}
        >
          <Icon icon="mdi:code-json" />
          Schema
        </LinkButton>
      </div>

      <ObjectEditSheet
        isOpen={isEditModalOpen}
        onOpenChange={setIsEditModalOpen}
        schema={schema}
        objectId={objectDetailsData.id}
        objectLabel={nodeLabel}
        subtitle={schema.description}
      />
    </>
  );
}
