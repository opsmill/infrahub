import type React from "react";

import { EventAccountLabel } from "@/entities/events/ui/event-account-label";

interface AccountEventLayoutProps {
  accountId: string | null;
  occurredAt: string;
  children: React.ReactNode;
}

export const AccountEventLayout = ({
  accountId,
  occurredAt,
  children,
}: AccountEventLayoutProps) => {
  return (
    <div className="flex w-full min-w-0 items-center gap-1 overflow-hidden text-sm">
      {accountId ? (
        <span className="max-w-50 shrink-0 truncate">
          <EventAccountLabel accountId={accountId} occurredAt={occurredAt} />
        </span>
      ) : (
        "-"
      )}

      {children}
    </div>
  );
};
