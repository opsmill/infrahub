import { Col, Row } from "@/shared/components/container";
import { OBJECT_METADATA_FIELD, TARGET_METADATA_FIELD } from "@/shared/components/form/constants";
import { DynamicField } from "@/shared/components/form/dynamic-form";
import { useMetadataDisabledReason } from "@/shared/components/form/metadata-disabled-reason";
import type { DynamicFieldProps, FormObjectMetadata } from "@/shared/components/form/type";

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
}

export function NodeFormHeader({ ownFields, objectMetadata, targetMetadata }: NodeFormHeaderProps) {
  if (!targetMetadata) {
    return (
      <ObjectMetadataRow
        name={OBJECT_METADATA_FIELD}
        testId="object-metadata"
        metadata={objectMetadata}
      />
    );
  }

  return (
    <ProfileOrTemplateHeader
      ownFields={ownFields}
      objectMetadata={objectMetadata}
      targetMetadata={targetMetadata}
    />
  );
}

interface ProfileOrTemplateHeaderProps {
  ownFields: Array<DynamicFieldProps>;
  objectMetadata: FormObjectMetadata;
  targetMetadata: FormObjectMetadata;
}

function ProfileOrTemplateHeader({
  ownFields,
  objectMetadata,
  targetMetadata,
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
          name={OBJECT_METADATA_FIELD}
          testId="object-metadata"
          metadata={objectMetadata}
        />
      </Col>
      <ObjectMetadataRow
        name={TARGET_METADATA_FIELD}
        testId="target-metadata"
        metadata={targetMetadata}
      />
    </>
  );
}

interface ObjectMetadataRowProps {
  name: string;
  testId: string;
  metadata: FormObjectMetadata;
}

function ObjectMetadataRow({ name, testId, metadata }: ObjectMetadataRowProps) {
  const disabledReason = useMetadataDisabledReason();

  return (
    <ObjectMetadataSettings
      name={name}
      testId={testId}
      label={metadata.label}
      ownership={metadata.ownership}
      metadataChoices={metadata.metadataChoices}
      disabledReason={disabledReason}
    />
  );
}
