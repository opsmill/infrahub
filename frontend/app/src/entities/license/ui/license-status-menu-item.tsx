import { MenuItem, MenuSeparator } from "@infrahub/ui";
import { FileKeyIcon } from "lucide-react";

import { Badge } from "@/shared/components/ui/badge";

import { useLicenseWithClock } from "@/entities/license/ui/hooks/use-license";
import {
  LICENSE_STATUS_TEXT,
  licenseStatusBadge,
} from "@/entities/license/ui/license-presentation";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

/** The account menu entry that opens the license page, in a group of its own. */
export function LicenseStatusMenuItem() {
  const href = useAppHref();
  const { license, clock } = useLicenseWithClock();
  const badge = license === null ? null : licenseStatusBadge(license, clock);

  return (
    <>
      <MenuSeparator />

      <MenuItem href={href("/license")} textValue={LICENSE_STATUS_TEXT.menuEntry}>
        <FileKeyIcon /> {LICENSE_STATUS_TEXT.menuEntry}
        {badge && (
          <Badge variant={badge.tone === "danger" ? "red" : "warning"} className="ml-auto">
            {badge.label}
          </Badge>
        )}
      </MenuItem>
    </>
  );
}
