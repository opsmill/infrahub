import { TriangleAlertIcon } from "lucide-react";

import { Link } from "@/shared/components/ui/link";
import { useFormatDate } from "@/shared/context/date-preferences-context";

import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";
import { licenseNotice } from "@/entities/license/domain/rules/license-banner";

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

  return (
    <section
      aria-label="License notice"
      className="flex shrink-0 items-start gap-2 rounded-2xl border border-warning-border bg-warning-surface px-3 py-2 text-foreground text-sm"
    >
      <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />

      <p>
        {notice.message} {notice.contactPrompt}{" "}
        <Link to={notice.contact.href}>{notice.contact.label}</Link>.
      </p>
    </section>
  );
}
