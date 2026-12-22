import type React from "react";

import { Link } from "@/shared/components/ui/link";
import { Notice } from "@/shared/components/ui/notice";
import { classNames } from "@/shared/utils/common";

const TEXT_CLASSES = {
  danger: "text-danger-strong",
  warning: "text-warning-strong",
} as const;

interface RepositoryErrorBandProps {
  tone: keyof typeof TEXT_CLASSES;
  repositoryName: string;
  problem: React.ReactNode;
  children: React.ReactNode;
  action?: { to: string; label: string };
}

export function RepositoryErrorBand({
  tone,
  repositoryName,
  problem,
  children,
  action,
}: RepositoryErrorBandProps) {
  const text = TEXT_CLASSES[tone];

  return (
    <Notice
      variant={tone}
      className="gap-2.5 border-t px-4 py-3"
      data-testid="repository-error-band"
    >
      {/* The live region leaves out the link, so an update doesn't re-announce a control. */}
      <div className="min-w-0 flex-1" role="status">
        <div className={classNames("font-semibold text-sm", text)}>
          <span className="break-all">{repositoryName}</span> — {problem}
        </div>
        {children}
      </div>
      {action && (
        <Link to={action.to} className={classNames("shrink-0 px-2 py-1 font-medium text-xs", text)}>
          {action.label}
        </Link>
      )}
    </Notice>
  );
}
