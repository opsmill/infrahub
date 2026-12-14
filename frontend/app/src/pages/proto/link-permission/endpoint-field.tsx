import { useAtomValue } from "jotai";
import React from "react";
import { useFormContext } from "react-hook-form";

import { Col } from "@/shared/components/container";
import { DEFAULT_FORM_FIELD_VALUE } from "@/shared/components/form/constants";
import { LabelFormField } from "@/shared/components/form/fields/common";
import { PoolBackedField } from "@/shared/components/form/pool-backed-field";
import type {
  DynamicRelationshipFieldProps,
  FormRelationshipValue,
} from "@/shared/components/form/type";
import { updateRelationshipFieldValue } from "@/shared/components/form/utils/updateFormFieldValue";
import { Badge } from "@/shared/components/ui/badge";
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxItem,
  ComboboxList,
  ComboboxTrigger,
} from "@/shared/components/ui/combobox";
import { FormField, FormInput, FormMessage } from "@/shared/components/ui/form";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { resolveSchema } from "@/entities/schema/domain/rules/resolve-schema";
import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { type Peer, pickRefusal, type Scenario } from "./decisions";
import { PeerPicker } from "./peer-picker";

type KindOption = { id: string; display_label: string; badge: string };

function toPeer(fieldData: FormRelationshipValue | undefined): Peer | null {
  const value = fieldData?.value;
  if (!value || Array.isArray(value) || "from_pool" in value) return null;
  return value as Peer;
}

export function EndpointField({
  field: fieldProps,
  scenario,
}: {
  field: DynamicRelationshipFieldProps;
  scenario: Scenario;
}) {
  const { name, label, description, relationship, defaultValue, rules } = fieldProps;
  const form = useFormContext();
  const { currentBranch } = useCurrentBranch();
  const stored = toPeer(defaultValue);
  const refusalOf = (next: Peer | null) =>
    pickRefusal({ scenario, stored, next, isDefaultBranch: !!currentBranch.is_default });

  const kinds = useKindOptions(relationship.peer);
  const [kind, setKind] = React.useState<KindOption | null>(
    () => kinds.find((option) => option.id === stored?.__typename) ?? kinds[0] ?? null
  );

  const validate = (value: FormRelationshipValue) => refusalOf(toPeer(value)) ?? true;

  return (
    <FormField
      name={name}
      rules={{ ...rules, validate }}
      render={({ field, fieldState }) => {
        const fieldData: FormRelationshipValue = field.value ?? DEFAULT_FORM_FIELD_VALUE;

        return (
          <PoolBackedField
            name={name}
            label={label}
            description={description}
            required={!!rules?.required}
            fieldData={fieldData}
            defaultValue={defaultValue}
            valueTabLabel="Object"
            untabbedClassName="rounded-md border border-border p-3"
            onPoolChange={() => {}}
          >
            <KindPicker
              options={kinds}
              selected={kind}
              onChange={(option) => {
                setKind(option);
                form.setValue(name, DEFAULT_FORM_FIELD_VALUE, { shouldDirty: true });
              }}
            />
            <div className="relative flex flex-col space-y-2">
              <LabelFormField
                label={kind?.display_label ?? "Node"}
                description={description}
                variant="small"
              />
              <Col className="gap-2">
                <FormInput>
                  <PeerPicker
                    peer={kind?.id ?? relationship.peer}
                    value={toPeer(fieldData)}
                    onChange={(next) =>
                      field.onChange(updateRelationshipFieldValue(next, defaultValue))
                    }
                    refusalOf={refusalOf}
                    isInvalid={!!fieldState.error}
                  />
                </FormInput>
                <FormMessage />
              </Col>
            </div>
          </PoolBackedField>
        );
      }}
    />
  );
}

function useKindOptions(peer: string): KindOption[] {
  const { schema: peerSchema, isGeneric } = useSchema(peer);
  const schemas = {
    nodeSchemas: useAtomValue(nodeSchemasAtom),
    genericSchemas: useAtomValue(genericSchemasAtom),
    profileSchemas: useAtomValue(profileSchemasAtom),
    templateSchemas: useAtomValue(templateSchemasAtom),
  };

  return (isGeneric ? (peerSchema?.used_by ?? []) : [])
    .map((usedByKind: string) => {
      const { schema } = resolveSchema(usedByKind, schemas);
      if (!schema) return null;
      return {
        id: usedByKind,
        display_label: schema.label || schema.name,
        badge: schema.namespace,
      };
    })
    .filter((option): option is KindOption => option !== null);
}

function KindPicker({
  options,
  selected,
  onChange,
}: {
  options: KindOption[];
  selected: KindOption | null;
  onChange: (option: KindOption | null) => void;
}) {
  const id = React.useId();
  const [open, setOpen] = React.useState(false);

  return (
    <Col>
      <LabelFormField
        label="Kind"
        description="Kind of node to use as relationship"
        variant="small"
        htmlFor={id}
      />
      <Combobox open={open} onOpenChange={setOpen}>
        <ComboboxTrigger id={id}>
          {selected ? (
            <div className="flex w-full justify-between" data-testid="select-value">
              {selected.display_label} <Badge>{selected.badge}</Badge>
            </div>
          ) : (
            <span className="text-subtle-muted">Select a kind</span>
          )}
        </ComboboxTrigger>
        <ComboboxContent>
          <ComboboxList>
            <ComboboxEmpty>No schema found.</ComboboxEmpty>
            {options.map((item) => (
              <ComboboxItem
                key={item.id}
                value={item.id}
                selectedValue={selected?.id}
                onSelect={() => {
                  onChange(item.id === selected?.id ? null : item);
                  setOpen(false);
                }}
              >
                {item.display_label}
                <Badge className="ml-auto">{item.badge}</Badge>
              </ComboboxItem>
            ))}
          </ComboboxList>
        </ComboboxContent>
      </Combobox>
    </Col>
  );
}
