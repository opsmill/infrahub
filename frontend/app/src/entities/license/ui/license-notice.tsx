import { TriangleAlertIcon } from "lucide-react";
import type { Ref } from "react";

import { Link } from "@/shared/components/ui/link";
import { Notice } from "@/shared/components/ui/notice";
import { classNames } from "@/shared/utils/common";

import type { LicenseNotice as LicenseNoticeContent } from "@/entities/license/domain/rules/license-banner";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

interface LicenseNoticeProps {
  notice: LicenseNoticeContent;
  className?: string;
  ref?: Ref<HTMLDivElement>;
}

export function LicenseNotice({ notice, className, ref }: LicenseNoticeProps) {
  const href = useAppHref();
  const { message, link, tone } = notice;

  return (
    <Notice
      ref={ref}
      role="region"
      aria-label="License notice"
      variant={tone}
      icon={TriangleAlertIcon}
      className={classNames("border text-foreground", className)}
    >
      <p>
        {message}
        {link && (
          <>
            {" "}
            <Link to={href(link.href)} {...newTabProps(link.href)}>
              {link.label}
            </Link>
          </>
        )}
      </p>
    </Notice>
  );
}

// A web page opens in a new tab, so the viewer keeps their place in Infrahub; a mail link opens the mail client.
function newTabProps(href: string) {
  return /^mailto:/i.test(href) ? {} : { target: "_blank", rel: "noreferrer" };
}
