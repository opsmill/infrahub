import { Separator } from "@/shared/components/aria/separator";
import { Col } from "@/shared/components/container";
import { InfoRow } from "@/shared/components/display/info-row";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { Badge } from "@/shared/components/ui/badge";
import { capitalizeFirstLetter } from "@/shared/utils/string";

import { useConfig } from "@/entities/config/ui/config-provider";
import { ContactOpsMill } from "@/entities/license/ui/contact-opsmill";
import { EnterpriseFeatures } from "@/entities/license/ui/enterprise-features";
import { ExternalLink } from "@/entities/license/ui/external-link";
import { useLicenseWithClock } from "@/entities/license/ui/hooks/use-license";
import { LicenseEditionCard } from "@/entities/license/ui/license-edition-card";
import {
  LICENSE_STATUS_TEXT,
  licensePeriod,
  licenseStateTag,
} from "@/entities/license/ui/license-presentation";

const LICENSE_AGREEMENT_URL = "https://opsmill.com/legal";

const TONE_VARIANT = {
  success: "green",
  danger: "red",
  neutral: "gray",
} as const;

/** The license of a deployment that needs one: its status, its dates, the deployment ID and what Infrahub Enterprise adds. */
export function LicenseStatus() {
  return (
    <Col className="gap-6">
      <LicenseDetails />
      <EnterpriseFeatures />
      <ContactOpsMill />
    </Col>
  );
}

function LicenseDetails() {
  const { license, deploymentId, formatDay, clock, isPending, isError, isFetching, refetch } =
    useLicenseWithClock();
  const config = useConfig();

  if (isPending) return <p role="status">Loading license details…</p>;

  if (license === null || deploymentId === null) {
    return (
      <RetryNotice
        message={isError ? "Could not load license details." : "License details are unavailable."}
        isRetrying={isFetching}
        onRetry={() => refetch()}
      />
    );
  }

  const tag = licenseStateTag(license);
  const period = licensePeriod(license, formatDay, clock);

  return (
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
          value={period.end.timing ? `${period.end.day} (${period.end.timing})` : period.end.day}
        />
      )}
      <InfoRow label={LICENSE_STATUS_TEXT.deploymentId} value={deploymentId} isCopyable />

      {tag.note && (
        <>
          <Separator />
          <p className="text-foreground-muted text-sm">{tag.note}</p>
        </>
      )}
      {isError && (
        <RetryNotice
          message="Could not refresh license details."
          isRetrying={isFetching}
          onRetry={() => refetch()}
        />
      )}
    </LicenseEditionCard>
  );
}
