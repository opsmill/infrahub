import { ChevronDownIcon } from "lucide-react";
import React from "react";

import { classNames } from "@/shared/utils/common";

import { type Given, givesSomething, type LineageValue } from "./data";
import { NodeList } from "./metadata";

export const DEVICE_KIND = "InfraDevice";
export const OBJECT_LABEL = "Owner and source of each device object";
export const FIELD_LABEL = "Given to devices";

type Kind = "owners" | "sources";
export type Level = "field" | "object";

export type FoldProps = { given: Given; level: Level };

const STATE_TEXT = {
  field: {
    owners: { inherit: "Same owner as object", none: "No owner" },
    sources: { inherit: "Same source as object", none: "No source" },
  },
  object: {
    owners: { inherit: "Each device keeps its own owner", none: "No owner" },
    sources: { inherit: "Each device keeps its own source", none: "No source" },
  },
} as const;

const COUNT_TEXT = {
  owners: { one: "owner", none: "No owner", unset: "Owner not set" },
  sources: { one: "source", none: "No source", unset: "Source not set" },
} as const;

const columnLabel = (value: LineageValue, kind: Kind) => {
  const isPlural = value.nodes.length > 1;
  if (kind === "owners") return isPlural ? "Owners" : "Owner";
  return isPlural ? "Sources" : "Source";
};

function countText(value: LineageValue, kind: Kind, level: Level) {
  const text = COUNT_TEXT[kind];
  if (value.state === "inherit") return level === "object" ? text.unset : null;
  if (value.state === "none") return text.none;
  return `${value.nodes.length} ${text.one}${value.nodes.length > 1 ? "s" : ""}`;
}

function useFold() {
  const [isOpen, setIsOpen] = React.useState(false);
  const id = React.useId();
  return { isOpen, id, toggle: () => setIsOpen((open) => !open) };
}

function Chevron({ isOpen, className }: { isOpen: boolean; className?: string }) {
  return (
    <ChevronDownIcon
      aria-hidden="true"
      className={classNames(
        "size-3.5 shrink-0 text-foreground-muted transition-transform duration-250 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none",
        isOpen && "rotate-180",
        className
      )}
    />
  );
}

/** How the two counts are split; the prototype switches it per version. */
export type Separator = "and" | "ampersand" | "plus" | "slash" | NameStyle;
type NameStyle = "keyValue" | "bubble" | "colon";
export const SeparatorContext = React.createContext<Separator>("keyValue");

const NAME_STYLES: NameStyle[] = ["keyValue", "bubble", "colon"];

const OBJECT_TRIGGER_LABEL = "Device object";

const JOINER: Record<Exclude<Separator, NameStyle>, string> = {
  and: "and",
  ampersand: "&",
  plus: "+",
  slash: "/",
};

/** "No owner" reads as 0 owners; a device object value the profile does not set reads "not set". */
function keyValueText(value: LineageValue, level: Level) {
  if (value.state === "none") return "0";
  if (value.state === "inherit") return level === "object" ? "not set" : null;
  return String(value.nodes.length);
}

function NameValue({ name, text, style }: { name: string; text: string; style: NameStyle }) {
  const isNumber = text !== "not set";
  if (!isNumber) {
    return (
      <span className="whitespace-nowrap text-foreground-muted">
        {name} {text}
      </span>
    );
  }

  switch (style) {
    case "keyValue":
      return (
        <span className="whitespace-nowrap">
          <span className="text-foreground-muted">{name}</span>{" "}
          <span className="font-medium text-foreground tabular-nums">{text}</span>
        </span>
      );
    case "bubble":
      return (
        <span className="inline-flex items-center gap-1 whitespace-nowrap">
          <span className="text-foreground-muted">{name}</span>
          <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-content px-1 font-medium text-[11px] text-foreground tabular-nums ring-1 ring-border ring-inset">
            {text}
          </span>
        </span>
      );
    case "colon":
      return (
        <span className="whitespace-nowrap">
          <span className="text-foreground-muted">{name}:</span>{" "}
          <span className="text-foreground tabular-nums">{text}</span>
        </span>
      );
  }
}

function NameValues({ given, level, style }: FoldProps & { style: NameStyle }) {
  const pairs = (
    [
      ["owners", given.owners],
      ["sources", given.sources],
    ] as const
  ).flatMap(([kind, value]) => {
    const text = keyValueText(value, level);
    return text === null ? [] : [{ name: columnLabel(value, kind), text }];
  });

  return (
    <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-0.5">
      {pairs.map(({ name, text }, index) => (
        <React.Fragment key={name}>
          {style === "keyValue" && index > 0 && (
            <span aria-hidden="true" className="-mx-1 h-3 w-px bg-border-strong" />
          )}
          <NameValue name={name} text={text} style={style} />
        </React.Fragment>
      ))}
    </span>
  );
}

