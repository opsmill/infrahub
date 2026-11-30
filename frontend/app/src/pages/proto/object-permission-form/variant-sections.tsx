import { Form } from "@/shared/components/ui/form";

import {
  ActionField,
  AppliesToChoices,
  DecisionChoices,
  NamespaceThenKind,
} from "./sections-parts";
import {
  FormButtons,
  protoSubmit,
  RolesField,
  usePermissionForm,
  type VariantProps,
} from "./shared";

/** Fields stacked without section titles; "Applies to" and Decision are radio cards. */
export function VariantSections({
  currentObject,
  appliesTo,
  edition,
  onCancel,
  onSaved,
}: VariantProps) {
  const { form, roles } = usePermissionForm({ currentObject, appliesTo });

  return (
    <Form form={form} onSubmit={protoSubmit(onSaved)}>
      <div className="flex flex-col gap-4">
        <NamespaceThenKind />
      </div>

      {edition === "enterprise" && <AppliesToChoices />}

      <ActionField edition={edition} />

      <DecisionChoices />

      <RolesField defaultValue={roles} />

      <FormButtons onCancel={onCancel} />
    </Form>
  );
}
