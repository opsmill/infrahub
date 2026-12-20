import React from "react";

import { Row } from "@/shared/components/container";
import { QuestionMark } from "@/shared/components/display/question-mark";

const FormFieldLabelEndContext = React.createContext<React.ReactNode>(null);

interface FormFieldLabelEndProviderProps {
  end: React.ReactNode;
  children: React.ReactNode;
}

export function FormFieldLabelEndProvider({ end, children }: FormFieldLabelEndProviderProps) {
  return <FormFieldLabelEndContext value={end}>{children}</FormFieldLabelEndContext>;
}

export const useFormFieldLabelEnd = () => React.use(FormFieldLabelEndContext);

interface FormFieldLabelLineProps {
  title: React.ReactNode;
  description?: string | null;
  children?: React.ReactNode;
}

export function FormFieldLabelLine({ title, description, children }: FormFieldLabelLineProps) {
  const labelEnd = useFormFieldLabelEnd();

  return (
    <Row className="min-h-4 items-start gap-1">
      {title}
      {description && <QuestionMark message={description} className="mt-0.5 ml-1 shrink-0" />}
      {labelEnd}
      {children}
    </Row>
  );
}
