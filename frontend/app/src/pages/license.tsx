import Content from "@/shared/components/layout/content";
import { useTitle } from "@/shared/hooks/useTitle";

import { useConfig } from "@/entities/config/ui/config-provider";
import { LICENSE_STATUS_TEXT } from "@/entities/license/domain/rules/license-status";
import { CommunityLicense } from "@/entities/license/ui/community-license";
import { LicenseStatus } from "@/entities/license/ui/license-status";

const COMMUNITY_EDITION = "community";

function LicensePage() {
  useTitle(LICENSE_STATUS_TEXT.pageTitle);
  const config = useConfig();

  return (
    <Content.Card>
      <Content.CardTitle title={LICENSE_STATUS_TEXT.pageTitle} />

      <div className="mx-auto w-full max-w-5xl px-5 py-8">
        {config.installation_type === COMMUNITY_EDITION ? <CommunityLicense /> : <LicenseStatus />}
      </div>
    </Content.Card>
  );
}

export const Component = LicensePage;
