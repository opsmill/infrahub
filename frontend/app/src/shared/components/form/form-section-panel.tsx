import { Card, CardContent, CardHeader } from "@infrahub/ui";
import React from "react";

import { TitleWithDescription } from "@/shared/components/display/title-with-description";

interface FormSectionPanelProps {
  label: React.ReactNode;
  description?: string | null;
  children: React.ReactNode;
}

export function FormSectionPanel({ label, description, children }: FormSectionPanelProps) {
  const id = React.useId();
  const titleId = `${id}-title`;
  const descriptionId = `${id}-description`;

  return (
    <Card variant="panel" role="region" aria-labelledby={titleId}>
      <CardHeader>
        <TitleWithDescription
          label={label}
          description={description}
          titleId={titleId}
          descriptionId={descriptionId}
        />
      </CardHeader>
      <CardContent className="flex flex-col gap-4">{children}</CardContent>
    </Card>
  );
}
