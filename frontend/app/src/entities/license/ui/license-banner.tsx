import { licenseNotice } from "@/entities/license/domain/rules/license-banner";
import { useLicense } from "@/entities/license/ui/hooks/use-license";
import { LicenseNotice } from "@/entities/license/ui/license-notice";

// Pages sized from the viewport height subtract this, because the banner takes space above the header.
export const LICENSE_BANNER_HEIGHT_VARIABLE = "--license-banner-height";

export function LicenseBanner() {
  const { license, formatDay } = useLicense();

  const notice = license === null ? null : licenseNotice(license, formatDay);
  if (notice === null) {
    return null;
  }

  return (
    <LicenseNotice notice={notice} className="shrink-0 rounded-2xl" ref={publishBannerHeight} />
  );
}

function publishBannerHeight(banner: HTMLDivElement) {
  const rootStyle = document.documentElement.style;
  const observer = new ResizeObserver(() => {
    rootStyle.setProperty(LICENSE_BANNER_HEIGHT_VARIABLE, `${spaceTaken(banner)}px`);
  });
  observer.observe(banner);

  return () => {
    observer.disconnect();
    rootStyle.removeProperty(LICENSE_BANNER_HEIGHT_VARIABLE);
  };
}

// The gap the layout puts after the banner is also space the page body loses.
function spaceTaken(banner: HTMLElement): number {
  const gap = banner.parentElement
    ? Number.parseFloat(getComputedStyle(banner.parentElement).rowGap)
    : 0;
  return banner.offsetHeight + (Number.isNaN(gap) ? 0 : gap);
}
