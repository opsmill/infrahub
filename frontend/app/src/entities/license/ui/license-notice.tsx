import { TriangleAlertIcon } from "lucide-react";
import type { Ref } from "react";

import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import type { LicenseNotice as LicenseNoticeContent } from "@/entities/license/domain/rules/license-banner";

interface LicenseNoticeProps {
  notice: LicenseNoticeContent;
  className?: string;
  ref?: Ref<HTMLElement>;
}

export function LicenseNotice({ notice, className, ref }: LicenseNoticeProps) {
  const { message, link } = notice;

  return (
    <section
      ref={ref}
      aria-label="License notice"
      className={classNames(
        "flex items-start gap-2 border border-warning-border bg-warning-surface px-3 py-2 text-foreground text-sm",
        className
      )}
    >
      <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />

      <p>
        {message}
        {link && (
          <>
            {" "}
            <Link to={link.href} {...newTabProps(link.href)}>
              {link.label}
            </Link>
          </>
        )}
      </p>
    </section>
  );
}

// A web page opens in a new tab, so the viewer keeps their place in Infrahub; a mail link opens the mail client.
function newTabProps(href: string) {
  return /^mailto:/i.test(href) ? {} : { target: "_blank", rel: "noreferrer" };
}
