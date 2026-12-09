import { MenuItem, MenuSeparator } from "@infrahub/ui";
import { FileKeyIcon } from "lucide-react";

import { constructPath } from "@/shared/api/rest/fetch";
import { Badge } from "@/shared/components/ui/badge";

import {
  LICENSE_STATUS_TEXT,
  licenseStatusBadge,
} from "@/entities/license/domain/rules/license-status";
import { useLicense } from "@/entities/license/ui/hooks/use-license";

/** The account menu entry that opens the license page, in a group of its own. */
export function LicenseStatusMenuItem() {
  const { license, timezone } = useLicense();
  const badge =
    license === null ? null : licenseStatusBadge(license, { now: new Date(), timezone });

  return (
    <>
      <MenuSeparator />

      <MenuItem href={constructPath("/license")} textValue={LICENSE_STATUS_TEXT.menuEntry}>
        <FileKeyIcon /> {LICENSE_STATUS_TEXT.menuEntry}
        {badge && (
          <Badge variant={badge.tone === "warning" ? "warning" : "gray"} className="ml-auto">
            {badge.label}
          </Badge>
        )}
      </MenuItem>
    </>
  );
}
