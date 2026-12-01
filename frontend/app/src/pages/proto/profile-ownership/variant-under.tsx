import { Col } from "@/shared/components/container";
import { DynamicField } from "@/shared/components/form/dynamic-form";
import { Form } from "@/shared/components/ui/form";

import {
  DeviceLevelFields,
  FormButtons,
  QuietPicker,
  useProfileFields,
  useProfileOwnershipForm,
  type VariantProps,
} from "./shared";

/** Each field lists its owners and sources on two rows right under its input. */
export function VariantUnder({ onCancel, onSaved }: VariantProps) {
  const form = useProfileOwnershipForm();
  const { settings, values } = useProfileFields();

  return (
    <Form form={form} onSubmit={onSaved}>
      {settings.map((field) => (
        <DynamicField key={field.name} {...field} />
      ))}
      <DeviceLevelFields />

      {values.map((field) => (
        <Col key={field.name} className="gap-1">
          <DynamicField {...field} />
          <Col className="gap-0">
            <QuietPicker field={field} kind="owners" />
            <QuietPicker field={field} kind="sources" />
          </Col>
        </Col>
      ))}

      <FormButtons onCancel={onCancel} />
    </Form>
  );
}
