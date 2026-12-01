import React from "react";
import { createPortal } from "react-dom";

import { SCENARIOS } from "./data";
import type { TabVariant } from "./relationship-table";
import { TabPage } from "./tab-page";

const VARIANTS: TabVariant[] = [
  { name: "Info button + row menu", relationship: "info-button" },
  { name: "Labeled button", relationship: "labeled-button" },
  { name: "Info in the tab", relationship: "tab-button" },
  { name: "Relationship name in toolbar", relationship: "toolbar-title" },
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
.proto-picker.proto-picker-data { bottom: 64px; }
.proto-picker { width: max-content; max-width: calc(100vw - 32px); }
.proto-picker-item, .proto-picker-label { white-space: nowrap; }
.proto-picker-label {
  padding: 0 8px 0 10px;
  color: rgba(255, 255, 255, 0.4);
}
`;

function initialIndex(param: string, length: number) {
  const v = Number.parseInt(new URLSearchParams(window.location.search).get(param) ?? "", 10);
  return v >= 1 && v <= length ? v - 1 : 0;
}

function setParam(param: string, index: number) {
  const url = new URL(window.location.href);
  url.searchParams.set(param, String(index + 1));
  window.history.replaceState(window.history.state, "", url);
}

function Picker({
  items,
  current,
  onChange,
  label,
  prefix,
  className,
}: {
  items: string[];
  current: number;
  onChange: (i: number) => void;
  label: string;
  prefix?: string;
  className?: string;
}) {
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
      className={className ? `proto-picker ${className}` : "proto-picker"}
      aria-label={label}
      data-react-aria-top-layer="true"
    >
      <style>{PICKER_CSS}</style>
      <span ref={highlightRef} className="proto-picker-highlight" aria-hidden="true" />
      {prefix && <span className="proto-picker-label">{prefix}</span>}
      {items.map((name, i) => (
        <button
          key={name}
          type="button"
          ref={(el) => {
            itemRefs.current[i] = el;
          }}
          className="proto-picker-item"
          data-active={i === current ? "" : undefined}
          aria-current={i === current ? "true" : undefined}
          onClick={() => onChange(i)}
        >
          {name}
        </button>
      ))}
    </nav>,
    document.body
  );
}

function RelationshipTabMetadataProto() {
  const [current, setCurrent] = React.useState(() => initialIndex("v", VARIANTS.length));
  const [scenarioIndex, setScenarioIndex] = React.useState(() =>
    initialIndex("data", SCENARIOS.length)
  );

  const select = (i: number) => {
    if (i < 0 || i >= VARIANTS.length) return;
    setCurrent(i);
    setParam("v", i);
  };

  const selectScenario = (i: number) => {
    setScenarioIndex(i);
    setParam("data", i);
  };

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (e.defaultPrevented) return;
      if (
        target.closest(
          '[role="listbox"],[role="grid"],[role="dialog"],[role="group"],[role="menu"]'
        )
      )
        return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const num = Number.parseInt(e.key, 10);
      if (num >= 1 && num <= VARIANTS.length) select(num - 1);
      else if (e.key === "ArrowRight") select((current + 1) % VARIANTS.length);
      else if (e.key === "ArrowLeft") select((current - 1 + VARIANTS.length) % VARIANTS.length);
      else if (e.key === "ArrowDown") selectScenario((scenarioIndex + 1) % SCENARIOS.length);
      else if (e.key === "ArrowUp")
        selectScenario((scenarioIndex - 1 + SCENARIOS.length) % SCENARIOS.length);
      else return;
      e.preventDefault();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  const variant = VARIANTS[current] ?? VARIANTS[0]!;
  const scenario = SCENARIOS[scenarioIndex] ?? SCENARIOS[0]!;

  return (
    <>
      <TabPage key={current} variant={variant} scenario={scenario} />
      <Picker
        items={SCENARIOS.map((item) => item.name)}
        current={scenarioIndex}
        onChange={selectScenario}
        label="Data case"
        prefix="Data case"
        className="proto-picker-data"
      />
      <Picker
        items={VARIANTS.map((item) => item.name)}
        current={current}
        onChange={select}
        label="Prototype variants"
      />
    </>
  );
}

export const Component = RelationshipTabMetadataProto;
