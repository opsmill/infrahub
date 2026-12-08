import { Button, Card, Modal } from "@infrahub/ui";
import { FileKeyIcon, XIcon } from "lucide-react";
import { Fragment } from "react";
import { Heading } from "react-aria-components";

import { Separator } from "@/shared/components/aria/separator";
import { Col, Row } from "@/shared/components/container";
import { InfoRow } from "@/shared/components/display/info-row";
import { capitalizeFirstLetter } from "@/shared/utils/string";

import { useConfig } from "@/entities/config/ui/config-provider";
import type { LicenseInfo } from "@/entities/license/domain/model/license";
import { licenseNotice } from "@/entities/license/domain/rules/license-banner";
import {
  LICENSE_STATUS_TEXT,
  licenseStatusRows,
} from "@/entities/license/domain/rules/license-status";
import { useLicense } from "@/entities/license/ui/hooks/use-license";
import { LicenseNotice } from "@/entities/license/ui/license-notice";

interface LicenseStatusDialogProps {
  isOpen: boolean;
  onOpenChange: (isOpen: boolean) => void;
}

export function LicenseStatusDialog({ isOpen, onOpenChange }: LicenseStatusDialogProps) {
  const { license, deploymentId, formatDay, timezone } = useLicense();

  return (
    <Modal isOpen={isOpen} onOpenChange={onOpenChange} className="w-120">
      <Row className="justify-between p-2">
        <Heading slot="title" className="flex items-center gap-2 font-semibold text-lg">
          <FileKeyIcon className="size-5 text-custom-blue-700" aria-hidden="true" />
          {LICENSE_STATUS_TEXT.dialogTitle}
        </Heading>
        <Button
          variant="ghost"
          size="xs"
          shape="circle"
          onPress={() => onOpenChange(false)}
          aria-label="Close"
        >
          <XIcon className="size-3.5" />
        </Button>
      </Row>

      {license && deploymentId !== null && (
        <LicenseStatusContent
          license={license}
          deploymentId={deploymentId}
          formatDay={formatDay}
          timezone={timezone}
        />
      )}
    </Modal>
  );
}

interface LicenseStatusContentProps {
  license: LicenseInfo;
  deploymentId: string;
  formatDay: (date: string) => string;
  timezone: string | null;
}

function LicenseStatusContent({
  license,
  deploymentId,
  formatDay,
  timezone,
}: LicenseStatusContentProps) {
  const config = useConfig();

  const notice = licenseNotice(license, formatDay);
  const rows = licenseStatusRows(
    {
      license,
      edition: capitalizeFirstLetter(config.installation_type),
      deploymentId,
    },
    formatDay,
    { now: new Date(), timezone }
  );

  return (
    <Col className="gap-2">
      {notice && <LicenseNotice notice={notice} className="rounded-xl" />}

      <Card variant="panel" className="gap-2 rounded-xl px-3 py-2.5">
        {rows.map((row, index) => (
          <Fragment key={row.label}>
            {index > 0 && <Separator />}
            <InfoRow label={row.label} value={row.value} isCopyable={row.isCopyable} />
          </Fragment>
        ))}
      </Card>
    </Col>
  );
}
