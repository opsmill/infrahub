import { useAtomValue } from "jotai";
import React from "react";
import { useFormContext, useWatch } from "react-hook-form";

import DropdownField from "@/shared/components/form/fields/dropdown.field";
import { isRequired } from "@/shared/components/form/utils/validation";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { OBJECT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import { namespacesAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import {
  APPLIES_TO_DESCRIPTION,
  APPLIES_TO_OPTIONS,
  type AppliesTo,
  actionOptions,
  CHANGE_OWNERS,
  CHANGE_OWNERS_HINT,
  ChoiceListField,
  type Edition,
  useChangeOwnersLock,
} from "./shared";

/** The fields every Sections variant shares; the variants differ only in how they arrange them. */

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

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <fieldset className="flex flex-col gap-4 border-t pt-4 first:border-t-0 first:pt-0">
      <legend className="contents">
        <span className="font-medium text-foreground text-sm">{title}</span>
      </legend>
      {children}
    </fieldset>
  );
}

const ACTION_VERBS: Record<string, string> = {
  any: "do anything to",
  view: "view",
  create: "create",
  update: "update",
  delete: "delete",
  [CHANGE_OWNERS]: "change the owners of",
};

const ACTION_LABELS: Record<string, string> = {
  any: "Any action",
  view: "View",
  create: "Create",
  update: "Update",
  delete: "Delete",
  [CHANGE_OWNERS]: "Change owners",
};

const BRANCHES: Record<number, string> = {
  2: "on the default branch only",
  4: "on every branch except the default branch",
  6: "on every branch",
};

const DECISION_KEYS: Record<number, string> = {
  1: "deny",
  2: "allow_default",
  4: "allow_other",
  6: "allow_all",
};

export const listNames = (names: string[]) =>
  names.length <= 1 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

/** Reads the form once and describes it in words, for summaries, previews and collapsed rows. */
export function usePermissionDescription(edition: Edition) {
  const values = useWatch();
  const nodes = useAtomValue(nodeSchemasAtom);
  const namespace = values.namespace?.value as string | undefined;
  const name = values.name?.value as string | undefined;
  const action = values.action?.value as string | undefined;
  const appliesTo = values.applies_to?.value as AppliesTo | undefined;
  const decision = values.decision?.value ? Number(values.decision.value) : undefined;
  const roles = ((values.roles?.value as NodeCore[] | null) ?? []).map(
    (role) => role.display_label ?? role.id
  );

  const node = nodes.find(
    (n) => n.name === name && (!namespace || namespace === ALL || n.namespace === namespace)
  );
  const kindLabel =
    !name || name === ALL
      ? namespace && namespace !== ALL
        ? `All kinds in ${namespace}`
        : name
          ? "All kinds"
          : undefined
      : (node?.label ?? name);
  const kindPhrase =
    !name || name === ALL
      ? namespace && namespace !== ALL
        ? `${namespace} nodes of any kind`
        : "nodes of any kind"
      : `${node?.label ?? name} nodes`;
  const ownersEnabled = edition === "enterprise";
  const appliesToLabel = ownersEnabled
    ? APPLIES_TO_OPTIONS.find((o) => o.value === appliesTo)?.label
    : undefined;
  const scope =
    ownersEnabled && appliesTo === "owned"
      ? `${kindPhrase} that their groups own`
      : ownersEnabled && appliesTo === "unowned"
        ? `${kindPhrase} that have no owner`
        : `all ${kindPhrase}`;
  const who = roles.length ? `Members of ${listNames(roles)}` : "Members of the selected roles";
  const verb = ACTION_VERBS[action ?? ""] ?? "act on";
  const sentence =
    decision === 1
      ? `${who} cannot ${verb} ${scope}, on any branch.`
      : decision
        ? `${who} can ${verb} ${scope}, ${BRANCHES[decision]}.`
        : `${who} can ${verb} ${scope}.`;

  return {
    sentence,
    roles,
    kindLabel,
    namespace,
    appliesTo,
    appliesToLabel,
    actionLabel: action ? ACTION_LABELS[action] : undefined,
    decision,
    decisionLabel: DECISION_OPTIONS.find((o) => o.value === decision)?.label,
    identifier: [
      "object",
      namespace ?? "?",
      name ?? "?",
      action ?? "?",
      decision ? DECISION_KEYS[decision] : "?",
    ].join(":"),
    isComplete: {
      nodes: !!namespace && !!name,
      action: !!action,
      decision: !!decision,
      roles: roles.length > 0,
    },
  };
}

export function PermissionSummary({ edition }: { edition: Edition }) {
  const { sentence } = usePermissionDescription(edition);

  return (
    <section
      aria-label="What this permission does"
      aria-live="polite"
      className="rounded-lg border border-border bg-stone-50 px-3 py-2.5 text-foreground text-sm dark:bg-white/5"
    >
      {sentence}
    </section>
  );
}
