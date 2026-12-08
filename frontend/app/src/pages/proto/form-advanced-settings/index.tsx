import { Sheet } from "@infrahub/ui";
import React from "react";
import { createPortal } from "react-dom";
import { toast } from "react-toastify";

import { SlideOverTitle } from "@/shared/components/display/slide-over";
import Content from "@/shared/components/layout/content";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { ObjectItemsHeader } from "@/entities/nodes/object/ui/object-items-header";
import { ObjectsManager } from "@/entities/nodes/object/ui/objects-manager";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { FormKindContext, PROFILE_KIND, TEMPLATE_KIND, type VariantProps } from "./shared";
import { VariantDeviceMetadata } from "./variant-start";

const VARIANTS: Array<{
  name: string;
  kind: string;
  Component: (props: VariantProps) => React.ReactNode;
  width?: number;
}> = [
  { name: "Profile", kind: PROFILE_KIND, Component: VariantDeviceMetadata },
  { name: "Template", kind: TEMPLATE_KIND, Component: VariantDeviceMetadata },
  { name: "Device", kind: "InfraDevice", Component: VariantDeviceMetadata },
];

const PICKER_CSS = `
.proto-picker {
  position: fixed;
  bottom: 24px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 2147483647;
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px;
  border-radius: 999px;
  background: rgba(10, 10, 10, 0.82);
  -webkit-backdrop-filter: blur(12px) saturate(1.4);
  backdrop-filter: blur(12px) saturate(1.4);
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.08) inset,
    0 8px 24px rgba(0, 0, 0, 0.24),
    0 2px 6px rgba(0, 0, 0, 0.12);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 13px;
  line-height: 1;
  -webkit-font-smoothing: antialiased;
  user-select: none;
  -webkit-user-select: none;
}
.proto-picker-highlight {
  position: absolute;
  top: 4px;
  left: 0;
  height: 28px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.12);
  will-change: transform;
}
.proto-picker[data-ready] .proto-picker-highlight {
  transition:
    transform 250ms cubic-bezier(0.23, 1, 0.32, 1),
    width 250ms cubic-bezier(0.23, 1, 0.32, 1);
}
@media (prefers-reduced-motion: reduce) {
  .proto-picker[data-ready] .proto-picker-highlight { transition: none; }
}
.proto-picker-item {
  position: relative;
  display: flex;
  align-items: center;
  height: 28px;
  padding: 0 12px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: rgba(255, 255, 255, 0.55);
  font: inherit;
  cursor: pointer;
  transition: color 150ms ease-out;
}
.proto-picker-item:hover { color: rgba(255, 255, 255, 0.85); }
.proto-picker-item:active { transform: scale(0.97); }
.proto-picker-item:focus-visible {
  outline: 2px solid rgba(255, 255, 255, 0.4);
  outline-offset: 2px;
}
.proto-picker-item[data-active] { color: #fff; }
`;

function initialIndex() {
  const v = Number.parseInt(new URLSearchParams(window.location.search).get("v") ?? "", 10);
  return v >= 1 && v <= VARIANTS.length ? v - 1 : 0;
}

function Picker({ current, onChange }: { current: number; onChange: (i: number) => void }) {
  const navRef = React.useRef<HTMLElement>(null);
  const highlightRef = React.useRef<HTMLSpanElement>(null);
  const itemRefs = React.useRef<Array<HTMLButtonElement | null>>([]);

  React.useLayoutEffect(() => {
    const move = () => {
      const el = itemRefs.current[current];
      const hl = highlightRef.current;
      if (!el || !hl) return;
      hl.style.width = `${el.offsetWidth}px`;
      hl.style.transform = `translateX(${el.offsetLeft}px)`;
    };
    move();
    window.addEventListener("resize", move);
    return () => window.removeEventListener("resize", move);
  }, [current]);

  React.useEffect(() => {
    const id = requestAnimationFrame(() =>
      requestAnimationFrame(() => navRef.current?.setAttribute("data-ready", ""))
    );
    return () => cancelAnimationFrame(id);
  }, []);

  return createPortal(
    <nav
      ref={navRef}
      className="proto-picker"
      aria-label="Prototype variants"
      data-react-aria-top-layer="true"
    >
      <style>{PICKER_CSS}</style>
      <span ref={highlightRef} className="proto-picker-highlight" aria-hidden="true" />
      {VARIANTS.map((variant, i) => (
        <button
          key={variant.name}
          type="button"
          ref={(el) => {
            itemRefs.current[i] = el;
          }}
          className="proto-picker-item"
          data-active={i === current ? "" : undefined}
          aria-current={i === current ? "true" : undefined}
          onClick={() => onChange(i)}
        >
          {variant.name}
        </button>
      ))}
    </nav>,
    document.body
  );
}

function ProfileOwnershipProto() {
  const [current, setCurrent] = React.useState(initialIndex);
  const [isOpen, setIsOpen] = React.useState(true);

  const select = (i: number) => {
    if (i < 0 || i >= VARIANTS.length) return;
    setCurrent(i);
    const url = new URL(window.location.href);
    url.searchParams.set("v", String(i + 1));
    window.history.replaceState(window.history.state, "", url);
  };

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (e.defaultPrevented) return;
      if (
        target.closest(
          '[role="listbox"],[role="grid"],[role="radiogroup"],[role="group"],[role="combobox"],[role="tablist"],[role="menu"]'
        )
      )
        return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const num = Number.parseInt(e.key, 10);
      if (num >= 1 && num <= VARIANTS.length) select(num - 1);
      else if (e.key === "ArrowRight") select((current + 1) % VARIANTS.length);
      else if (e.key === "ArrowLeft") select((current - 1 + VARIANTS.length) % VARIANTS.length);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  const variant = VARIANTS[current] ?? VARIANTS[0]!;
  const Variant = variant.Component;
  const { schema } = useSchema(variant.kind, { throwIfNotFound: true });

  return (
    <>
      <Content.Card>
        <ObjectItemsHeader schema={schema} />
        <ObjectsManager schema={schema} />
      </Content.Card>

      <Sheet
        isOpen={isOpen}
        onOpenChange={setIsOpen}
        style={variant.width ? { width: variant.width } : undefined}
      >
        <SlideOverTitle
          schema={schema}
          currentObjectLabel="New"
          title={`Create ${schema.label}`}
          subtitle={schema.description}
        />
        <FormKindContext value={variant.kind}>
          <Variant
            key={current}
            onCancel={() => setIsOpen(false)}
            onSaved={() => {
              setIsOpen(false);
              toast(
                <Alert
                  type={ALERT_TYPES.SUCCESS}
                  message="Prototype: nothing is sent to the server."
                />,
                { toastId: "proto-form-advanced-settings" }
              );
            }}
          />
        </FormKindContext>
      </Sheet>

      {!isOpen && (
        <button
          type="button"
          className="fixed right-6 bottom-6 rounded-md bg-foreground px-3 py-2 text-background text-sm"
          onClick={() => setIsOpen(true)}
        >
          Open the form again
        </button>
      )}

      <Picker current={current} onChange={select} />
    </>
  );
}

export const Component = ProfileOwnershipProto;
