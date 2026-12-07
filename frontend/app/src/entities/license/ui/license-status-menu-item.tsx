import { MenuItem, MenuSeparator } from "@infrahub/ui";
import { FileKeyIcon } from "lucide-react";

import { Badge } from "@/shared/components/ui/badge";

import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";
import {
  LICENSE_STATUS_TEXT,
  licenseStatusBadge,
  showsLicenseStatus,
} from "@/entities/license/domain/rules/license-status";
import { readLicense } from "@/entities/license/domain/rules/read-license";

interface LicenseStatusMenuItemProps {
  onAction: () => void;
}

/** The account menu entry that opens the license dialog, in a group of its own. */
export function LicenseStatusMenuItem({ onAction }: LicenseStatusMenuItemProps) {
  const { data } = useGetAppInfo();

  const license = data ? readLicense(data.license) : null;
  if (license === null || !showsLicenseStatus(license)) {
    return null;
  }

  const badge = licenseStatusBadge(license, new Date());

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
