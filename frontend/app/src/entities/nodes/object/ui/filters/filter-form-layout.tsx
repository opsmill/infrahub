import type React from "react";

import { Col, Row } from "@/shared/components/container";
import { Form, FormSubmit } from "@/shared/components/ui/form";

interface FilterFormLayoutProps {
  label?: React.ReactNode;
  /** Follows the label: the select of the condition, or its text when the form has one condition. */
  condition: React.ReactNode;
  testId: string;
  onSubmit: (formData: Record<string, unknown>) => void;
  children?: React.ReactNode;
}

export function FilterFormLayout({
  label,
  condition,
  testId,
  onSubmit,
  children,
}: FilterFormLayoutProps) {
  return (
    // biome-ignore lint/nursery/noTailwindArbitraryValue: no-utility: inherit is a CSS keyword, not a scale value
    <Col className="max-h-[inherit] overflow-hidden p-2">
      <Row className="shrink-0 gap-0">
        <span className="font-semibold text-sm">{label}</span>
        {condition}
      </Row>

      <Form
        className="inline-flex min-h-0 flex-col gap-0 space-y-2"
        onSubmit={(formData) => onSubmit(formData as Record<string, unknown>)}
        data-testid={testId}
      >
        {children}
        <FormSubmit size="sm" className="shrink-0 self-end">
          Apply
        </FormSubmit>
      </Form>
    </Col>
  );
}
