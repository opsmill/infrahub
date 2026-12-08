import { Autocomplete, Button, ListBox, ListBoxItem, Popover, PopoverTrigger } from "@infrahub/ui";
import { useQuery } from "@tanstack/react-query";
import { ChevronDownIcon } from "lucide-react";
import React from "react";
import {
  Button as AriaButton,
  Header,
  ListBoxSection,
  type Selection,
} from "react-aria-components";
import { type FieldValues, useForm } from "react-hook-form";

import { graphqlClient } from "@/shared/api/graphql/client";
import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { DynamicField } from "@/shared/components/form/dynamic-form";
import type { DynamicFieldProps } from "@/shared/components/form/type";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { FormField, FormSubmit } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export const PROFILE_KIND = "ProfileInfraDevice";
export const TEMPLATE_KIND = "TemplateInfraDevice";
/** The profile's or template's own settings; every other field is a value it gives to the devices. */
const OWN_SETTINGS = ["profile_name", "profile_priority", "template_name"];

/** The kind the form creates: the device profile, the device template or a plain device. */
export const FormKindContext = React.createContext(PROFILE_KIND);

/** True when the form creates the object itself rather than a profile or template that gives values to objects. */
export const useIsObjectForm = () => {
  const kind = React.use(FormKindContext);
  return kind !== PROFILE_KIND && kind !== TEMPLATE_KIND;
};

////////////////////////////////////////////////////////////////////////////////////////////////////
// Model

export type LineageKind = "owners" | "sources";
export type LineageState = "inherit" | "none" | "own";
export type LineageNode = { id: string; label: string; kind: string };
export type LineageValue = { state: LineageState; nodes: LineageNode[] };

export const INHERIT: LineageValue = { state: "inherit", nodes: [] };

export type StateOption = { id: Exclude<LineageState, "own">; label: string };

export const FIELD_STATES: Record<LineageKind, StateOption[]> = {
  owners: [
    { id: "inherit", label: "Same owner as object" },
    { id: "none", label: "No owner" },
  ],
  sources: [
    { id: "inherit", label: "Same source as object" },
    { id: "none", label: "No source" },
  ],
};

export const DEVICE_STATES: Record<LineageKind, StateOption[]> = {
  owners: [
    { id: "inherit", label: "Same owner as object" },
    { id: "none", label: "No owner" },
  ],
  sources: [
    { id: "inherit", label: "Same source as object" },
    { id: "none", label: "No source" },
  ],
};

/** A plain object has nothing above it to take owners or sources from, so leaving them empty means none. */
export const OBJECT_STATES: Record<LineageKind, StateOption[]> = {
  owners: [{ id: "inherit", label: "No owner" }],
  sources: [{ id: "inherit", label: "No source" }],
};

/** The form starts empty: the person creating the profile sets every value. */
export const useProfileOwnershipForm = () => useForm<FieldValues>();

