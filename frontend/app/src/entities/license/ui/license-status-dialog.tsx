import { Button, Card, Modal } from "@infrahub/ui";
import { FileKeyIcon, XIcon } from "lucide-react";
import { Fragment } from "react";
import { Heading } from "react-aria-components";

import { Separator } from "@/shared/components/aria/separator";
import { Col, Row } from "@/shared/components/container";
import { InfoRow } from "@/shared/components/display/info-row";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { capitalizeFirstLetter } from "@/shared/utils/string";

import { useConfig } from "@/entities/config/ui/config-provider";
import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";
import type { LicenseInfo } from "@/entities/license/domain/model/license";
import { licenseNotice } from "@/entities/license/domain/rules/license-banner";
import {
  LICENSE_STATUS_TEXT,
  licenseStatusRows,
} from "@/entities/license/domain/rules/license-status";
import { readLicense } from "@/entities/license/domain/rules/read-license";
import { LicenseNotice } from "@/entities/license/ui/license-notice";

interface LicenseStatusDialogProps {
  isOpen: boolean;
  onOpenChange: (isOpen: boolean) => void;
}

export function LicenseStatusDialog({ isOpen, onOpenChange }: LicenseStatusDialogProps) {
  const { data } = useGetAppInfo();
  const license = data ? readLicense(data.license) : null;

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

      {data && license && (
        <LicenseStatusContent license={license} deploymentId={data.deployment_id} />
      )}
    </Modal>
  );
}

interface LicenseStatusContentProps {
  license: LicenseInfo;
  deploymentId: string;
}

function LicenseStatusContent({ license, deploymentId }: LicenseStatusContentProps) {
  const config = useConfig();
  const { formatDate } = useFormatDate();
  const formatDay = (date: string) => formatDate(date, "date");

  const notice = licenseNotice(license, formatDay);
  const rows = licenseStatusRows(
    {
      license,
      edition: capitalizeFirstLetter(config.installation_type),
      deploymentId,
    },
    formatDay,
    new Date()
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
