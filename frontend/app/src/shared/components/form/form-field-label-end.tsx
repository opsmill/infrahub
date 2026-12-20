import React from "react";

const FormFieldLabelEndContext = React.createContext<React.ReactNode>(null);

interface FormFieldLabelEndProviderProps {
  end: React.ReactNode;
  children: React.ReactNode;
}

export function FormFieldLabelEndProvider({ end, children }: FormFieldLabelEndProviderProps) {
  return <FormFieldLabelEndContext value={end}>{children}</FormFieldLabelEndContext>;
}

export const useFormFieldLabelEnd = () => React.use(FormFieldLabelEndContext);