/** One run of text, so the words keep normal spacing and wrap like a sentence. */
function Counts({ given, level }: FoldProps) {
  const separator = React.useContext(SeparatorContext);
  const stateStyle = React.useContext(StateStyleContext);

  if (stateStyle !== "current") {
    return <StatePairs given={given} level={level} style={stateStyle} />;
  }

  if (NAME_STYLES.includes(separator as NameStyle)) {
    return <NameValues given={given} level={level} style={separator as NameStyle} />;
  }

  const parts = [
    countText(given.owners, "owners", level),
    countText(given.sources, "sources", level),
  ].filter(Boolean);
  return (
    <span className="text-foreground tabular-nums">
      {parts.map((part, index) => (
        <React.Fragment key={part}>
          {index > 0 && (
            <span className="text-foreground-muted">
              {" "}
              {JOINER[separator as keyof typeof JOINER]}{" "}
            </span>
          )}
          {/* "2 owners and no source", not "and No source". */}
          <span className="whitespace-nowrap">{index > 0 ? part!.toLowerCase() : part}</span>
        </React.Fragment>
      ))}
    </span>
  );
}

/** How "not set" (null) and "cleared" (empty list) read; the prototype switches it per version. */
export type StateStyle = "current" | "words" | "actions" | "changesOnly";
export const StateStyleContext = React.createContext<StateStyle>("current");

const KINDS: Kind[] = ["owners", "sources"];
const NOUN = {
  owners: { one: "owner", many: "owners", cleared: "owners" },
  sources: { one: "source", many: "sources", cleared: "source" },
} as const;
const nounFor = (kind: Kind, count: number) => (count === 1 ? NOUN[kind].one : NOUN[kind].many);
const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The open card's text for a value the profile does not list; a device can still set its own. */
const STATE_SENTENCE = {
  field: {
    owners: { inherit: "Same as device object", none: "Gives no owner" },
    sources: { inherit: "Same as device object", none: "Gives no source" },
  },
  object: {
    owners: { inherit: "Each device keeps its own", none: "Gives no owner" },
    sources: { inherit: "Each device keeps its own", none: "Gives no source" },
  },
} as const;

type PairProps = { value: LineageValue; kind: Kind; level: Level };

/** "Owners 5", "Owners removed", "Source same as object" or "Source unchanged". */
function WordPair({ value, kind, level }: PairProps) {
  const count = value.nodes.length;
  switch (value.state) {
    case "own":
      return (
        <span className="whitespace-nowrap">
          <span className="text-foreground-muted">{capitalize(nounFor(kind, count))}</span>{" "}
          <span className="font-medium text-foreground tabular-nums">{count}</span>
        </span>
      );
    case "none":
      return (
        <span className="whitespace-nowrap">
          <span className="text-foreground-muted">{capitalize(NOUN[kind].cleared)}</span>{" "}
          <span className="font-medium text-foreground">removed</span>
        </span>
      );
    case "inherit":
      return (
        <span className="whitespace-nowrap text-foreground-muted">
          {capitalize(NOUN[kind].one)} {level === "field" ? "same as object" : "unchanged"}
        </span>
      );
  }
}

/** "Sets 5 owners", "Removes source", "Source follows object" or "Keeps device source". */
function ActionPair({ value, kind, level }: PairProps) {
  const count = value.nodes.length;
  switch (value.state) {
    case "own":
      return (
        <span className="whitespace-nowrap">
          <span className="text-foreground-muted">Sets</span>{" "}
          <span className="font-medium text-foreground tabular-nums">{count}</span>{" "}
          <span className="text-foreground-muted">{nounFor(kind, count)}</span>
        </span>
      );
    case "none":
      return (
        <span className="whitespace-nowrap">
          <span className="font-medium text-foreground">Removes</span>{" "}
          <span className="text-foreground-muted">{NOUN[kind].cleared}</span>
        </span>
      );
    case "inherit":
      return (
        <span className="whitespace-nowrap text-foreground-muted">
          {level === "field"
            ? `${capitalize(NOUN[kind].one)} follows object`
            : `Keeps device ${NOUN[kind].one}`}
        </span>
      );
  }
}

/** Kinds the version shows: "Only changes" leaves out the values the profile does not set. */
function shownKinds(given: Given, style: StateStyle) {
  if (style !== "changesOnly") return KINDS;
  return KINDS.filter((kind) => given[kind].state !== "inherit");
}

function StatePair({ style, ...props }: PairProps & { style: StateStyle }) {
  switch (style) {
    case "words":
      return <NoneUnchangedPair {...props} />;
    case "actions":
      return <ActionPair {...props} />;
    default:
      return <WordPair {...props} />;
  }
}

