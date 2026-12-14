import type { AccountLoggedInEventType } from "@/shared/api/graphql/generated/types";

import { AccountEventLayout } from "@/entities/events/ui/account-events/account-event-layout";

const AUTH_METHOD_LABELS: Record<string, string> = {
  password: "password",
  oauth2: "OAuth2",
  oidc: "OIDC",
};

export const AccountLoggedInEventTitle = (props: AccountLoggedInEventType) => {
  return (
    <AccountEventLayout accountId={props.account_id} occurredAt={props.occurred_at}>
      <span className="whitespace-nowrap text-foreground-muted">
        logged in via {AUTH_METHOD_LABELS[props.auth_method] ?? props.auth_method}
      </span>
    </AccountEventLayout>
  );
};
