import { useAtomValue } from "jotai";
import React from "react";
import { useFormContext, useWatch } from "react-hook-form";

import DropdownField from "@/shared/components/form/fields/dropdown.field";
import { isRequired } from "@/shared/components/form/utils/validation";

import { OBJECT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import { namespacesAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import {
  APPLIES_TO_DESCRIPTION,
  APPLIES_TO_OPTIONS,
  actionOptions,
  CHANGE_OWNERS_HINT,
  ChoiceListField,
  type Edition,
  useChangeOwnersLock,
} from "./shared";

export const required = { required: true, validate: { required: isRequired } };
const userValue = (value: string) => ({ source: { type: "user" as const }, value });
const ALL = "*";

export const DECISION_OPTIONS = [
  {
    value: 1,
    label: "Deny everywhere",
    description: "Refused on every branch, unless a more specific permission allows it.",
  },
  { value: 2, label: "Allow on default branch", description: "Only on the default branch." },
  {
    value: 4,
    label: "Allow on other branches",
    description: "On every branch except the default branch.",
  },
  {
    value: 6,
    label: "Allow in all branches",
    description: "On the default branch and every other branch.",
  },
];

export function NamespaceThenKind() {
  const namespaces = useAtomValue(namespacesAtom);
  const nodes = useAtomValue(nodeSchemasAtom);
  const form = useFormContext();
  const namespace = useWatch({ name: "namespace" })?.value as string | undefined;
  const name = useWatch({ name: "name" })?.value as string | undefined;

  const kinds = nodes.filter(
    (node) => !namespace || namespace === ALL || node.namespace === namespace
  );

  React.useEffect(() => {
    const kindNamespace = nodes.find((node) => node.name === name)?.namespace;
    if (kindNamespace && (!namespace || namespace === ALL)) {
      form.setValue("namespace", userValue(kindNamespace));
    }
  }, [name]);

  return (
    <>
      <DropdownField
        name="namespace"
        label="Namespace"
        items={[
          { value: ALL, label: "All namespaces" },
          ...namespaces.map((ns) => ({ value: ns.name, label: ns.name })),
        ]}
        rules={required}
      />
      <DropdownField
        key={namespace}
        name="name"
        label="Kind"
        items={[
          {
            value: ALL,
            label: !namespace || namespace === ALL ? "All kinds" : `All kinds in ${namespace}`,
          },
          ...kinds.map((node) => ({
            value: node.name,
            label: node.label ?? node.name,
            badge: node.namespace,
          })),
        ]}
        rules={required}
      />
    </>
  );
}

export function AppliesToChoices() {
  const isChangeOwners = useChangeOwnersLock();

  return (
    <ChoiceListField
      name="applies_to"
      label="Applies to"
      description={APPLIES_TO_DESCRIPTION}
      options={APPLIES_TO_OPTIONS}
      isOptionDisabled={(value) => isChangeOwners && value !== "owned"}
      hint={isChangeOwners ? CHANGE_OWNERS_HINT : undefined}
    />
  );
}

export function ActionField({ edition }: { edition: Edition }) {
  return (
    <DropdownField name="action" label="Action" items={actionOptions(edition)} rules={required} />
  );
}

export function DecisionChoices() {
  const { schema } = useSchema(OBJECT_PERMISSION_OBJECT);
  return (
    <ChoiceListField
      name="decision"
      label="Decision"
      description={
        schema?.attributes?.find((attribute) => attribute.name === "decision")?.description ??
        undefined
      }
      options={DECISION_OPTIONS}
    />
  );
}
