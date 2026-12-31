import { ScrollArea, Spinner } from "@infrahub/ui";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { LinkTab } from "@/shared/components/ui/link";
import { useAppHref } from "@/shared/routing/use-app-href";

import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { ROLE_MANAGEMENT_TABS } from "@/entities/role-manager/ui/routing/role-management-tabs";

export function RoleManagementTabs() {
  const href = useAppHref();
  return (
    <ScrollArea type="auto" scrollX scrollY={false} className="shrink-0 border-b">
      <nav aria-label="Tabs" className="pb-1">
        <Row className="items-end gap-4 px-4">
          {ROLE_MANAGEMENT_TABS.map((tab) => (
            <RoleManagementTab
              key={tab.path}
              to={href(tab.path)}
              icon={tab.icon}
              label={tab.label}
              kind={tab.kind}
            />
          ))}
        </Row>
      </nav>
    </ScrollArea>
  );
}

interface RoleManagementTabProps {
  to: string;
  icon: string;
  label: string;
  kind: string;
}

function RoleManagementTab({ to, icon, label, kind }: RoleManagementTabProps) {
  const { isPending, data: count } = useObjectsCount(
    { objectKind: kind },
    { staleTime: DISPLAY_QUERY_STALE_TIME_MS }
  );

  return (
    <LinkTab to={to}>
      <Icon icon={icon} />
      {label}
      {isPending && <Spinner />}
      {!isPending && count !== undefined && (
        <Badge className="rounded-full font-medium text-foreground-muted">{count}</Badge>
      )}
    </LinkTab>
  );
}
