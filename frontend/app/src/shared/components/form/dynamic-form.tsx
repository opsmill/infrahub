import { Button } from "@infrahub/ui";
import type React from "react";
import { type FieldValues, useWatch } from "react-hook-form";

import { OBJECT_METADATA_FIELD } from "@/shared/components/form/constants";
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
import type {
  DynamicFieldProps,
  FormFieldValue,
  FormMetadataValue,
  FormObjectMetadata,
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

import { FieldMetadataSettings } from "@/entities/nodes/object/ui/metadata/field-metadata-settings";
import { ObjectMetadataSettings } from "@/entities/nodes/object/ui/metadata/object-metadata-settings";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import { isHierarchicalSchema } from "@/entities/schema/domain/rules/is-hierarchical-schema";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

export interface DynamicFormSubmitContext extends FormSubmitContext {
  initialObjectMetadata?: FormMetadataValue;
  submittedObjectMetadata?: FormMetadataValue;
}

export interface DynamicFormProps extends Omit<FormProps, "onSubmit"> {
  isBulkUpdate?: boolean;
  hasMetadata?: boolean;
  objectMetadata?: FormObjectMetadata;
  metadataDisabledReason?: (values: Record<string, FormFieldValue>) => string | undefined;
  fields: Array<DynamicFieldProps>;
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
  isBulkUpdate,
  hasMetadata = false,
  objectMetadata,
  metadataDisabledReason,
  onSubmit,
  ref,
  ...props
}: DynamicFormProps) => {
  const fieldDefaultValues = fields.reduce<FieldValues>(
    (acc, field) => ({ ...acc, [field.name]: field.defaultValue }),
    {}
  );
  const formDefaultValues: FieldValues = objectMetadata
    ? { [OBJECT_METADATA_FIELD]: objectMetadata.startingValue, ...fieldDefaultValues }
    : fieldDefaultValues;

  return (
    <Form
      ref={ref}
      {...props}
      className={classNames(hasMetadata && "space-y-8", props.className)}
      onCancel={onCancel}
      defaultValues={formDefaultValues}
      onSubmit={(values, context) => {
        const { [OBJECT_METADATA_FIELD]: submittedObjectMetadata, ...submittedValues } = values;
        const initialObjectMetadata = context.initialValues?.[OBJECT_METADATA_FIELD];
        return onSubmit?.(submittedValues, {
          ...context,
          initialObjectMetadata,
          submittedObjectMetadata,
        });
      }}
    >
      <FormFieldLabelEndProvider end={null}>
        <DynamicFormFields
          fields={fields}
          hasMetadata={hasMetadata}
          objectMetadata={objectMetadata}
          metadataDisabledReason={metadataDisabledReason}
        />
      </FormFieldLabelEndProvider>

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

interface DynamicFormFieldsProps {
  fields: Array<DynamicFieldProps>;
  hasMetadata: boolean;
  objectMetadata?: FormObjectMetadata;
  metadataDisabledReason?: (values: Record<string, FormFieldValue>) => string | undefined;
}

function DynamicFormFields({
  fields,
  hasMetadata,
  objectMetadata,
  metadataDisabledReason,
}: DynamicFormFieldsProps) {
  const disabledReason = useWatch<
    Record<string, FormFieldValue>,
    Record<string, FormFieldValue>,
    string | undefined
  >({
    compute: (values) => metadataDisabledReason?.(values),
  });

  return (
    <>
      {objectMetadata && (
        <ObjectMetadataSettings
          label={objectMetadata.label}
          ownership={objectMetadata.ownership}
          disabledReason={disabledReason}
        />
      )}
      {fields.map((field) => (
        <DynamicFormField
          key={`${field.type}_${field.name}`}
          field={field}
          hasMetadata={hasMetadata}
          disabledReason={disabledReason}
        />
      ))}
    </>
  );
}

interface DynamicFormFieldProps {
  field: DynamicFieldProps;
  hasMetadata: boolean;
  disabledReason?: string;
}

function DynamicFormField({ field, hasMetadata, disabledReason }: DynamicFormFieldProps) {
  const { ownership = null, ...fieldProps } = field;

  if (!hasMetadata || field.disabled) return <DynamicField {...fieldProps} />;

  return (
    <FieldMetadataSettings
      fieldName={field.name}
      fieldLabel={field.label ?? field.name}
      ownership={ownership}
      disabledReason={disabledReason}
    >
      <DynamicField {...fieldProps} />
    </FieldMetadataSettings>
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
