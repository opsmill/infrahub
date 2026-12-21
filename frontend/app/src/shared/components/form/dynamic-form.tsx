import { Button } from "@infrahub/ui";
import type React from "react";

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
import { FormSectionPanel } from "@/shared/components/form/form-section-panel";
import type { DynamicFieldProps, FormFieldValue } from "@/shared/components/form/type";
import {
  Form,
  FormActions,
  type FormProps,
  type FormRef,
  FormSubmit,
} from "@/shared/components/ui/form";
import { warnUnexpectedType } from "@/shared/utils/common";

import { groupFieldsBySection } from "@/entities/nodes/object/domain/rules/group-fields-by-section";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { SectionSchema } from "@/entities/schema/domain/model/schema";
import { DETAILS_SECTION_NAME } from "@/entities/schema/domain/model/section";
import { isHierarchicalSchema } from "@/entities/schema/domain/rules/is-hierarchical-schema";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

export interface DynamicFormProps extends Omit<FormProps, "onSubmit"> {
  isBulkUpdate?: boolean;
  fields: Array<DynamicFieldProps>;
  sections?: SectionSchema[];
  /** Content shown at the top of a section panel, keyed by section name; a form without panels shows none. */
  leadingContentBySection?: Partial<Record<string, React.ReactNode>>;
  submitLabel?: string;
  onSubmit?: (data: Record<string, FormFieldValue>) => void;
  ref?: React.Ref<FormRef>;
}

const DynamicForm = ({
  fields,
  sections,
  leadingContentBySection,
  onCancel,
  submitLabel,
  isBulkUpdate,
  ref,
  ...props
}: DynamicFormProps) => {
  const formDefaultValues = fields.reduce(
    (acc, field) => ({ ...acc, [field.name]: field.defaultValue }),
    {}
  );

  return (
    <Form ref={ref} {...props} onCancel={onCancel} defaultValues={formDefaultValues}>
      <DynamicFields
        fields={fields}
        sections={sections}
        leadingContentBySection={leadingContentBySection}
      />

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

function getFieldSectionName(field: DynamicFieldProps) {
  return "relationship" in field ? field.relationship.section : field.attribute?.section;
}

function DynamicFieldList({ fields }: { fields: Array<DynamicFieldProps> }) {
  return fields.map((field) => <DynamicField key={`${field.type}_${field.name}`} {...field} />);
}

export function DynamicFields({
  fields,
  sections,
  leadingContentBySection,
}: Pick<DynamicFormProps, "fields" | "sections" | "leadingContentBySection">) {
  const groups = groupFieldsBySection(sections, fields, getFieldSectionName);

  if (groups.every(({ section }) => section.name === DETAILS_SECTION_NAME)) {
    return <DynamicFieldList fields={fields} />;
  }

  return (
    <div className="flex flex-col gap-3">
      {groups.map(({ section, items }) => (
        <FormSectionPanel
          key={section.name}
          label={section.label}
          description={section.description}
        >
          {leadingContentBySection?.[section.name]}
          <DynamicFieldList fields={items} />
        </FormSectionPanel>
      ))}
    </div>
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
