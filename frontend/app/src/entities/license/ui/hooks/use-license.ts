import { useFormatDate } from "@/shared/context/date-preferences-context";

import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";
import { readLicense } from "@/entities/license/domain/rules/read-license";

/** Returns the license of `/api/info` (`null` until it loads or when it is malformed), the deployment ID, the formatter for its dates and the time zone it uses. */
export function useLicense() {
  const { data } = useGetAppInfo();
  const { formatDate, timezone } = useFormatDate();

  return {
    license: data ? readLicense(data.license) : null,
    deploymentId: data?.deployment_id ?? null,
    formatDay: (date: string) => formatDate(date, "date"),
    timezone,
  };
}