/** "Owners 5", "Owner none" or "Owner unchanged": the same name-then-value order for every state. */
function NoneUnchangedPair({ value, kind }: PairProps) {
  const count = value.nodes.length;
  switch (value.state) {
    case "own":
      return (
        <span className="whitespace-nowrap">
          <span className="text-foreground-muted">{capitalize(nounFor(kind, count))}</span>{" "}
          <span className="font-medium text-foreground tabular-nums">{count}</span>
        </span>
      );
    case "none":
      return (
        <span className="whitespace-nowrap">
          <span className="text-foreground-muted">{capitalize(NOUN[kind].one)}</span>{" "}
          <span className="font-medium text-foreground">none</span>
        </span>
      );
    case "inherit":
      return (
        <span className="whitespace-nowrap text-foreground-muted">
          {capitalize(NOUN[kind].one)} unchanged
        </span>
      );
  }
}

/** Open-card text for State words: "none" is a value the profile sets, "unchanged" means it sets nothing. */
const NONE_UNCHANGED_TEXT = {
  field: { inherit: "Unchanged: same as device object", none: "None" },
  object: { inherit: "Unchanged: each device keeps its own", none: "None" },
} as const;

function StatePairs({ given, level, style }: FoldProps & { style: StateStyle }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-0.5">
      {shownKinds(given, style).map((kind, index) => (
        <React.Fragment key={kind}>
          {index > 0 && <span aria-hidden="true" className="-mx-1 h-3 w-px bg-border-strong" />}
          <StatePair value={given[kind]} kind={kind} level={level} style={style} />
        </React.Fragment>
      ))}
    </span>
  );
}

function columnHeading(value: LineageValue, kind: Kind, level: Level, style: StateStyle) {
  if (style !== "actions") return columnLabel(value, kind);
  const count = value.nodes.length;
  switch (value.state) {
    case "own":
      return `Sets ${nounFor(kind, count)}`;
    case "none":
      return `Removes ${NOUN[kind].cleared}`;
    case "inherit":
      return level === "field"
        ? `${capitalize(NOUN[kind].one)} follows object`
        : `Keeps device ${NOUN[kind].one}`;
  }
}

function ColumnBody({ value, kind, level, style }: PairProps & { style: StateStyle }) {
  if (value.state === "own") return <NodeList nodes={value.nodes} />;
  if (style === "current") {
    return <span className="text-foreground-muted">{STATE_TEXT[level][kind][value.state]}</span>;
  }
  if (style === "words") {
    return (
      <span className={value.state === "none" ? "text-foreground" : "text-foreground-muted"}>
        {NONE_UNCHANGED_TEXT[level][value.state]}
      </span>
    );
  }
  return (
    <span className={value.state === "none" ? "text-foreground" : "text-foreground-muted"}>
      {STATE_SENTENCE[level][kind][value.state]}
    </span>
  );
}

/** How the device object's label sits before its counts; the prototype switches it per version. */
export type ObjectLabelStyle = "current" | "title" | "colon" | "line" | "stacked";
export const ObjectLabelStyleContext = React.createContext<ObjectLabelStyle>("title");

function ObjectLabel() {
  const style = React.useContext(ObjectLabelStyleContext);
  switch (style) {
    case "current":
      return <span className="text-foreground-muted">{OBJECT_TRIGGER_LABEL}</span>;
    case "title":
      return <span className="mr-1.5 font-medium text-foreground">{OBJECT_TRIGGER_LABEL}</span>;
    case "colon":
      return <span className="text-foreground-muted">{OBJECT_TRIGGER_LABEL}:</span>;
    case "line":
      return (
        <>
          <span className="font-medium text-foreground">{OBJECT_TRIGGER_LABEL}</span>
          <span aria-hidden="true" className="mx-1 h-3.5 w-px bg-border-strong" />
        </>
      );
    case "stacked":
      // basis-full puts the counts on their own line under the label.
      return <span className="basis-full font-medium text-foreground">{OBJECT_TRIGGER_LABEL}</span>;
  }
}

/** A field's trigger shows only the counts; the device object's trigger adds its label. */
function TriggerText({ given, level }: FoldProps) {
  return (
    <>
      {level === "object" ? <ObjectLabel /> : <span className="sr-only">{FIELD_LABEL}</span>}
      <Counts given={given} level={level} />
    </>
  );
}

function Column({
  value,
  kind,
  level,
  className,
}: PairProps & {
  className?: string;
}) {
  const style = React.useContext(StateStyleContext);
  return (
    <div className={classNames("flex min-w-0 flex-col gap-1", className)}>
      <dt className="text-foreground-muted text-xs">{columnHeading(value, kind, level, style)}</dt>
      <dd className="min-w-0">
        <ColumnBody value={value} kind={kind} level={level} style={style} />
      </dd>
    </div>
  );
}

