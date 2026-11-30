import { Button } from "@infrahub/ui";
import React from "react";
import { Radio, RadioGroup } from "react-aria-components";
import { type FieldValues, useForm, useFormContext } from "react-hook-form";

import { Row } from "@/shared/components/container";
import { LabelFormField } from "@/shared/components/form/fields/common";
import RelationshipManyField from "@/shared/components/form/fields/relationships/relationship-many.field";
import type { FormAttributeValue, FormRelationshipValue } from "@/shared/components/form/type";
import { getCurrentFieldValue } from "@/shared/components/form/utils/getFieldDefaultValue";
import { getRelationshipDefaultValue } from "@/shared/components/form/utils/getRelationshipDefaultValue";
import { isRequired } from "@/shared/components/form/utils/validation";
import { FormField, FormMessage, FormSubmit } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { ACCOUNT_ROLE_OBJECT } from "@/entities/role-manager/domain/model/account";

export type Edition = "enterprise" | "community";
export type AppliesTo = "all" | "owned" | "unowned";

export const CHANGE_OWNERS = "change_owners";

export interface VariantProps {
  currentObject?: NodeObject;
  appliesTo: AppliesTo;
  edition: Edition;
  onCancel: () => void;
  onSaved: (values: { appliesTo: AppliesTo }) => void;
}

export const ACTION_OPTIONS = [
  { value: "any", label: "*" },
  { value: "view", label: "View" },
  { value: "create", label: "Create" },
  { value: "update", label: "Update" },
  { value: "delete", label: "Delete" },
  {
    value: CHANGE_OWNERS,
    label: "Change owners",
    description: "Hand a node over to another group, or add a co-owner.",
  },
];

export const actionOptions = (edition: Edition) =>
  edition === "enterprise"
    ? ACTION_OPTIONS
    : ACTION_OPTIONS.filter((o) => o.value !== CHANGE_OWNERS);

export const APPLIES_TO_OPTIONS: Array<{ value: AppliesTo; label: string; description: string }> = [
  {
    value: "all",
    label: "All nodes",
    description: "Every node of the kind, whatever its owners. Existing permissions use this.",
  },
  {
    value: "owned",
    label: "Nodes their groups own",
    description: "Nodes whose owners include the account or one of its account groups.",
  },
  {
    value: "unowned",
    label: "Nodes without owners",
    description: "Nodes that no account or account group owns.",
  },
];

export const APPLIES_TO_DESCRIPTION = "Limit the permission to nodes by their owners.";

export const CHANGE_OWNERS_HINT =
  "Changing owners applies only to nodes that their groups own. Nodes without owners are covered by Update.";

export function usePermissionForm({
  currentObject,
  appliesTo,
}: Pick<VariantProps, "currentObject" | "appliesTo">) {
  // biome-ignore lint/suspicious/noExplicitAny: the table row carries the same attribute shape the edit form reads.
  const fields = currentObject as any;
  const roles = getRelationshipDefaultValue({ objectData: fields, relationshipName: "roles" });

  const form = useForm<FieldValues>({
    defaultValues: {
      namespace: getCurrentFieldValue("namespace", fields),
      name: getCurrentFieldValue("name", fields),
      action: getCurrentFieldValue("action", fields),
      applies_to: { source: { type: "user" }, value: appliesTo },
      decision: getCurrentFieldValue("decision", fields),
      roles,
    },
  });

  return { form, roles };
}

/** Changing owners only exists for owned nodes, so this action pins "Applies to". */
export function useChangeOwnersLock() {
  const form = useFormContext();
  const action: FormAttributeValue = form.watch("action");
  const isChangeOwners = action?.value === CHANGE_OWNERS;

  React.useEffect(() => {
    if (isChangeOwners && form.getValues("applies_to")?.value !== "owned") {
      form.setValue(
        "applies_to",
        { source: { type: "user" }, value: "owned" },
        { shouldDirty: true }
      );
    }
  }, [isChangeOwners]);

  return isChangeOwners;
}

export function RolesField({ defaultValue }: { defaultValue: FormRelationshipValue }) {
  return (
    <RelationshipManyField
      {...({} as { type: never })}
      name="roles"
      label="Roles"
      relationship={{ name: "roles", peer: ACCOUNT_ROLE_OBJECT, cardinality: "many" } as never}
      defaultValue={defaultValue}
    />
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

/** Radio cards bound to the form, styled like CheckboxCard from @infrahub/ui. */
export function ChoiceListField({
  name,
  label,
  description,
  options,
  isDisabled,
  isOptionDisabled,
  hint,
  required = true,
}: {
  name: string;
  label: string;
  description?: string;
  options: Array<{ value: string | number; label: string; description?: string }>;
  isDisabled?: boolean;
  isOptionDisabled?: (value: string) => boolean;
  hint?: string;
  required?: boolean;
}) {
  return (
    <FormField
      name={name}
      rules={required ? { required: true, validate: { required: isRequired } } : undefined}
      render={({ field }) => (
        <div className="flex flex-col gap-2">
          <LabelFormField label={label} required={required} description={description} />
          <RadioGroup
            aria-label={label}
            value={field.value?.value != null ? String(field.value.value) : null}
            onChange={(value) => {
              const option = options.find((o) => String(o.value) === value);
              field.onChange({ source: { type: "user" }, value: option?.value ?? value });
            }}
            isDisabled={isDisabled}
            className="flex flex-col gap-1.5"
          >
            {options.map((option) => (
              <Radio
                key={option.value}
                value={String(option.value)}
                isDisabled={isOptionDisabled?.(String(option.value))}
                className={({ isSelected, isFocusVisible, isDisabled: disabled }) =>
                  classNames(
                    "flex cursor-pointer items-start gap-3 rounded-lg border border-border-strong bg-input px-3 py-2 text-sm",
                    "transition-[background-color,box-shadow,transform] duration-150 ease-out data-pressed:scale-97",
                    isSelected &&
                      "inset-shadow-[0_1px_0_rgba(255,255,255,0.9)] bg-gradient-to-b from-stone-100 to-white shadow-xs dark:inset-shadow-[0_1px_0_rgba(255,255,255,0.08)] dark:from-white/10 dark:to-white/5 dark:shadow-none",
                    isFocusVisible && "border-ring ring-2 ring-ring-halo",
                    disabled && "cursor-not-allowed opacity-60"
                  )
                }
              >
                {({ isSelected }) => (
                  <>
                    <span
                      aria-hidden="true"
                      className={classNames(
                        "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border border-border-strong bg-input",
                        isSelected &&
                          "inset-shadow-[0_1px_0_rgba(255,255,255,0.4)] border-cyan-800 bg-linear-to-b from-cyan-800 to-cyan-600"
                      )}
                    >
                      {isSelected && <span className="size-1.5 rounded-full bg-white" />}
                    </span>
                    <span className="flex min-w-0 flex-col gap-0.5">
                      <span className={isSelected ? "text-foreground" : "text-foreground-muted"}>
                        {option.label}
                      </span>
                      {option.description && (
                        <span className="text-foreground-muted text-xs">{option.description}</span>
                      )}
                    </span>
                  </>
                )}
              </Radio>
            ))}
          </RadioGroup>
          {hint && <p className="text-foreground-muted text-xs">{hint}</p>}
          <FormMessage />
        </div>
      )}
    />
  );
}

export function protoSubmit(onSaved: VariantProps["onSaved"]) {
  return (values: FieldValues) =>
    onSaved({ appliesTo: (values.applies_to?.value ?? "all") as AppliesTo });
}
