import { useAtomValue } from "jotai";
import { toast } from "react-toastify";

import DynamicForm from "@/shared/components/form/dynamic-form";
import type { DynamicFieldProps, FormFieldValue } from "@/shared/components/form/type";
import { getUpdateObjectPayload } from "@/shared/components/form/utils/mutations/object-payload";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import type { FormSubmitContext } from "@/shared/components/ui/form";

import { listedBranchesState } from "@/entities/branches/ui/stores/listed-branches.atom";
import type { AttributeType } from "@/entities/nodes/getObjectItemDisplayValue";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import { ACCOUNT_GENERIC_OBJECT } from "@/entities/role-manager/domain/model/account";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

export type ProposedChangeEditFormProps = {
  initialData: Record<string, AttributeType>;
  onSuccess?: () => void;
  onCancel?: () => void;
};

export const ProposedChangeEditForm = ({
  initialData,
  onSuccess,
  onCancel,
}: ProposedChangeEditFormProps) => {
  const nodes = useAtomValue(nodeSchemasAtom);
  const branches = useAtomValue(listedBranchesState);
  const updateObject = useUpdateObjectMutation();
  const proposedChangeSchema = nodes.find(({ kind }) => kind === PROPOSED_CHANGE_OBJECT);

  if (!proposedChangeSchema) return null;

  const fields: Array<DynamicFieldProps> = [
    {
      name: "name",
      type: "Text",
      label: "Name",
      defaultValue: { source: { type: "user" }, value: initialData?.name?.value },
      rules: {
        validate: {
          required: ({ value }: FormFieldValue) => {
            return (value !== null && value !== undefined && value !== "") || "Required";
          },
        },
      },
    },
    {
      name: "description",
      type: "TextArea",
      label: "Description",
      defaultValue: { source: { type: "user" }, value: initialData?.description?.value },
    },
    {
      name: "source_branch",
      type: "enum",
      label: "Source Branch",
      defaultValue: { source: { type: "user" }, value: initialData?.source_branch?.value },
      items: branches.map(({ id, name }) => ({ id, name })),
      rules: {
        validate: {
          required: ({ value }: FormFieldValue) => {
            return (value !== null && value !== undefined) || "Required";
          },
        },
      },
      disabled: true,
    },
    {
      name: "destination_branch",
      type: "enum",
      label: "Destination Branch",
      defaultValue: { source: { type: "user" }, value: initialData?.destination_branch?.value },
      items: branches.map(({ id, name }) => ({ id, name })),
      disabled: true,
    },
    {
      name: "reviewers",
      label: "Reviewers",
      type: "relationship",
      relationship: { cardinality: "many", peer: ACCOUNT_GENERIC_OBJECT } as any,
      defaultValue: {
        source: { type: "user" },
        value:
          initialData?.reviewers?.edges
            .map((edge: any) => ({
              id: edge?.node?.id,
              display_label: edge?.node ? getNodeLabel(edge.node) : undefined,
              __typename: edge?.node?.__typename,
            }))
            .filter(Boolean) ?? [],
      },
      options: initialData?.reviewers?.edges.map(({ node }) => ({
        id: node?.id,
        name: node ? getNodeLabel(node) : undefined,
      })),
    },
  ];

  const onSubmit = async (
    submittedValues: Record<string, FormFieldValue>,
    { initialValues }: FormSubmitContext
  ) => {
    const updatedObject = getUpdateObjectPayload({
      objectSchema: proposedChangeSchema,
      initialValues,
      submittedValues,
    });

    if (Object.keys(updatedObject).length) {
      await updateObject.mutateAsync(
        {
          objectKind: proposedChangeSchema?.kind as string,
          data: {
            id: initialData.id,
            ...updatedObject,
          },
        },
        {
          onSuccess: () => {
            toast(
              () => (
                <Alert
                  type={ALERT_TYPES.SUCCESS}
                  message={`${proposedChangeSchema?.name} updated`}
                />
              ),
              {
                toastId: "alert-success-updated",
              }
            );

            if (onSuccess) onSuccess();
          },
          onError: (error) => {
            console.error("Something went wrong while updating the object:", error);
          },
        }
      );
    }
  };

  return <DynamicForm onSubmit={onSubmit} onCancel={onCancel} fields={fields} />;
};
