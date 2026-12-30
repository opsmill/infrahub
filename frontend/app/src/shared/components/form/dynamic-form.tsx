import { Button } from "@infrahub/ui";
import type React from "react";
import type { FieldValues } from "react-hook-form";

import {
  BULK_LINEAGE_METADATA_FIELD,
  OBJECT_LINEAGE_METADATA_FIELD,
  TARGET_LINEAGE_METADATA_FIELD,
} from "@/shared/components/form/constants";
import BooleanField from "@/shared/components/form/fields/boolean.field";
import ColorField from "@/shared/components/form/fields/color.field";
import DatetimeField from "@/shared/components/form/fields/datetime.field";
import DropdownField from "@/shared/components/form/fields/dropdown.field";
import EnumField from "@/shared/components/form/fields/enum.field";
import InputField from "@/shared/components/form/fields/input.field";
import JsonField from "@/shared/components/form/fields/json.field";
import ListField from "@/shared/components/form/fields/list.field";
import { NodeKindField } from "@/shared/components/form/fields/node-kind.field";
import NumberField from "@/shared/components/form/fields/number.field";
import PasswordInputField from "@/shared/components/form/fields/password-input.field";
import RelationshipField from "@/shared/components/form/fields/relationships/relationship.field";
import RelationshipHierarchicalField from "@/shared/components/form/fields/relationships/relationship-hierarchical.field";
import RelationshipManyField from "@/shared/components/form/fields/relationships/relationship-many.field";
import { SelectField } from "@/shared/components/form/fields/select.field";
import TextareaField from "@/shared/components/form/fields/textarea.field";
import { FormFieldLabelEndProvider } from "@/shared/components/form/form-field-label-end";
import {
  type MetadataDisabledReasonOf,
  MetadataDisabledReasonProvider,
  useMetadataDisabledReason,
} from "@/shared/components/form/metadata-disabled-reason";
import type {
  DynamicFieldProps,
  FormBulkLineageMetadata,
  FormFieldValue,
  FormLineageMetadataChange,
  FormLineageMetadataValue,
} from "@/shared/components/form/type";
import {
  Form,
  FormActions,
  type FormProps,
  type FormRef,
  FormSubmit,
  type FormSubmitContext,
} from "@/shared/components/ui/form";
import { classNames, warnUnexpectedType } from "@/shared/utils/common";

import { BulkFieldMetadataEditor } from "@/entities/nodes/object/ui/metadata/bulk-metadata-editor";
import { FieldMetadataEditor } from "@/entities/nodes/object/ui/metadata/field-metadata-editor";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import { isHierarchicalSchema } from "@/entities/schema/domain/rules/is-hierarchical-schema";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

export interface DynamicFormSubmitContext extends FormSubmitContext {
  objectLineageMetadata?: FormLineageMetadataChange;
  targetLineageMetadata?: FormLineageMetadataChange;
  bulkLineageMetadata?: FormBulkLineageMetadata;
}

export interface DynamicFormLineageMetadata {
  initialObjectLineageMetadata: FormLineageMetadataValue;
  initialTargetLineageMetadata?: FormLineageMetadataValue;
}

export type FormLineageMetadataConfig =
  | { mode: "single"; initialValues: DynamicFormLineageMetadata }
  | { mode: "bulk"; initialValues: FormBulkLineageMetadata };

export interface DynamicFormHeader {
  content: React.ReactNode;
  fields?: Array<DynamicFieldProps>;
}

export interface DynamicFormProps extends Omit<FormProps, "onSubmit"> {
  metadata?: FormLineageMetadataConfig;
  metadataDisabledReason?: MetadataDisabledReasonOf;
  header?: DynamicFormHeader;
  fields: Array<DynamicFieldProps>;
  footer?: React.ReactNode;
  submitLabel?: string;
  onSubmit?: (
    submittedValues: Record<string, FormFieldValue>,
    context: DynamicFormSubmitContext
  ) => void;
  ref?: React.Ref<FormRef>;
}

const DynamicForm = ({
  fields,
  onCancel,
  submitLabel,
  metadata,
  metadataDisabledReason,
  header,
  footer,
  onSubmit,
  ref,
  ...props
}: DynamicFormProps) => {
  const fieldDefaultValues = [...(header?.fields ?? []), ...fields].reduce<FieldValues>(
    (acc, field) => ({ ...acc, [field.name]: field.defaultValue }),
    {}
  );
  const formDefaultValues: FieldValues = {
    ...(metadata && lineageMetadataDefaultValues(metadata)),
    ...fieldDefaultValues,
  };

  return (
    <Form
      ref={ref}
      {...props}
      className={classNames(metadata && "space-y-8", props.className)}
      onCancel={onCancel}
      defaultValues={formDefaultValues}
      onSubmit={(values, { initialValues }) => {
        const {
          [OBJECT_LINEAGE_METADATA_FIELD]: submittedObjectLineageMetadata,
          [TARGET_LINEAGE_METADATA_FIELD]: submittedTargetLineageMetadata,
          [BULK_LINEAGE_METADATA_FIELD]: submittedBulkLineageMetadata,
          ...submittedValues
        } = values;
        const {
          [OBJECT_LINEAGE_METADATA_FIELD]: initialObjectLineageMetadata,
          [TARGET_LINEAGE_METADATA_FIELD]: initialTargetLineageMetadata,
          [BULK_LINEAGE_METADATA_FIELD]: _initialBulkLineageMetadata,
          ...initialFieldValues
        } = initialValues ?? {};
        return onSubmit?.(submittedValues, {
          initialValues: initialFieldValues,
          ...(initialObjectLineageMetadata &&
            submittedObjectLineageMetadata && {
              objectLineageMetadata: {
                initial: initialObjectLineageMetadata,
                submitted: submittedObjectLineageMetadata,
              },
            }),
          ...(initialTargetLineageMetadata &&
            submittedTargetLineageMetadata && {
              targetLineageMetadata: {
                initial: initialTargetLineageMetadata,
                submitted: submittedTargetLineageMetadata,
              },
            }),
          ...(submittedBulkLineageMetadata && {
            bulkLineageMetadata: submittedBulkLineageMetadata,
          }),
        });
      }}
    >
      <FormFieldLabelEndProvider end={null}>
        <MetadataDisabledReasonProvider reasonOf={metadataDisabledReason}>
          {header?.content}
          {fields.map((field) => (
            <DynamicFormField
              key={`${field.type}_${field.name}`}
              field={field}
              isBulkUpdate={metadata?.mode === "bulk"}
            />
          ))}
        </MetadataDisabledReasonProvider>
      </FormFieldLabelEndProvider>

      {footer}

      <FormActions>
        {onCancel && (
          <Button variant="outline" onPress={onCancel}>
            Cancel
          </Button>
        )}

        <FormSubmit>{submitLabel ?? "Save"}</FormSubmit>
      </FormActions>
    </Form>
  );
};

