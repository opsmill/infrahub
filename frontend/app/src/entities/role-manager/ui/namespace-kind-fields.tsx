import { Autocomplete, ListBox, Popover, Select, SelectItem, SelectTrigger } from "@infrahub/ui";
import { useAtomValue } from "jotai";
import { useFormContext, useWatch } from "react-hook-form";
import * as R from "remeda";

import { Col, Row } from "@/shared/components/container";
import { LabelFormField } from "@/shared/components/form/fields/common";
import type { FormAttributeValue } from "@/shared/components/form/type";
import { updateFormFieldValue } from "@/shared/components/form/utils/updateFormFieldValue";
import { isRequired } from "@/shared/components/form/utils/validation";
import { Badge } from "@/shared/components/ui/badge";
import { FormField, FormInput, FormMessage } from "@/shared/components/ui/form";

import { PERMISSION_WILDCARD } from "@/entities/permission/domain/model/permission";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { namespacesAtom } from "@/entities/schema/stores/schema.atom";
import { useAllSchemas } from "@/entities/schema/ui/hooks/use-all-schemas";

const REQUIRED_RULES = { required: true, validate: { required: isRequired } };

export interface NamespaceKindFieldsProps {
  namespaceDefaultValue: FormAttributeValue;
  kindDefaultValue: FormAttributeValue;
}

export function NamespaceKindFields({
  namespaceDefaultValue,
  kindDefaultValue,
}: NamespaceKindFieldsProps) {
  const schemas = useAllSchemas();
  const { getValues, setValue } = useFormContext();

  const hasSelectedKind = (namespace: string) => {
    const { value: name } = getValues("name");
    return (
      namespace === PERMISSION_WILDCARD ||
      name === PERMISSION_WILDCARD ||
      schemas.some((schema) => schema.namespace === namespace && schema.name === name)
    );
  };

  const clearKind = () => {
    setValue(
      "name",
      updateFormFieldValue({
        value: null,
        currentValue: getValues("name"),
        defaultValue: kindDefaultValue,
      }),
      { shouldDirty: true }
    );
  };

  const setNamespace = (namespace: string) => {
    setValue(
      "namespace",
      updateFormFieldValue({
        value: namespace,
        currentValue: getValues("namespace"),
        defaultValue: namespaceDefaultValue,
      }),
      {
        shouldDirty: true,
        shouldValidate: true,
      }
    );
  };

  return (
    <>
      <NamespaceField
        defaultValue={namespaceDefaultValue}
        onNamespacePicked={(namespace) => {
          if (!hasSelectedKind(namespace)) clearKind();
        }}
      />

      <KindField defaultValue={kindDefaultValue} onNamespaceChange={setNamespace} />
    </>
  );
}

interface NamespaceFieldProps {
  defaultValue: FormAttributeValue;
  onNamespacePicked: (namespace: string) => void;
}

function NamespaceField({ defaultValue, onNamespacePicked }: NamespaceFieldProps) {
  const namespaces = useAtomValue(namespacesAtom);
  const items = [
    { id: PERMISSION_WILDCARD, label: "All namespaces" },
    ...namespaces.map(({ name }) => ({ id: name, label: name })),
  ];

  return (
    <FormField
      name="namespace"
      rules={REQUIRED_RULES}
      defaultValue={defaultValue}
      render={({ field }) => {
        const { value: namespace } = field.value;
        const isListed = namespace === null || items.some(({ id }) => id === namespace);

        return (
          <Col>
            <LabelFormField label="Namespace" required />

            <Select
              aria-label="Namespace"
              placeholder=""
              value={namespace}
              onChange={(id) => {
                field.onChange(
                  updateFormFieldValue({
                    value: String(id),
                    currentValue: field.value,
                    defaultValue,
                  })
                );
                onNamespacePicked(String(id));
              }}
            >
              <FormInput>
                <SelectTrigger />
              </FormInput>

              <Popover width="trigger">
                <Autocomplete>
                  <ListBox
                    selectionMode="single"
                    items={isListed ? items : [...items, { id: namespace, label: namespace }]}
                    className="max-h-72"
                    emptyMessage="No results"
                  >
                    {({ label }) => <SelectItem textValue={label}>{label}</SelectItem>}
                  </ListBox>
                </Autocomplete>
              </Popover>
            </Select>

            <FormMessage />
          </Col>
        );
      }}
    />
  );
}

interface KindFieldProps {
  defaultValue: FormAttributeValue;
  onNamespaceChange: (namespace: string) => void;
}

function KindField({ defaultValue, onNamespaceChange }: KindFieldProps) {
  const schemas = useAllSchemas();
  const { value: namespace } = useWatch({ name: "namespace" });
  const hasNamespace = namespace !== null && namespace !== PERMISSION_WILDCARD;

  const items = [
    {
      id: PERMISSION_WILDCARD,
      label: hasNamespace ? `All kinds in ${namespace}` : "All kinds",
      namespace: null,
    },
    ...getKindItems(schemas, namespace),
  ];

  return (
    <FormField
      name="name"
      rules={REQUIRED_RULES}
      defaultValue={defaultValue}
      render={({ field }) => {
        const { value: name } = field.value;
        const isListed = name === null || items.some(({ id }) => id === name);

        return (
          <Col>
            <LabelFormField label="Kind" required />

            <Select
              aria-label="Kind"
              placeholder=""
              value={name}
              onChange={(id) => {
                const schema =
                  namespace === null ? schemas.find(({ kind }) => kind === id) : undefined;
                field.onChange(
                  updateFormFieldValue({
                    value: schema?.name ?? String(id),
                    currentValue: field.value,
                    defaultValue,
                  })
                );
                if (schema) onNamespaceChange(schema.namespace);
              }}
            >
              <FormInput>
                <SelectTrigger />
              </FormInput>

              <Popover width="trigger">
                <Autocomplete>
                  <ListBox
                    selectionMode="single"
                    items={
                      isListed ? items : [...items, { id: name, label: name, namespace: null }]
                    }
                    className="max-h-72"
                    emptyMessage="No results"
                  >
                    {(item) => (
                      <SelectItem textValue={`${item.label} ${item.namespace ?? ""} ${item.id}`}>
                        <Row className="min-w-0 flex-1 justify-between">
                          <span className="truncate">{item.label}</span>
                          {item.namespace && <Badge>{item.namespace}</Badge>}
                        </Row>
                      </SelectItem>
                    )}
                  </ListBox>
                </Autocomplete>
              </Popover>
            </Select>

            <FormMessage />
          </Col>
        );
      }}
    />
  );
}

function getKindItems(schemas: ModelSchema[], namespace: string | null) {
  if (namespace === PERMISSION_WILDCARD) {
    return R.unique(schemas.map(({ name }) => name)).map((name) => ({
      id: name,
      label: name,
      namespace: null,
    }));
  }

  return schemas
    .filter((schema) => namespace === null || schema.namespace === namespace)
    .map((schema) => ({
      // A name is only unique within its namespace.
      id: namespace === null ? schema.kind : schema.name,
      label: schema.label ?? schema.name,
      namespace: schema.namespace,
    }));
}
