import { useFormatDate } from "@/shared/context/date-preferences-context";

import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";
import { licenseNotice } from "@/entities/license/domain/rules/license-banner";
import { LicenseNotice } from "@/entities/license/ui/license-notice";

export function LicenseBanner() {
  const { data } = useGetAppInfo();
  const { formatDate } = useFormatDate();

  if (!data) {
    return null;
  }

  const notice = licenseNotice(data.license, (date) => formatDate(date, "date"));
  if (notice === null) {
    return null;
  }

  return <LicenseNotice notice={notice} className="shrink-0 rounded-2xl" />;
}
