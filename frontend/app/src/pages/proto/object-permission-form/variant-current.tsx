import DropdownField from "@/shared/components/form/fields/dropdown.field";
import { NameSelect } from "@/shared/components/form/name-select";
import { isRequired } from "@/shared/components/form/utils/validation";
import { Form } from "@/shared/components/ui/form";

import { OBJECT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import { objectDecisionOptions } from "@/entities/role-manager/domain/model/decision";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import {
  APPLIES_TO_DESCRIPTION,
  APPLIES_TO_OPTIONS,
  actionOptions,
  CHANGE_OWNERS_HINT,
  FormButtons,
  protoSubmit,
  RolesField,
  useChangeOwnersLock,
  usePermissionForm,
  type VariantProps,
} from "./shared";

function AppliesToField() {
  const isChangeOwners = useChangeOwnersLock();

  return (
    <DropdownField
      name="applies_to"
      label="Applies to"
      description={isChangeOwners ? CHANGE_OWNERS_HINT : APPLIES_TO_DESCRIPTION}
      items={APPLIES_TO_OPTIONS}
      disabled={isChangeOwners}
      rules={{ required: true, validate: { required: isRequired } }}
    />
  );
}

/** Today's form, field for field, with one new "Applies to" dropdown under Action. */
export function VariantCurrent({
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
      <NameSelect />

      <DropdownField
        name="action"
        label="Action"
        items={actionOptions(edition)}
        rules={{ required: true, validate: { required: isRequired } }}
      />

      {edition === "enterprise" && <AppliesToField />}

      <DropdownField
        name="decision"
        label="Decision"
        description={
          schema?.attributes?.find((attribute) => attribute.name === "decision")?.description ??
          undefined
        }
        items={objectDecisionOptions as never}
        rules={{ required: true, validate: { required: isRequired } }}
      />

      <RolesField defaultValue={roles} />

      <FormButtons onCancel={onCancel} />
    </Form>
  );
}
