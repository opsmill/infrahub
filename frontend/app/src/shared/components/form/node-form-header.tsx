import { Col, Row } from "@/shared/components/container";
import {
  BULK_OBJECT_METADATA_FIELD,
  BULK_TARGET_METADATA_FIELD,
  OBJECT_METADATA_FIELD,
  TARGET_METADATA_FIELD,
} from "@/shared/components/form/constants";
import { DynamicField } from "@/shared/components/form/dynamic-form";
import { useMetadataDisabledReason } from "@/shared/components/form/metadata-disabled-reason";
import type { DynamicFieldProps, FormObjectMetadata } from "@/shared/components/form/type";

import { BulkObjectMetadataSettings } from "@/entities/nodes/object/ui/metadata/bulk-metadata-settings";
import { ObjectMetadataSettings } from "@/entities/nodes/object/ui/metadata/object-metadata-settings";
import {
  PROFILE_NAME_ATTRIBUTE,
  PROFILE_PRIORITY_ATTRIBUTE,
  TEMPLATE_NAME_ATTRIBUTE,
} from "@/entities/schema/domain/model/profile-template-attributes";

const PRIORITY_LABEL = "Priority";

interface NodeFormHeaderProps {
  ownFields: Array<DynamicFieldProps>;
  objectMetadata: FormObjectMetadata;
  targetMetadata: FormObjectMetadata | undefined;
  isBulkUpdate: boolean;
}

export function NodeFormHeader({
  ownFields,
  objectMetadata,
  targetMetadata,
  isBulkUpdate,
}: NodeFormHeaderProps) {
  if (!targetMetadata) {
    return (
      <ObjectMetadataRow part="object" metadata={objectMetadata} isBulkUpdate={isBulkUpdate} />
    );
  }

  return (
    <ProfileOrTemplateHeader
      ownFields={ownFields}
      objectMetadata={objectMetadata}
      targetMetadata={targetMetadata}
      isBulkUpdate={isBulkUpdate}
    />
  );
}

interface ProfileOrTemplateHeaderProps {
  ownFields: Array<DynamicFieldProps>;
  objectMetadata: FormObjectMetadata;
  targetMetadata: FormObjectMetadata;
  isBulkUpdate: boolean;
}

function ProfileOrTemplateHeader({
  ownFields,
  objectMetadata,
  targetMetadata,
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
        <ObjectMetadataRow part="object" metadata={objectMetadata} isBulkUpdate={isBulkUpdate} />
      </Col>
      <ObjectMetadataRow part="target" metadata={targetMetadata} isBulkUpdate={isBulkUpdate} />
    </>
  );
}

type ObjectMetadataPart = "object" | "target";

const METADATA_ROW_TEST_IDS: Record<ObjectMetadataPart, string> = {
  object: "object-metadata",
  target: "target-metadata",
};

interface ObjectMetadataRowProps {
  part: ObjectMetadataPart;
  metadata: FormObjectMetadata;
  isBulkUpdate: boolean;
}

function ObjectMetadataRow({ part, metadata, isBulkUpdate }: ObjectMetadataRowProps) {
  const disabledReason = useMetadataDisabledReason();

  if (isBulkUpdate) {
    return (
      <BulkObjectMetadataSettings
        name={part === "object" ? BULK_OBJECT_METADATA_FIELD : BULK_TARGET_METADATA_FIELD}
        testId={METADATA_ROW_TEST_IDS[part]}
        label={metadata.label}
        metadataChoices={metadata.metadataChoices}
      />
    );
  }

  return (
    <ObjectMetadataSettings
      name={part === "object" ? OBJECT_METADATA_FIELD : TARGET_METADATA_FIELD}
      testId={METADATA_ROW_TEST_IDS[part]}
      label={metadata.label}
      ownership={metadata.ownership}
      metadataChoices={metadata.metadataChoices}
      disabledReason={disabledReason}
    />
  );
}