/** Owners on the left, source on the right, with a divider between them. */
function Columns({ given, level, divider }: FoldProps & { divider: string }) {
  const style = React.useContext(StateStyleContext);
  const kinds = shownKinds(given, style);
  return (
    <dl
      className={classNames(
        "grid grid-cols-1 divide-y text-sm sm:divide-x sm:divide-y-0",
        kinds.length > 1 && "sm:grid-cols-2",
        divider
      )}
    >
      {kinds.map((kind) => (
        <Column key={kind} value={given[kind]} kind={kind} level={level} className="p-3" />
      ))}
    </dl>
  );
}

// One curve and duration for the wrapper's width, the card's height and the chevron, so they move as one.
const EXPAND_MOTION =
  "duration-250 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none";
const WRAPPER_RADIUS = 12;

/** How far the grey wrapper is clipped from the right while closed, so it is only the trigger's pill. */
function useClosedInset() {
  const containerRef = React.useRef<HTMLDivElement>(null);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const [inset, setInset] = React.useState<number | null>(null);

  React.useLayoutEffect(() => {
    const container = containerRef.current;
    const trigger = triggerRef.current;
    if (!container || !trigger) return;
    const update = () => setInset(Math.max(0, container.offsetWidth - trigger.offsetWidth));
    update();
    const observer = new ResizeObserver(update);
    observer.observe(container);
    observer.observe(trigger);
    return () => observer.disconnect();
  }, []);

  return { containerRef, triggerRef, inset };
}

/**
 * Closed, the trigger is a grey pill; open, the grey widens to the full row and wraps the white card
 * with a 4px border. The grey shows on hover and while open, the same for a field and the device object.
 */
export function TrayFold({ given, level }: FoldProps) {
  const style = React.useContext(StateStyleContext);
  if (style === "changesOnly" && !givesSomething(given)) return <UnchangedLine />;
  return <OpenableTray given={given} level={level} />;
}

/** "Only changes": the device object strip has nothing to open when the profile sets nothing on it. */
function UnchangedLine() {
  return (
    <p className="py-1.5 text-xs">
      <span className="mr-1.5 font-medium text-foreground">{OBJECT_TRIGGER_LABEL}</span>
      <span className="text-foreground-muted">Each device keeps its own owner and source</span>
    </p>
  );
}

function OpenableTray({ given, level }: FoldProps) {
  const fold = useFold();
  const { containerRef, triggerRef, inset } = useClosedInset();

  const clipPath =
    fold.isOpen || inset === null
      ? `inset(0 0 0 0 round ${WRAPPER_RADIUS}px)`
      : `inset(0 ${inset}px 0 0 round ${WRAPPER_RADIUS}px)`;

  return (
    <div
      ref={containerRef}
      className={classNames(
        "group/tray relative isolate flex max-w-full flex-col",
        // Pulls the trigger text back in line with the text above it.
        "-ml-2.5 w-[calc(100%+0.625rem)]"
      )}
    >
      <div
        aria-hidden="true"
        style={{ clipPath }}
        className={classNames(
          "pointer-events-none absolute inset-0 rounded-xl bg-content-strong transition-[clip-path,opacity]",
          EXPAND_MOTION,
          fold.isOpen && inset !== null
            ? "opacity-100"
            : "opacity-0 group-has-[>button:hover]/tray:opacity-100"
        )}
      />
      <button
        ref={triggerRef}
        type="button"
        aria-expanded={fold.isOpen}
        aria-controls={fold.id}
        onClick={fold.toggle}
        className="group/trigger relative flex w-fit max-w-full flex-wrap items-center gap-x-1.5 gap-y-0.5 rounded-xl px-2.5 py-1.5 text-left text-xs focus-visible:outline-2 focus-visible:outline-ring"
      >
        <TriggerText given={given} level={level} />
        <Chevron isOpen={fold.isOpen} className="group-hover/trigger:text-foreground" />
      </button>
      {/* Animating grid rows from 0fr to 1fr opens the card to its own height. */}
      <div
        id={fold.id}
        inert={!fold.isOpen}
        className={classNames(
          "relative grid transition-[grid-template-rows,opacity]",
          EXPAND_MOTION,
          fold.isOpen ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0"
        )}
      >
        <div className="min-h-0 overflow-hidden">
          {/* rounded-lg inside the wrapper's rounded-xl at 4px keeps the corners concentric. */}
          <div className="px-1 pb-1">
            <div className="overflow-hidden rounded-lg border border-border bg-content">
              <Columns given={given} level={level} divider="divide-border" />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
