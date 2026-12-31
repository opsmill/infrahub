import { Navigate, useParams } from "react-router";

import ErrorScreen from "@/shared/components/errors/error-screen";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";

import { useIpamHref } from "@/entities/ipam/ip-namespaces/ui/routing/ipam-urls";
import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import type { NodeAttribute } from "@/entities/nodes/object/domain/model/node";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";

const IpamDetailsIndexPage = () => {
  const ipamHref = useIpamHref();
  const { objectKind, objectId } = useParams();
  const { parentSchema, parentData } = useCurrentFormContext();

  if (!parentSchema) {
    return <ErrorScreen message={`Schema ${objectKind} not found`} />;
  }

  if (!parentData) {
    return <ErrorScreen message={`${parentSchema.label} with id ${objectId} not found`} />;
  }

  if (isOfKind(IP_PREFIX_GENERIC, parentSchema)) {
    const memberType = (parentData.member_type as NodeAttribute)?.value;

    if (memberType === "prefix") {
      return <Navigate to={ipamHref("children")} replace />;
    }

    if (memberType === "address") {
      return <Navigate to={ipamHref("ip_addresses")} replace />;
    }
  }

  return <Navigate to={ipamHref("details")} replace />;
};

export const Component = IpamDetailsIndexPage;
