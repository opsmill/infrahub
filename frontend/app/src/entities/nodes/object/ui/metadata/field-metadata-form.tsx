import { Button } from "@infrahub/ui";
import React from "react";
import { useForm } from "react-hook-form";
import { toast } from "react-toastify";

import { Row } from "@/shared/components/container";
import type { FormMetadataValue, FormOwnersValue } from "@/shared/components/form/type";
import {
  getFieldsFromSchema,
  getUpdateObjectPayload,
} from "@/shared/components/form/utils/mutations/object-payload";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormField, FormSubmit } from "@/shared/components/ui/form";

import type {
  NodeAttributeWithMetadata,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import type {
  DataLineage,
  MetadataNodes,
  Ownership,
  OwnershipOrigin,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { LineageTagSelect } from "@/entities/nodes/object/ui/metadata/lineage-tag-select";
import {
  MetadataList,
  MetadataRow,
  MetadataRowInput,
} from "@/entities/nodes/object/ui/metadata/metadata-list";
import { NodeKindIcon } from "@/entities/nodes/object/ui/metadata/metadata-node-link";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import {
  READONLY_REPOSITORY_KIND,
  REPOSITORY_KIND,
} from "@/entities/repository/domain/model/repository";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

// The form does not edit the value, so the same empty value on both sides keeps it out of the payload.
const UNCHANGED_VALUE = { source: null, value: null };

const OWNER_CHOICES: Array<{ id: "not-set" | "no-owner"; label: string }> = [
  { id: "not-set", label: "Inherited owners" },
  { id: "no-owner", label: "No owner" },
];

const NO_NODES = { nodes: [], deletedIds: [] };

const KINDS_REFUSED_AS_OWNERS = [REPOSITORY_KIND, READONLY_REPOSITORY_KIND];

interface FieldMetadataFormProps {
  objectKind: string;
  objectId: string;
  fieldName: string;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata;
  onCancel: () => void;
  onSuccess: () => void;
}

export function FieldMetadataForm({
  objectKind,
  objectId,
  fieldName,
  fieldData,
  onCancel,
  onSuccess,
}: FieldMetadataFormProps) {
  const { mutateAsync: updateObject } = useUpdateObjectMutation({
    onSuccess: () => {
      toast(<Alert type={ALERT_TYPES.SUCCESS} message="Metadata updated" />);
      onSuccess();
    },
  });

  const { schema } = useSchema(objectKind, { throwIfNotFound: true });
  const [initialValues] = React.useState(() => getFieldMetadataFormDefaultValues(fieldData));
  const form = useForm<FormMetadataValue>({ defaultValues: initialValues });
  const serverError = form.formState.errors.root?.server?.message;

  const onSubmit = async (metadata: FormMetadataValue) => {
    const payload = getUpdateObjectPayload({
      fields: getFieldsFromSchema({
        schema,
        defaultValues: { [fieldName]: { ...UNCHANGED_VALUE, metadata: initialValues } },
      }),
      formData: { [fieldName]: { ...UNCHANGED_VALUE, metadata } },
    });

    await updateObject({
      objectKind,
      data: { id: objectId, ...payload },
      processErrorMessage: (message) => form.setError("root.server", { type: "server", message }),
    });
  };

  return (
    <Form
      form={form}
      onSubmit={onSubmit}
      onCancel={onCancel}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        onCancel();
      }}
      className="space-y-0"
    >
      <MetadataList>
        <MetadataRow label="Owners">
          <MetadataRowInput>
            <FormField
              name="owners"
              render={({ field }) => (
                <OwnersInput
                  value={field.value}
                  onChange={field.onChange}
                  currentOwnership={fieldData.ownership}
                  autoFocus
                />
              )}
            />
          </MetadataRowInput>
        </MetadataRow>
        <MetadataRow label="Sources">
          <MetadataRowInput>
            <FormField
              name="sources"
              render={({ field }) => <SourcesInput value={field.value} onChange={field.onChange} />}
            />
          </MetadataRowInput>
        </MetadataRow>
      </MetadataList>

      {serverError && (
        <p role="alert" className="border-border-strong border-t p-2 text-danger text-xs">
          {serverError}
        </p>
      )}

      <Row className="justify-end gap-2 border-border-strong border-t p-2">
        <Button variant="outline" size="xs" onPress={onCancel}>
          Cancel
        </Button>
        <FormSubmit size="xs" isDisabled={!form.formState.isDirty}>
          Save
        </FormSubmit>
      </Row>
    </Form>
  );
}

