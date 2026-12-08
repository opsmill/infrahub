import { MenuItem, MenuSeparator } from "@infrahub/ui";
import { FileKeyIcon } from "lucide-react";

import { Badge } from "@/shared/components/ui/badge";

import {
  LICENSE_STATUS_TEXT,
  licenseStatusBadge,
  showsLicenseStatus,
} from "@/entities/license/domain/rules/license-status";
import { useLicense } from "@/entities/license/ui/hooks/use-license";

interface LicenseStatusMenuItemProps {
  onAction: () => void;
}

/** The account menu entry that opens the license dialog, in a group of its own. */
export function LicenseStatusMenuItem({ onAction }: LicenseStatusMenuItemProps) {
  const { license, timezone } = useLicense();

  if (license === null || !showsLicenseStatus(license)) {
    return null;
  }

  const badge = licenseStatusBadge(license, { now: new Date(), timezone });

  return (
    <>
      <MenuSeparator />

      <MenuItem onAction={onAction}>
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
