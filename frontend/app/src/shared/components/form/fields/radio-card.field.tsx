import { RadioCard, RadioCardGroup } from "@infrahub/ui";

import { Col } from "@/shared/components/container";
import { DEFAULT_FORM_FIELD_VALUE } from "@/shared/components/form/constants";
import { LabelFormField } from "@/shared/components/form/fields/common";
import type { FormAttributeValue, FormFieldProps } from "@/shared/components/form/type";
import { updateFormFieldValue } from "@/shared/components/form/utils/updateFormFieldValue";
import { FormField, FormMessage } from "@/shared/components/ui/form";

export interface RadioCardFieldItem {
  value: string | number;
  label: string;
  description?: string;
}

export interface RadioCardFieldProps
  extends Pick<FormFieldProps, "defaultValue" | "name" | "rules"> {
  description?: string | null;
  label: string;
  items: Array<RadioCardFieldItem>;
}

export function RadioCardField({
  defaultValue = DEFAULT_FORM_FIELD_VALUE,
  description,
  items,
  label,
  name,
  rules,
}: RadioCardFieldProps) {
  return (
    <FormField
      name={name}
      rules={rules}
      defaultValue={defaultValue}
      render={({ field, fieldState }) => {
        const fieldData: FormAttributeValue = field.value ?? DEFAULT_FORM_FIELD_VALUE;
        const selectedItem = items.find((item) => item.value === fieldData.value);

        return (
          <Col>
            <LabelFormField label={label} required={!!rules?.required} description={description} />

            <RadioCardGroup
              aria-label={label}
              value={selectedItem ? String(selectedItem.value) : null}
              isInvalid={!!fieldState.error}
              onChange={(value) => {
                const item = items.find((option) => String(option.value) === value);
                if (!item) return;

                field.onChange(
                  updateFormFieldValue({
                    value: item.value,
                    currentValue: field.value,
                    defaultValue,
                  })
                );
              }}
            >
              {items.map((item) => (
                <RadioCard key={item.value} value={String(item.value)}>
                  <span className="flex flex-col gap-0.5">
                    {item.label}
                    {item.description && (
                      <span className="text-foreground-muted text-xs">{item.description}</span>
                    )}
                  </span>
                </RadioCard>
              ))}
            </RadioCardGroup>

            <FormMessage />
          </Col>
        );
      }}
    />
  );
}