interface OwnersInputProps {
  value: FormOwnersValue;
  onChange: (value: FormOwnersValue) => void;
  currentOwnership: Ownership | null;
  autoFocus?: boolean;
}

function OwnersInput({ value, onChange, currentOwnership, autoFocus }: OwnersInputProps) {
  return (
    <LineageTagSelect
      label="Owners"
      peer="LineageOwner"
      itemName="owner"
      excludeKinds={KINDS_REFUSED_AS_OWNERS}
      value={value.status === "has-owners" ? value.owners : NO_NODES}
      // An emptied list falls back to the inherited owners, the same as picking that choice.
      onChange={(nodes) =>
        onChange(
          nodes.nodes.length + nodes.deletedIds.length > 0
            ? { status: "has-owners", owners: nodes }
            : { status: "not-set" }
        )
      }
      choices={{
        items: OWNER_CHOICES,
        selected: value.status === "has-owners" ? null : value.status,
        onSelect: (status) => onChange({ status }),
      }}
      placeholder={<OwnersStatus owners={value} ownership={currentOwnership} />}
      autoFocus={autoFocus}
    />
  );
}

interface SourcesInputProps {
  value: MetadataNodes;
  onChange: (value: MetadataNodes) => void;
}

function SourcesInput({ value, onChange }: SourcesInputProps) {
  return (
    <LineageTagSelect
      label="Sources"
      peer="LineageSource"
      itemName="source"
      value={value}
      onChange={onChange}
      placeholder={<span className="text-foreground-muted">No source</span>}
    />
  );
}

interface OwnersStatusProps {
  owners: FormOwnersValue;
  ownership: Ownership | null;
}

function OwnersStatus({ owners, ownership }: OwnersStatusProps) {
  if (owners.status === "no-owner") return "No owner";

  if (!ownership || ownership.status === "not-set" || ownership.origin.from === "self") {
    return "Inherited owners";
  }

  return (
    <span className="flex flex-col items-end gap-1">
      <span>Inherited owners</span>
      <span className="text-foreground-muted">
        <InheritedFrom origin={ownership.origin} />
      </span>
      {ownership.status === "has-owners" ? (
        <span className="flex flex-wrap justify-end gap-x-3 gap-y-1 text-foreground-muted">
          {ownership.owners.nodes.map((node) => (
            <span key={node.id} className="inline-flex items-center gap-1.5">
              <NodeKindIcon node={node} />
              {getNodeLabel(node)}
            </span>
          ))}
        </span>
      ) : (
        <span className="text-foreground-muted">No owner</span>
      )}
    </span>
  );
}

function InheritedFrom({ origin }: { origin: OwnershipOrigin }) {
  switch (origin.from) {
    case "self":
      return null;
    case "object":
      return "From the object";
    default:
      if (!origin.node) return `From a deleted ${origin.from}`;
      if (origin.from === "parent") return `From parent ${getNodeLabel(origin.node)}`;
      return `From ${getNodeLabel(origin.node)}`;
  }
}

function getFieldMetadataFormDefaultValues({ ownership, sources }: DataLineage): FormMetadataValue {
  return { owners: getDefaultOwnersValue(ownership), sources };
}

// Owners the field inherits are not its own, so the form starts from not set and saving does not copy them onto it.
function getDefaultOwnersValue(ownership: Ownership | null): FormOwnersValue {
  if (!ownership || ownership.status === "not-set" || ownership.origin.from !== "self") {
    return { status: "not-set" };
  }

  if (ownership.status === "no-owner") return { status: "no-owner" };

  return { status: "has-owners", owners: ownership.owners };
}
