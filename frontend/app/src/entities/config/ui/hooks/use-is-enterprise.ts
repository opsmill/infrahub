import { useConfig } from "@/entities/config/ui/config-provider";

const ENTERPRISE_INSTALLATION_TYPE = "enterprise";

export function useIsEnterprise(): boolean {
  return useConfig().installation_type === ENTERPRISE_INSTALLATION_TYPE;
}