export function useProfileFields() {
  const { schema } = useSchema(React.use(FormKindContext));
  const auth = useAuth();
  const { currentBranch } = useCurrentBranch();

  const fields = schema
    ? getFormFieldsFromSchema({ schema, auth, isDefaultBranch: !!currentBranch.is_default })
    : [];

  return {
    schema,
    settings: fields.filter((field) => OWN_SETTINGS.includes(field.name)),
    values: fields.filter((field) => !OWN_SETTINGS.includes(field.name)),
  };
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Live owners and sources

const KIND_GROUPS: Record<LineageKind, Array<{ title: string; kinds: string[] }>> = {
  owners: [
    { title: "Account groups", kinds: ["CoreAccountGroup"] },
    { title: "Accounts", kinds: ["CoreAccount"] },
  ],
  sources: [
    { title: "Account groups", kinds: ["CoreAccountGroup"] },
    { title: "Accounts", kinds: ["CoreAccount"] },
    { title: "Repositories", kinds: ["CoreRepository", "CoreReadOnlyRepository"] },
    { title: "Resource pools", kinds: ["CoreIPAddressPool", "CoreIPPrefixPool", "CoreNumberPool"] },
  ],
};

const ALL_KINDS = KIND_GROUPS.sources.flatMap((group) => group.kinds);

type LineageQueryResult = Record<
  string,
  { edges: Array<{ node: { id: string; display_label: string; __typename: string } }> }
>;

function useLineageNodes(kind: LineageKind) {
  const { currentBranch } = useCurrentBranch();
  const { data } = useQuery({
    queryKey: ["proto-form-advanced-settings", currentBranch.name],
    queryFn: async () => {
      const selections = ALL_KINDS.map(
        (k) => `${k} { edges { node { id display_label __typename } } }`
      ).join(" ");
      const result = await graphqlClient.query<LineageQueryResult>({
        query: `query { ${selections} }`,
        context: { branch: currentBranch.name },
      });
      return result.data;
    },
  });

  return KIND_GROUPS[kind]
    .map((group) => ({
      title: group.title,
      nodes: group.kinds.flatMap((k) =>
        (data?.[k]?.edges ?? []).map(({ node }) => ({
          id: node.id,
          label: node.display_label,
          kind: node.__typename,
        }))
      ),
    }))
    .filter((group) => group.nodes.length > 0);
}

export function KindIcon({ kind, className }: { kind: string; className?: string }) {
  const icon = getSchema(kind).schema?.icon;
  if (!icon) return null;
  return <Icon icon={icon} className={classNames("shrink-0 text-foreground-muted", className)} />;
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Picker

interface LineagePickerProps {
  kind: LineageKind;
  value: LineageValue;
  onChange: (value: LineageValue) => void;
  stateOptions: StateOption[];
  /** The trigger: any react-aria pressable. */
  children: React.ReactNode;
  placement?: "bottom start" | "bottom end";
}

/** One list for the state and the peers: picking a peer switches to own owners, picking a state clears them. */
export function LineagePicker({
  kind,
  value,
  onChange,
  stateOptions,
  children,
  placement = "bottom start",
}: LineagePickerProps) {
  const groups = useLineageNodes(kind);
  const nodesById = Object.fromEntries(
    groups.flatMap((group) => group.nodes).map((node) => [node.id, node])
  );
  const selectedKeys =
    value.state === "own"
      ? value.nodes.map((node) => node.id)
      : stateOptions.length
        ? [value.state]
        : [];

  const handleChange = (keys: Selection) => {
    if (keys === "all") return;
    const next = [...keys].map(String);
    const added = next.find((key) => !selectedKeys.includes(key));
    if (added === "inherit" || added === "none") {
      onChange({ state: added, nodes: [] });
      return;
    }
    const nodes = next
      .filter((key) => key !== "inherit" && key !== "none")
      .map((key) => nodesById[key] ?? value.nodes.find((node) => node.id === key))
      .filter((node): node is LineageNode => !!node);
    if (nodes.length) onChange({ state: "own", nodes });
    else onChange(stateOptions.length ? INHERIT : { state: "own", nodes: [] });
  };

  return (
    <PopoverTrigger>
      {children}
      <Popover placement={placement} className="w-72">
        <Autocomplete>
          <ListBox
            aria-label={`Pick ${kind}`}
            selectionMode="multiple"
            escapeKeyBehavior="none"
            selectedKeys={selectedKeys}
            onSelectionChange={handleChange}
            emptyMessage={`No ${kind} match`}
            className="max-h-80"
          >
            {stateOptions.length > 0 && (
              <ListBoxSection className="mb-1 border-border border-b pb-1">
                {stateOptions.map((option) => (
                  <ListBoxItem key={option.id} id={option.id} textValue={option.label}>
                    {option.label}
                  </ListBoxItem>
                ))}
              </ListBoxSection>
            )}
            {groups.map((group) => (
              <ListBoxSection key={group.title}>
                <Header className="px-2 pt-2 pb-1 font-medium text-foreground-muted text-xs">
                  {group.title}
                </Header>
                {group.nodes.map((node) => (
                  <ListBoxItem key={node.id} id={node.id} textValue={node.label}>
                    <KindIcon kind={node.kind} />
                    <span className="min-w-0 flex-1 break-words">{node.label}</span>
                  </ListBoxItem>
                ))}
              </ListBoxSection>
            ))}
          </ListBox>
        </Autocomplete>
      </Popover>
    </PopoverTrigger>
  );
}

/** What a trigger shows: the state's words, or every peer; names wrap and are never cut. */
export function LineageValueText({
  value,
  stateOptions,
  placeholder,
}: {
  value: LineageValue;
  stateOptions: StateOption[];
  placeholder: string;
}) {
  if (value.state !== "own" || value.nodes.length === 0) {
    const option = stateOptions.find((o) => o.id === value.state);
    return (
      <span className={value.state === "none" ? "text-foreground" : "text-foreground-muted"}>
        {option?.label ?? placeholder}
      </span>
    );
  }

  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-foreground">
      {value.nodes.map((node) => (
        <span key={node.id} className="inline-flex items-center gap-1">
          <KindIcon kind={node.kind} />
          {node.label}
        </span>
      ))}
    </span>
  );
}

/** Reads and writes one owners or sources value of the form. */
export function LineageController({
  name,
  defaultValue = INHERIT,
  children,
}: {
  name: string;
  defaultValue?: LineageValue;
  children: (value: LineageValue, onChange: (value: LineageValue) => void) => React.ReactNode;
}) {
  return (
    <FormField
      name={name}
      defaultValue={defaultValue}
      shouldUnregister={false}
      render={({ field }) => <>{children(field.value ?? defaultValue, field.onChange)}</>}
    />
  );
}

export const fieldMetaName = (fieldName: string, kind: LineageKind) => `meta.${fieldName}.${kind}`;

const LABEL: Record<LineageKind, string> = { owners: "Owners", sources: "Sources" };

/** A small row: a short label, then every name; it opens the picker. */
export function QuietRow({
  name,
  kind,
  label,
  ariaLabel,
  stateOptions,
  labelClassName = "w-14",
  spacing = "-mx-1 px-1",
}: {
  name: string;
  kind: LineageKind;
  label: string;
  ariaLabel: string;
  stateOptions: StateOption[];
  labelClassName?: string;
  /** Margin and padding: by default the label lines up with the text above and the hover background sticks out 4px. */
  spacing?: string;
}) {
  return (
    <LineageController name={name}>
      {(value, onChange) => (
        <LineagePicker kind={kind} value={value} onChange={onChange} stateOptions={stateOptions}>
          <AriaButton
            aria-label={ariaLabel}
            className={classNames(
              "flex cursor-pointer items-start gap-2 rounded-md py-1 text-left text-xs outline-hidden transition-colors duration-150 ease-out data-hovered:bg-border data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
              spacing
            )}
          >
            <span className={classNames("shrink-0 text-foreground-muted", labelClassName)}>
              {label}
            </span>
            <span className="min-w-0 flex-1">
              <LineageValueText
                value={value}
                stateOptions={stateOptions}
                placeholder={stateOptions[0]?.label ?? ""}
              />
            </span>
            <ChevronDownIcon
              aria-hidden="true"
              className="mt-px size-3.5 shrink-0 text-foreground-muted"
            />
          </AriaButton>
        </LineagePicker>
      )}
    </LineageController>
  );
}

/** The owners or sources a profile gives to one field of its devices. */
export function QuietPicker({
  field,
  kind,
  spacing,
}: {
  field: DynamicFieldProps;
  kind: LineageKind;
  spacing?: string;
}) {
  return (
    <QuietRow
      name={fieldMetaName(field.name, kind)}
      kind={kind}
      label={LABEL[kind]}
      ariaLabel={`${field.label} ${kind}`}
      stateOptions={FIELD_STATES[kind]}
      spacing={spacing}
    />
  );
}

/** Name and priority on one row, inputs aligned at the bottom whatever each label holds. */
export function ProfileSettingsRow({ settings }: { settings: DynamicFieldProps[] }) {
  const name = settings.find(
    (field) => field.name === "profile_name" || field.name === "template_name"
  );
  const priority = settings.find((field) => field.name === "profile_priority");

  return (
    <div className="flex items-end gap-3">
      <div className="min-w-0 flex-1">{name && <DynamicField {...name} />}</div>
      {priority && (
        <div className="w-28 shrink-0">
          <DynamicField {...priority} label="Priority" />
        </div>
      )}
    </div>
  );
}

export function FormButtons({ onCancel }: { onCancel: () => void }) {
  return (
    <Row className="justify-end">
      <Button variant="outline" onPress={onCancel}>
        Cancel
      </Button>
      <FormSubmit>Save</FormSubmit>
    </Row>
  );
}

export interface VariantProps {
  onCancel: () => void;
  onSaved: (values: FieldValues) => void;
}