function lineageMetadataDefaultValues(metadata: FormLineageMetadataConfig): FieldValues {
  switch (metadata.mode) {
    case "single": {
      const { initialObjectLineageMetadata, initialTargetLineageMetadata } = metadata.initialValues;
      return {
        [OBJECT_LINEAGE_METADATA_FIELD]: initialObjectLineageMetadata,
        ...(initialTargetLineageMetadata && {
          [TARGET_LINEAGE_METADATA_FIELD]: initialTargetLineageMetadata,
        }),
      };
    }
    case "bulk":
      return { [BULK_LINEAGE_METADATA_FIELD]: metadata.initialValues };
  }
}

interface DynamicFormFieldProps {
  field: DynamicFieldProps;
  isBulkUpdate: boolean;
}

function DynamicFormField({ field, isBulkUpdate }: DynamicFormFieldProps) {
  const disabledReason = useMetadataDisabledReason();
  const { lineageMetadataSettings, metadataField, ...fieldProps } = field;

  if (!lineageMetadataSettings || !metadataField || field.disabled) {
    return <DynamicField {...fieldProps} />;
  }

  if (isBulkUpdate) {
    return (
      <BulkFieldMetadataEditor
        fieldName={metadataField.name}
        fieldLabel={metadataField.label}
        lineageMetadataSettings={lineageMetadataSettings}
      >
        <DynamicField {...fieldProps} />
      </BulkFieldMetadataEditor>
    );
  }

  return (
    <FieldMetadataEditor
      fieldName={metadataField.name}
      fieldLabel={metadataField.label}
      lineageMetadataSettings={lineageMetadataSettings}
      disabledReason={disabledReason}
    >
      <DynamicField {...fieldProps} />
    </FieldMetadataEditor>
  );
}

export const DynamicField = (props: DynamicFieldProps) => {
  switch (props.type) {
    case ATTRIBUTE_KIND.DATETIME: {
      const { type, ...otherProps } = props;
      return <DatetimeField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.COLOR: {
      const { type, ...otherProps } = props;
      return <ColorField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.BOOLEAN:
    case ATTRIBUTE_KIND.CHECKBOX: {
      const { type, ...otherProps } = props;
      return <BooleanField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.DROPDOWN: {
      const { type, ...otherProps } = props;
      return <DropdownField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.JSON: {
      const { type, ...otherProps } = props;
      return <JsonField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.LIST: {
      const { type, ...otherProps } = props;
      return <ListField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.BANDWIDTH:
    case ATTRIBUTE_KIND.NUMBER: {
      const { type, ...otherProps } = props;
      return <NumberField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.PASSWORD:
    case ATTRIBUTE_KIND.HASHED_PASSWORD: {
      const { type, ...otherProps } = props;
      return <PasswordInputField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.ANY:
    case ATTRIBUTE_KIND.EMAIL:
    case ATTRIBUTE_KIND.FILE:
    case ATTRIBUTE_KIND.ID:
    case ATTRIBUTE_KIND.IP_HOST:
    case ATTRIBUTE_KIND.IP_NETWORK:
    case ATTRIBUTE_KIND.IP_ADDRESS:
    case ATTRIBUTE_KIND.MAC_ADDRESS:
    case ATTRIBUTE_KIND.TEXT:
    case ATTRIBUTE_KIND.URL: {
      const { type, ...otherProps } = props;
      return <InputField {...otherProps} />;
    }
    case ATTRIBUTE_KIND.TEXTAREA: {
      const { type, ...otherProps } = props;
      return <TextareaField {...otherProps} />;
    }
    case "enum": {
      const { type, ...otherProps } = props;
      return <EnumField {...otherProps} />;
    }
    case "select": {
      const { type, ...otherProps } = props;
      return <SelectField {...otherProps} />;
    }
    case "relationship-add":
    case "relationship-remove":
    case "relationship": {
      const { schema: peerSchema } = getSchema(props.relationship.peer);

      if (peerSchema && isHierarchicalSchema(peerSchema)) {
        return <RelationshipHierarchicalField {...props} />;
      }

      if (props.relationship.cardinality === "many") {
        return <RelationshipManyField {...props} />;
      }

      return <RelationshipField {...props} />;
    }
    case ATTRIBUTE_KIND.NODE_KIND: {
      return <NodeKindField {...props} />;
    }
    default: {
      warnUnexpectedType(props);
      return null;
    }
  }
};

export default DynamicForm;
