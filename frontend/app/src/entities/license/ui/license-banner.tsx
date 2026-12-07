import { licenseNotice } from "@/entities/license/domain/rules/license-banner";
import { useLicense } from "@/entities/license/ui/hooks/use-license";
import { LicenseNotice } from "@/entities/license/ui/license-notice";

export function LicenseBanner() {
  const { license, formatDay } = useLicense();

  const notice = license === null ? null : licenseNotice(license, formatDay);
  if (notice === null) {
    return null;
  }

  return <LicenseNotice notice={notice} className="shrink-0 rounded-2xl" />;
}
