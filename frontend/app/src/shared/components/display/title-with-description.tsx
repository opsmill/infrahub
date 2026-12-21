import type React from "react";

interface TitleWithDescriptionProps {
  label: React.ReactNode;
  description?: string | null;
  titleId: string;
  descriptionId: string;
}

export function TitleWithDescription({
  label,
  description,
  titleId,
  descriptionId,
}: TitleWithDescriptionProps) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <h2 id={titleId} className="flex min-w-0 items-center gap-2 whitespace-nowrap">
        {label}
      </h2>
      {description && (
        <p id={descriptionId} className="font-normal text-foreground-muted text-xs">
          {description}
        </p>
      )}
    </div>
  );
}
