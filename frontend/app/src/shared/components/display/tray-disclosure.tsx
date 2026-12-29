import { ChevronDownIcon } from "lucide-react";
import React from "react";
import { Button, Disclosure, DisclosurePanel } from "react-aria-components";

import { classNames } from "@/shared/utils/common";

const TRAY_RADIUS_PX = 12;

// The same duration and curve as the height of the panel, so the tray, the panel and the chevron move as one.
const TRAY_MOTION = "duration-200 ease-out motion-reduce:transition-none";

interface TrayDisclosureProps {
  trigger: React.ReactNode;
  children: React.ReactNode;
}

/** A disclosure whose trigger is a pill as wide as its text, which widens into a tray around the panel when open. */
export function TrayDisclosure({ trigger, children }: TrayDisclosureProps) {
  const { trayRef, triggerRef, closedInset } = useClosedInset();

  return (
    // The negative margin puts the text of the trigger in line with the text above the tray.
    <Disclosure ref={trayRef} className="group/tray relative isolate -mx-2.5 flex flex-col">
      {({ isExpanded }) => (
        <>
          <div
            aria-hidden
            style={{ clipPath: getTrayClipPath(isExpanded ? 0 : closedInset) }}
            className={classNames(
              // biome-ignore lint/nursery/noTailwindArbitraryValue: no-utility: a transition property list is not a design value; the timing is already tokenised
              "pointer-events-none absolute inset-0 rounded-xl bg-content-strong transition-[clip-path,opacity]",
              TRAY_MOTION,
              isExpanded
                ? "opacity-100"
                : "opacity-0 group-has-[>button[data-hovered]]/tray:opacity-100"
            )}
          />
          <Button
            ref={triggerRef}
            slot="trigger"
            className="group/trigger relative flex w-fit max-w-full cursor-pointer flex-wrap items-center gap-x-1.5 gap-y-0.5 rounded-xl px-2.5 py-1.5 text-left text-xs outline-hidden data-focus-visible:ring-2 data-focus-visible:ring-ring-halo"
          >
            {trigger}
            <ChevronDownIcon
              aria-hidden
              className={classNames(
                "size-3.5 shrink-0 text-foreground-muted transition-transform group-data-hovered/trigger:text-foreground",
                TRAY_MOTION,
                isExpanded && "rotate-180"
              )}
            />
          </Button>
          <DisclosurePanel className="disclosure-panel-motion relative">
            <div className="px-1 pb-1">
              <div className="overflow-hidden rounded-lg border border-border bg-content">
                {children}
              </div>
            </div>
          </DisclosurePanel>
        </>
      )}
    </Disclosure>
  );
}

function getTrayClipPath(rightInset: number | null) {
  return `inset(0 ${rightInset ?? 0}px 0 0 round ${TRAY_RADIUS_PX}px)`;
}

/** How far the tray is cut from the right while it is closed, so that only the pill of the trigger shows. */
function useClosedInset() {
  const trayRef = React.useRef<HTMLDivElement>(null);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const [closedInset, setClosedInset] = React.useState<number | null>(null);

  React.useLayoutEffect(() => {
    const tray = trayRef.current;
    const triggerElement = triggerRef.current;
    if (!tray || !triggerElement) return;

    const measure = () => {
      setClosedInset(Math.max(0, tray.offsetWidth - triggerElement.offsetWidth));
    };
    measure();

    const observer = new ResizeObserver(measure);
    observer.observe(tray);
    observer.observe(triggerElement);
    return () => observer.disconnect();
  }, []);

  return { trayRef, triggerRef, closedInset };
}
