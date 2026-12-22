import ErrorScreen from "@/shared/components/errors/error-screen";
import UnauthorizedScreen from "@/shared/components/errors/unauthorized-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import type { Permission } from "@/entities/permission/domain/model/permission";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";

export interface RequireObjectPermissionsProps {
  objectKind: string;
  objectId?: string;
  loadingClassName?: string;
  children?: React.ReactNode | ((params: { permission: Permission }) => React.ReactNode);
}

export function RequireObjectPermissions({
  objectKind,
  objectId,
  children,
  loadingClassName,
}: RequireObjectPermissionsProps) {
  const {
    isPending,
    error,
    data: permission,
  } = useGetObjectPermissions({
    objectKind,
    objectId,
  });

  if (isPending) {
    return <LoadingIndicator className={loadingClassName} />;
  }

  if (error && !permission) {
    return <ErrorScreen message={error.message} />;
  }

  if (!permission.view.isAllowed) {
    return <UnauthorizedScreen message={permission.view.message} />;
  }

  return typeof children === "function" ? children({ permission }) : children;
}
