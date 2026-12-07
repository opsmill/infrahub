import { Select, SelectItem, SelectList, SelectTrigger } from "@infrahub/ui";
import type React from "react";

import { Col, Row } from "@/shared/components/container";
import { Form, FormSubmit } from "@/shared/components/ui/form";

export type ConditionOption = { id: string; label: string };

interface FilterFormShellProps {
  label: React.ReactNode;
  conditions: ConditionOption[];
  condition: string;
  onConditionChange: (condition: string) => void;
  onSubmit: (formData: Record<string, unknown>) => void;
  children?: React.ReactNode;
}

/** The production filter form layout, with a condition list that can hold "owner is" and "source is"; one condition shows as text. */
export function FilterFormShell({
  label,
  conditions,
  condition,
  onConditionChange,
  onSubmit,
  children,
}: FilterFormShellProps) {
  return (
    // biome-ignore lint/nursery/noTailwindArbitraryValue: no-utility: inherit is a CSS keyword, not a scale value
    <Col className="max-h-[inherit] overflow-hidden p-2">
      <Row className="shrink-0 gap-0">
        <span className="font-semibold text-sm">{label}</span>
        {conditions.length === 1 ? (
          // A single condition is read, not chosen.
          <span className="px-1 text-sm">{conditions[0]?.label}</span>
        ) : (
          <Select
            placeholder="Filter by"
            aria-label="select a condition"
            isRequired
            selectedKey={condition}
            onSelectionChange={(key) => onConditionChange(String(key))}
          >
            <SelectTrigger className="h-auto min-h-auto border-transparent bg-transparent px-1 py-0" />

            <SelectList items={conditions} width="content">
              {(item) => <SelectItem>{item.label}</SelectItem>}
            </SelectList>
          </Select>
        )}
      </Row>

      <Form
        className="inline-flex min-h-0 flex-col gap-0 space-y-2"
        onSubmit={(formData) => onSubmit(formData as Record<string, unknown>)}
      >
        {children}
        <FormSubmit size="sm" className="shrink-0 self-end">
          Apply
        </FormSubmit>
      </Form>
    </Col>
  );
}
