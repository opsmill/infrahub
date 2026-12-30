import { ScrollArea, Spinner } from "@infrahub/ui";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { constructPath } from "@/shared/api/rest/fetch";
import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { LinkTab } from "@/shared/components/ui/link";

import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import {
  GLOBAL_PERMISSION_OBJECT,
  OBJECT_PERMISSION_OBJECT,
} from "@/entities/permission/domain/model/permission";
import {
  ACCOUNT_GENERIC_OBJECT,
  ACCOUNT_GROUP_OBJECT,
  ACCOUNT_ROLE_OBJECT,
} from "@/entities/role-manager/domain/model/account";

const tabs = [
  {
    to: constructPath("/role-management"),
    path: "/role-management",
    icon: "mdi:user-outline",
    label: "Accounts",
    kind: ACCOUNT_GENERIC_OBJECT,
  },
  {
    to: constructPath("/role-management/groups"),
    path: "/role-management/groups",
    icon: "mdi:user-multiple-outline",
    label: "Groups",
    kind: ACCOUNT_GROUP_OBJECT,
  },
  {
    to: constructPath("/role-management/roles"),
    path: "/role-management/roles",
    icon: "mdi:user-circle-outline",
    label: "Roles",
    kind: ACCOUNT_ROLE_OBJECT,
  },
  {
    to: constructPath("/role-management/global-permissions"),
    path: "/role-management/global-permissions",
    icon: "mdi:ticket-confirmation-outline",
    label: "Global Permissions",
    kind: GLOBAL_PERMISSION_OBJECT,
  },
  {
    to: constructPath("/role-management/object-permissions"),
    path: "/role-management/object-permissions",
    icon: "mdi:ticket-outline",
    label: "Object Permissions",
    kind: OBJECT_PERMISSION_OBJECT,
  },
] as const;

export function RoleManagementTabs() {
  return (
    <ScrollArea type="auto" scrollX scrollY={false} className="shrink-0 border-b">
      <nav aria-label="Tabs" className="pb-1">
        <Row className="items-end gap-4 px-4">
          {tabs.map((tab) => (
            <RoleManagementTab
              key={tab.path}
              to={tab.to}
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
