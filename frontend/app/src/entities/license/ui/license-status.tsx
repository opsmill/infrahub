import { Meter } from "@infrahub/ui";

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

// shortcut: placeholder address, replace it with the published license agreement before release.
const LICENSE_AGREEMENT_URL = "https://example.com/infrahub-license-agreement";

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
        {period && (
          <Col className="gap-3">
            <dl className="grid grid-cols-2 gap-4 sm:max-w-md">
              {period.start !== null && (
                <div>
                  <dt className="text-foreground-muted text-xs">{LICENSE_STATUS_TEXT.startDate}</dt>
                  <dd className="font-medium text-sm">{period.start}</dd>
                </div>
              )}
              {period.end !== null && (
                <div>
                  <dt className="text-foreground-muted text-xs">{LICENSE_STATUS_TEXT.endDate}</dt>
                  <dd className="font-medium text-sm">{period.end.day}</dd>
                </div>
              )}
            </dl>
            {period.end !== null &&
              (period.progress === null ? (
                <p className="font-medium text-accent text-sm">{period.end.timing}</p>
              ) : (
                <Meter
                  aria-label={LICENSE_STATUS_TEXT.period}
                  value={period.progress.elapsedMs}
                  maxValue={period.progress.lengthMs}
                  valueLabel={period.end.timing}
                />
              ))}
          </Col>
        )}

        {tag.note && <p className="text-foreground-muted text-sm">{tag.note}</p>}

        <Separator />

        <InfoRow label={LICENSE_STATUS_TEXT.deploymentId} value={deploymentId} isCopyable />
      </LicenseEditionCard>

      <EnterpriseFeatures />

      <ContactOpsMill />
    </Col>
  );
}
