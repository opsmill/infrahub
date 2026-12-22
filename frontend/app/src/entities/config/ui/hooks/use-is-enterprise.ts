import { ENTERPRISE_INSTALLATION_TYPE } from "@/entities/config/domain/model/config";
import { useConfig } from "@/entities/config/ui/config-provider";

export function useIsEnterprise(): boolean {
  return useConfig().installation_type === ENTERPRISE_INSTALLATION_TYPE;
}
