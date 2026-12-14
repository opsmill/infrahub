import { Button, Sheet } from "@infrahub/ui";
import { useQuery } from "@tanstack/react-query";
import React from "react";
import { createPortal } from "react-dom";
import { toast } from "react-toastify";

import { graphqlClient } from "@/shared/api/graphql/client";
import { Row } from "@/shared/components/container";
import { SlideOverTitle } from "@/shared/components/display/slide-over";
import { DynamicField } from "@/shared/components/form/dynamic-form";
import type { DynamicFieldProps } from "@/shared/components/form/type";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormSubmit } from "@/shared/components/ui/form";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { ObjectItemsHeader } from "@/entities/nodes/object/ui/object-items-header";
import { ObjectsManager } from "@/entities/nodes/object/ui/objects-manager";
import { useGetObjectForEditing } from "@/entities/nodes/object/ui/queries/get-object-for-editing.query";
import type { NodeSchema } from "@/entities/schema/domain/model/schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { type Peer, SCENARIOS, type Scenario } from "./decisions";
import { EndpointField } from "./endpoint-field";

const KIND = "InfraInterfaceL3";
const FIELD = "connected_endpoint";
const EDITED = { device: "atl1-edge1", name: "Ethernet1" };

/** The edited interface, and the peer of its stored link with the HFID that names its device. */
function useEditedInterface() {
  const { currentBranch } = useCurrentBranch();
  return useQuery({
    queryKey: ["proto-link-permission", currentBranch.name],
    queryFn: async () => {
      const result = await graphqlClient.query<{
        [KIND]: {
          edges: Array<{ node: { id: string; [FIELD]: { node: Peer | null } | null } }>;
        };
      }>({
        query: `query { ${KIND}(device__name__value: "${EDITED.device}", name__value: "${EDITED.name}") { edges { node { id ${FIELD} { node { id display_label hfid __typename } } } } } }`,
        context: { branch: currentBranch.name },
      });
      const node = result.data?.[KIND]?.edges[0]?.node;
      return node ? { id: node.id, storedPeer: node[FIELD]?.node ?? null } : null;
    },
  });
}

function EditInterface({
  schema,
  objectId,
  storedPeer,
  scenario,
  onCancel,
  onSaved,
}: {
  schema: NodeSchema;
  objectId: string;
  storedPeer: Peer | null;
  scenario: Scenario;
  onCancel: () => void;
  onSaved: () => void;
}) {
  const auth = useAuth();
  const { currentBranch } = useCurrentBranch();
  const { data, isPending } = useGetObjectForEditing({ schema, objectKind: KIND, objectId });

  if (isPending || !data) return <LoadingIndicator className="p-4" />;

  const fields = getFormFieldsFromSchema({
    schema,
    initialObject: data.objectDetails,
    auth,
    isDefaultBranch: !!currentBranch.is_default,
    isUpdate: true,
  }).map((field) =>
    field.name === FIELD && storedPeer
      ? ({
          ...field,
          defaultValue: { ...field.defaultValue, value: storedPeer },
        } as DynamicFieldProps)
      : field
  );
  const defaultValues = Object.fromEntries(fields.map((field) => [field.name, field.defaultValue]));

  return (
    <Form defaultValues={defaultValues} onSubmit={onSaved} onCancel={onCancel} className="p-4">
      {fields.map((field: DynamicFieldProps) =>
        field.name === FIELD && field.type === "relationship" ? (
          <EndpointField key={field.name} field={field} scenario={scenario} />
        ) : (
          <DynamicField key={`${field.type}_${field.name}`} {...field} />
        )
      )}
      <Row className="justify-end">
        <Button variant="outline" onPress={onCancel}>
          Cancel
        </Button>
        <FormSubmit>Save</FormSubmit>
      </Row>
    </Form>
  );
}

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
}: {
  items: string[];
  current: number;
  onChange: (i: number) => void;
  label: string;
  prefix?: string;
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
    <nav ref={navRef} className="proto-picker" aria-label={label} data-react-aria-top-layer="true">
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

function LinkPermissionProto() {
  const [scenarioIndex, setScenarioIndex] = React.useState(() =>
    initialIndex("backend", SCENARIOS.length)
  );
  const [isOpen, setIsOpen] = React.useState(true);
  const { schema } = useSchema(KIND, { throwIfNotFound: true });
  const { data: edited } = useEditedInterface();

  const selectScenario = (i: number) => {
    setScenarioIndex(i);
    setParam("backend", i);
  };

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (e.defaultPrevented) return;
      if (
        target.closest(
          '[role="listbox"],[role="grid"],[role="dialog"],[role="group"],[role="combobox"],[role="menu"]'
        )
      )
        return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "ArrowDown") selectScenario((scenarioIndex + 1) % SCENARIOS.length);
      else if (e.key === "ArrowUp")
        selectScenario((scenarioIndex - 1 + SCENARIOS.length) % SCENARIOS.length);
      else return;
      e.preventDefault();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  const scenario = SCENARIOS[scenarioIndex] ?? SCENARIOS[0]!;

  return (
    <>
      <Content.Card>
        <ObjectItemsHeader schema={schema} />
        <ObjectsManager schema={schema} />
      </Content.Card>

      <Sheet isOpen={isOpen} onOpenChange={setIsOpen}>
        <SlideOverTitle
          schema={schema}
          currentObjectLabel={EDITED.name}
          title={`Edit ${EDITED.name}`}
          subtitle={EDITED.device}
        />
        {edited ? (
          <EditInterface
            key={scenarioIndex}
            schema={schema as NodeSchema}
            objectId={edited.id}
            storedPeer={edited.storedPeer}
            scenario={scenario}
            onCancel={() => setIsOpen(false)}
            onSaved={() => {
              setIsOpen(false);
              toast(
                <Alert
                  type={ALERT_TYPES.SUCCESS}
                  message="Prototype: nothing is sent to the server."
                />,
                { toastId: "proto-link-permission" }
              );
            }}
          />
        ) : (
          <LoadingIndicator className="p-4" />
        )}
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

      <Picker
        items={SCENARIOS.map((item) => item.name)}
        current={scenarioIndex}
        onChange={selectScenario}
        label="Backend answer"
        prefix="Backend answer"
      />
    </>
  );
}

export const Component = LinkPermissionProto;
