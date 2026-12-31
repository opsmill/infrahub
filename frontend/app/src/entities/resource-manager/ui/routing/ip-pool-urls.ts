import { useIpamHref } from "@/entities/ipam/ip-namespaces/ui/routing/ipam-urls";

export function useIpPoolUrls() {
  const href = useIpamHref();

  return {
    resource: (poolId: string, resourceId?: string) =>
      href(
        resourceId
          ? `/resource-manager/${poolId}/resources/${resourceId}`
          : `/resource-manager/${poolId}`
      ),
  };
}
