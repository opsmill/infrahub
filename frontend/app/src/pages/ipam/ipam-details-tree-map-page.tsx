import ErrorScreen from "@/shared/components/errors/error-screen";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";

import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import { IpPrefixTreeMap } from "@/entities/ipam/ip-prefixes/ui/ip-prefix-tree-map";
import { RequireObjectPermissions } from "@/entities/permission/ui/require-object-permissions";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";

export function Component() {
  const { parentSchema, parentData } = useCurrentFormContext();

  if (!parentSchema?.kind || !parentData) {
    return <ErrorScreen message="IP prefix not found" />;
  }

  if (!isOfKind(IP_PREFIX_GENERIC, parentSchema)) {
    return <ErrorScreen message="The Tree Map is only available for IP prefixes" />;
  }

  return (
    <RequireObjectPermissions objectKind={parentSchema.kind}>
      {({ permission }) => (
        <IpPrefixTreeMap
          parentId={parentData.id}
          parentSchema={parentSchema}
          permission={permission}
        />
      )}
    </RequireObjectPermissions>
  );
}
