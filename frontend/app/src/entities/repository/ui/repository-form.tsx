import { Button, Card, CardContent, type CardProps } from "@infrahub/ui";

import { DynamicField } from "@/shared/components/form/dynamic-form";
import RelationshipField from "@/shared/components/form/fields/relationships/relationship.field";
import type { NodeFormProps } from "@/shared/components/form/node-form";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { getCreateObjectPayload } from "@/shared/components/form/utils/mutations/object-payload";
import { Form, FormActions, FormSubmit } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";

const RepositoryForm = ({
  onSuccess,
  schema,
  currentObject,
  onSubmit,
  onCancel,
  ...props
}: NodeFormProps) => {
  const { currentBranch } = useCurrentBranch();
  const { parentSchema, parentData } = useCurrentFormContext();
  const createObject = useCreateObjectMutation();

  const fields = getFormFieldsFromSchema({
    isDefaultBranch: !!currentBranch.is_default,
    initialObject: currentObject,
    schema,
    parentSchema,
    parentData,
    ...props,
  });

  const gitUrlFieldProps = fields.find(({ name }) => name === "location");

  const nameFieldProps = fields.find(({ name }) => name === "name");
  const descriptionFieldProps = fields.find(({ name }) => name === "description");

  // 1 of those 2 fields will be choosen depending on the read only or regular repository
  const refFieldProps = fields.find(({ name }) => name === "ref");
  const defaultBranchFieldProps = fields.find(({ name }) => name === "default_branch");

  const tagsFieldProps = fields.find(({ name }) => name === "tags");

  const initialValues = Object.fromEntries(
    fields.map(({ name, defaultValue }) => [name, defaultValue])
  );

  return (
    <Form
      className="bg-background p-2"
      onSubmit={async (submittedValues) => {
        if (onSubmit) return onSubmit({ submittedValues, initialValues });

        await createObject.mutateAsync(
          {
            objectKind: schema.kind as string,
            data: getCreateObjectPayload({
              objectSchema: schema,
              initialValues,
              submittedValues,
              objectTemplateId: props.objectTemplate?.id,
            }),
          },
          {
            onSuccess,
          }
        );
      }}
    >
      <FormGroup>
        {gitUrlFieldProps && (
          <DynamicField
            {...gitUrlFieldProps}
            label="Repository location"
            placeholder="https://github.com/organization/project.git"
          />
        )}

        <RelationshipField
          name="credential"
          type="relationship"
          label="Authentication"
          placeholder="Select your credential"
          relationship={
            { peer: "CorePasswordCredential", name: "credential", cardinality: "one" } as any
          }
        />
      </FormGroup>

      <FormGroup>
        {nameFieldProps && <DynamicField {...nameFieldProps} placeholder="example-name" />}
        {descriptionFieldProps && (
          <DynamicField {...descriptionFieldProps} placeholder="Add your description here..." />
        )}
      </FormGroup>

      <FormGroup>
        {refFieldProps && <DynamicField {...refFieldProps} />}
        {defaultBranchFieldProps && <DynamicField {...defaultBranchFieldProps} />}
      </FormGroup>

      {tagsFieldProps && (
        <FormGroup>
          <DynamicField {...tagsFieldProps} />
        </FormGroup>
      )}

      <FormActions>
        {onCancel && (
          <Button variant="outline" onPress={onCancel}>
            Cancel
          </Button>
        )}

        <FormSubmit>Save</FormSubmit>
      </FormActions>
    </Form>
  );
};

const FormGroup = ({ className, ...props }: CardProps) => {
  return (
    <Card className={classNames("shadow-xs", className)}>
      <CardContent className="space-y-4">{props.children}</CardContent>
    </Card>
  );
};

export default RepositoryForm;
