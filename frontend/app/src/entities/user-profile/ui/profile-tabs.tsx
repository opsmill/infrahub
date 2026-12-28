import { Row } from "@/shared/components/container";
import { LinkTab } from "@/shared/components/ui/link";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export function ProfileTabs() {
  const href = useAppHref();
  return (
    <nav aria-label="Tabs">
      <Row className="border-b">
        <LinkTab to={href("/profile")}>Profile</LinkTab>
        <LinkTab to={href("/profile/tokens")}>Tokens</LinkTab>
        <LinkTab to={href("/profile/password")}>Password</LinkTab>
      </Row>
    </nav>
  );
}
