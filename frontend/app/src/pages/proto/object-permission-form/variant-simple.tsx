import { Radio, RadioGroup } from "react-aria-components";

import { LabelFormField } from "@/shared/components/form/fields/common";
import { isRequired } from "@/shared/components/form/utils/validation";
import { Form, FormField, FormMessage } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import { OBJECT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { ActionField, NamespaceThenKind } from "./sections-parts";
import {
  APPLIES_TO_DESCRIPTION,
  FormButtons,
  protoSubmit,
  RolesField,
  useChangeOwnersLock,
  usePermissionForm,
  type VariantProps,
} from "./shared";

const APPLIES_TO_CHOICES = [
  {
    value: "all",
    label: "All nodes",
    description: "Every node, whoever owns it.",
  },
  {
    value: "owned",
    label: "Nodes their groups own",
    description: "Only nodes owned by the user or one of their groups.",
  },
  {
    value: "unowned",
    label: "Nodes without owners",
    description: "Only nodes that have no owner yet.",
  },
];

const DECISION_CHOICES = [
  {
    value: 1,
    label: "Deny everywhere",
    description: "Overrides broader permissions that allow this action.",
  },
  {
    value: 2,
    label: "Allow on default branch",
    description: "Only on the default branch. Changes apply right away.",
  },
  {
    value: 4,
    label: "Allow on other branches",
    description: "Not on the default branch. Changes reach it by merge.",
  },
  {
    value: 6,
    label: "Allow in all branches",
    description: "On the default branch and on every other branch.",
  },
];

/** A plain radio list bound to the form: the label is the only heading, no card around each option. */
function RadioListField({
  name,
  label,
  description,
  options,
  isOptionDisabled,
  hint,
}: {
  name: string;
  label: string;
  description?: string;
  options: Array<{ value: string | number; label: string; description?: string }>;
  isOptionDisabled?: (value: string) => boolean;
  hint?: string;
}) {
  return (
    <FormField
      name={name}
      rules={{ required: true, validate: { required: isRequired } }}
      render={({ field }) => (
        <div className="flex flex-col gap-2">
          <LabelFormField label={label} required description={description} />
          <RadioGroup
            aria-label={label}
            value={field.value?.value != null ? String(field.value.value) : null}
            onChange={(value) => {
              const option = options.find((o) => String(o.value) === value);
              field.onChange({ source: { type: "user" }, value: option?.value ?? value });
            }}
            className="flex flex-col gap-2"
          >
            {options.map((option) => (
              <Radio
                key={option.value}
                value={String(option.value)}
                isDisabled={isOptionDisabled?.(String(option.value))}
                className={({ isDisabled }) =>
                  classNames(
                    "flex cursor-pointer items-start gap-2.5 text-sm",
                    isDisabled && "cursor-not-allowed opacity-50"
                  )
                }
              >
                {({ isSelected, isFocusVisible }) => (
                  <>
                    <span
                      aria-hidden="true"
                      className={classNames(
                        "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border border-border-strong bg-input",
                        "transition-[background-color,border-color,box-shadow] duration-150 ease-out",
                        isSelected &&
                          "inset-shadow-[0_1px_0_rgba(255,255,255,0.4)] border-cyan-800 bg-linear-to-b from-cyan-800 to-cyan-600",
                        isFocusVisible && "ring-2 ring-ring-halo"
                      )}
                    >
                      {isSelected && <span className="size-1.5 rounded-full bg-white" />}
                    </span>
                    <span className="flex min-w-0 flex-col">
                      <span className="text-foreground">{option.label}</span>
                      {option.description && (
                        <span className="truncate text-foreground-muted text-xs">
                          {option.description}
                        </span>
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

function AppliesToField() {
  const isChangeOwners = useChangeOwnersLock();

  return (
    <RadioListField
      name="applies_to"
      label="Applies to"
      description={APPLIES_TO_DESCRIPTION}
      options={APPLIES_TO_CHOICES}
      isOptionDisabled={(value) => isChangeOwners && value !== "owned"}
      hint={isChangeOwners ? "Changing owners applies only to nodes their groups own." : undefined}
    />
  );
}

/** No section titles: the field labels are the only headings, and choices are plain radios. */
export function VariantSimple({
  currentObject,
  appliesTo,
  edition,
  onCancel,
  onSaved,
}: VariantProps) {
  const { schema } = useSchema(OBJECT_PERMISSION_OBJECT);
  const { form, roles } = usePermissionForm({ currentObject, appliesTo });

  return (
    <Form form={form} onSubmit={protoSubmit(onSaved)}>
      <div className="flex flex-col gap-4">
        <NamespaceThenKind />
      </div>

      {edition === "enterprise" && <AppliesToField />}

      <ActionField edition={edition} />

      <RadioListField
        name="decision"
        label="Decision"
        description={
          schema?.attributes?.find((attribute) => attribute.name === "decision")?.description ??
          undefined
        }
        options={DECISION_CHOICES}
      />

      <RolesField defaultValue={roles} />

      <FormButtons onCancel={onCancel} />
    </Form>
  );
}
