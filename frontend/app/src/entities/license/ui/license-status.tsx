import { Separator } from "@/shared/components/aria/separator";
import { Col } from "@/shared/components/container";
import { InfoRow } from "@/shared/components/display/info-row";
import { Badge } from "@/shared/components/ui/badge";
import { capitalizeFirstLetter } from "@/shared/utils/string";

import { useConfig } from "@/entities/config/ui/config-provider";
import {
  LICENSE_STATUS_TEXT,
  licensePeriod,
  licenseStateTag,
} from "@/entities/license/domain/rules/license-status";
import { ContactOpsMill } from "@/entities/license/ui/contact-opsmill";
import { EnterpriseFeatures } from "@/entities/license/ui/enterprise-features";
import { ExternalLink } from "@/entities/license/ui/external-link";
import { useLicense } from "@/entities/license/ui/hooks/use-license";
import { LicenseEditionCard } from "@/entities/license/ui/license-edition-card";

const LICENSE_AGREEMENT_URL = "https://opsmill.com/legal";

const TONE_VARIANT = {
  success: "green",
  warning: "warning",
  neutral: "gray",
} as const;

/** The license of a deployment that needs one: its status, its dates, the deployment ID and what Infrahub Enterprise adds. */
export function LicenseStatus() {
  const { license, deploymentId, formatDay, timezone } = useLicense();
  const config = useConfig();

  if (license === null || deploymentId === null) {
    return null;
  }

  const tag = licenseStateTag(license);
  const period = licensePeriod(license, formatDay, { now: new Date(), timezone });

  return (
    <Col className="gap-6">
      <LicenseEditionCard
        edition={`Infrahub ${capitalizeFirstLetter(config.installation_type)}`}
        badge={<Badge variant={TONE_VARIANT[tag.tone]}>{tag.label}</Badge>}
        action={
          <ExternalLink href={LICENSE_AGREEMENT_URL}>
            {LICENSE_STATUS_TEXT.agreementLink}
          </ExternalLink>
        }
      >
        <Separator />

        {period?.start && <InfoRow label={LICENSE_STATUS_TEXT.startDate} value={period.start} />}
        {period?.end && (
          <InfoRow
            label={LICENSE_STATUS_TEXT.endDate}
            value={`${period.end.day} (${period.end.timing})`}
          />
        )}
        <InfoRow label={LICENSE_STATUS_TEXT.deploymentId} value={deploymentId} isCopyable />

        {tag.note && (
          <>
            <Separator />
            <p className="text-foreground-muted text-sm">{tag.note}</p>
          </>
        )}
      </LicenseEditionCard>

      <EnterpriseFeatures />

      <ContactOpsMill />
    </Col>
  );
}
