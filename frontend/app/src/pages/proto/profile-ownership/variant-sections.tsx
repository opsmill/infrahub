import type React from "react";

import { Form } from "@/shared/components/ui/form";

import {
  DeviceLevelFields,
  FormButtons,
  ProfileSettingsRow,
  useProfileFields,
  useProfileOwnershipForm,
  type VariantProps,
} from "./shared";
import { FieldCard } from "./variant-card";

/** Three titled parts: the profile, the values devices get, then the owners and sources devices get, always open. */
export function VariantSections({ onCancel, onSaved }: VariantProps) {
  const form = useProfileOwnershipForm();
  const { settings, values } = useProfileFields();

  return (
    <Form form={form} onSubmit={onSaved}>
      <Section title="Profile">
        <ProfileSettingsRow settings={settings} />
      </Section>

      <Section title="Values every device gets">
        {values.map((field) => (
          <FieldCard key={field.name} field={field} />
        ))}
      </Section>

      <Section title="Owners and sources every device gets">
        <DeviceLevelFields />
      </Section>

      <FormButtons onCancel={onCancel} />
    </Form>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-6 border-border border-t pt-4 first:border-t-0 first:pt-0">
      <h4 className="font-semibold text-foreground text-sm">{title}</h4>
      {children}
    </section>
  );
}
