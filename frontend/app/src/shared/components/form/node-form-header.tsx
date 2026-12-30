import { Col, Row } from "@/shared/components/container";
import {
  BULK_OBJECT_LINEAGE_METADATA_FIELD,
  BULK_TARGET_LINEAGE_METADATA_FIELD,
  OBJECT_LINEAGE_METADATA_FIELD,
  TARGET_LINEAGE_METADATA_FIELD,
} from "@/shared/components/form/constants";
import { DynamicField } from "@/shared/components/form/dynamic-form";
import { useMetadataDisabledReason } from "@/shared/components/form/metadata-disabled-reason";
import type {
  DynamicFieldProps,
  FormLineageMetadataSettings,
  LineageMetadataScope,
} from "@/shared/components/form/type";

import { BulkObjectMetadataEditor } from "@/entities/nodes/object/ui/metadata/bulk-metadata-editor";
import { ObjectMetadataEditor } from "@/entities/nodes/object/ui/metadata/object-metadata-editor";
import { objectMetadataLabel } from "@/entities/nodes/object/ui/metadata/object-metadata-label";
import {
  PROFILE_NAME_ATTRIBUTE,
  PROFILE_PRIORITY_ATTRIBUTE,
  TEMPLATE_NAME_ATTRIBUTE,
} from "@/entities/schema/domain/model/profile-template-attributes";

const PRIORITY_LABEL = "Priority";

interface NodeFormHeaderProps {
  ownFields: Array<DynamicFieldProps>;
  objectLineageMetadataSettings: FormLineageMetadataSettings;
  targetLineageMetadataSettings: FormLineageMetadataSettings | undefined;
  isBulkUpdate: boolean;
}

export function NodeFormHeader({
  ownFields,
  objectLineageMetadataSettings,
  targetLineageMetadataSettings,
  isBulkUpdate,
}: NodeFormHeaderProps) {
  if (!targetLineageMetadataSettings) {
    return (
      <ObjectMetadataRow
        scope="own"
        lineageMetadataSettings={objectLineageMetadataSettings}
        isBulkUpdate={isBulkUpdate}
      />
    );
  }

  return (
    <ProfileOrTemplateHeader
      ownFields={ownFields}
      objectLineageMetadataSettings={objectLineageMetadataSettings}
      targetLineageMetadataSettings={targetLineageMetadataSettings}
      isBulkUpdate={isBulkUpdate}
    />
  );
}

interface ProfileOrTemplateHeaderProps {
  ownFields: Array<DynamicFieldProps>;
  objectLineageMetadataSettings: FormLineageMetadataSettings;
  targetLineageMetadataSettings: FormLineageMetadataSettings;
  isBulkUpdate: boolean;
}

function ProfileOrTemplateHeader({
  ownFields,
  objectLineageMetadataSettings,
  targetLineageMetadataSettings,
  isBulkUpdate,
}: ProfileOrTemplateHeaderProps) {
  const nameField = ownFields.find(({ name }) =>
    [PROFILE_NAME_ATTRIBUTE, TEMPLATE_NAME_ATTRIBUTE].includes(name)
  );
  const priorityField = ownFields.find(({ name }) => name === PROFILE_PRIORITY_ATTRIBUTE);

  return (
    <>
      <Col className="gap-4 rounded-xl border border-border bg-content p-3">
        <Row className="items-end gap-3">
          {nameField && (
            <div className="min-w-0 flex-1">
              <DynamicField {...nameField} />
            </div>
          )}
          {priorityField && (
            <div className="w-28 shrink-0">
              <DynamicField {...priorityField} label={PRIORITY_LABEL} />
            </div>
          )}
        </Row>
        <ObjectMetadataRow
          scope="own"
          lineageMetadataSettings={objectLineageMetadataSettings}
          isBulkUpdate={isBulkUpdate}
        />
      </Col>
      <ObjectMetadataRow
        scope="target"
        lineageMetadataSettings={targetLineageMetadataSettings}
        isBulkUpdate={isBulkUpdate}
      />
    </>
  );
}

const METADATA_ROW_TEST_IDS: Record<LineageMetadataScope, string> = {
  own: "object-metadata",
  target: "target-metadata",
};

interface ObjectMetadataRowProps {
  scope: LineageMetadataScope;
  lineageMetadataSettings: FormLineageMetadataSettings;
  isBulkUpdate: boolean;
}

function ObjectMetadataRow({
  scope,
  lineageMetadataSettings,
  isBulkUpdate,
}: ObjectMetadataRowProps) {
  const disabledReason = useMetadataDisabledReason();

  if (isBulkUpdate) {
    return (
      <BulkObjectMetadataEditor
        name={
          scope === "own" ? BULK_OBJECT_LINEAGE_METADATA_FIELD : BULK_TARGET_LINEAGE_METADATA_FIELD
        }
        testId={METADATA_ROW_TEST_IDS[scope]}
        label={objectMetadataLabel(lineageMetadataSettings)}
        lineageMetadataChoices={lineageMetadataSettings.lineageMetadataChoices}
      />
    );
  }

  return (
    <ObjectMetadataEditor
      name={scope === "own" ? OBJECT_LINEAGE_METADATA_FIELD : TARGET_LINEAGE_METADATA_FIELD}
      testId={METADATA_ROW_TEST_IDS[scope]}
      label={objectMetadataLabel(lineageMetadataSettings)}
      metadataPermissions={lineageMetadataSettings.metadataPermissions}
      ownership={lineageMetadataSettings.ownership}
      lineageMetadataChoices={lineageMetadataSettings.lineageMetadataChoices}
      disabledReason={disabledReason}
    />
  );
}
