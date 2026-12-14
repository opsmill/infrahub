import { Autocomplete, ListBox, ListBoxItem, Popover, PopoverTrigger } from "@infrahub/ui";
import { useQuery } from "@tanstack/react-query";
import { ChevronDownIcon } from "lucide-react";
import type React from "react";
import {
  Button as AriaButton,
  Header,
  ListBoxSection,
  type Selection,
} from "react-aria-components";
import { useWatch } from "react-hook-form";

import { graphqlClient } from "@/shared/api/graphql/client";
import { Icon } from "@/shared/components/display/icon";
import { FormField } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

export type LineageKind = "owners" | "sources";
type LineageState = "inherit" | "none" | "own";
type LineageNode = { id: string; label: string; kind: string };
type LineageValue = { state: LineageState; nodes: LineageNode[] };
type StateOption = { id: Exclude<LineageState, "own">; label: string };

const INHERIT: LineageValue = { state: "inherit", nodes: [] };

/** In a bulk edit every row starts by changing nothing; "none" clears the owner or source on every selected object. */
const STATES: Record<LineageKind, StateOption[]> = {
  owners: [
    { id: "inherit", label: "Leave unchanged" },
    { id: "none", label: "No owner" },
  ],
  sources: [
    { id: "inherit", label: "Leave unchanged" },
    { id: "none", label: "No source" },
  ],
};

const KIND_GROUPS: Record<LineageKind, Array<{ title: string; kinds: string[] }>> = {
  owners: [
    { title: "Account groups", kinds: ["CoreAccountGroup"] },
    { title: "Accounts", kinds: ["CoreAccount"] },
  ],
  sources: [
    { title: "Account groups", kinds: ["CoreAccountGroup"] },
    { title: "Accounts", kinds: ["CoreAccount"] },
    { title: "Repositories", kinds: ["CoreRepository", "CoreReadOnlyRepository"] },
    { title: "Resource pools", kinds: ["CoreIPAddressPool", "CoreIPPrefixPool", "CoreNumberPool"] },
  ],
};

const ALL_KINDS = KIND_GROUPS.sources.flatMap((group) => group.kinds);
const LINEAGE_QUERY = `query { ${ALL_KINDS.map((k) => `${k} { edges { node { id display_label __typename } } }`).join(" ")} }`;

type LineageQueryResult = Record<
  string,
  { edges: Array<{ node: { id: string; display_label: string; __typename: string } }> }
>;

export const fieldMetaName = (fieldName: string, kind: LineageKind) => `meta.${fieldName}.${kind}`;

/** True when any of the named owners or sources values is set to something other than "Leave unchanged". */
export function useHasLineage(names: string[]) {
  const values: Array<LineageValue | undefined> = useWatch({ name: names });
  return values.some((value) => value && value.state !== "inherit");
}

/** Every account, group, repository and pool, fetched once per branch and shared by all pickers. */
function useLineageNodes(kind: LineageKind) {
  const { currentBranch } = useCurrentBranch();
  const { data } = useQuery({
    queryKey: ["proto-bulk-owners-sources", currentBranch.name],
    queryFn: async () => {
      const result = await graphqlClient.query<LineageQueryResult>({
        query: LINEAGE_QUERY,
        context: { branch: currentBranch.name },
      });
      return result.data;
    },
  });

  return KIND_GROUPS[kind]
    .map((group) => ({
      title: group.title,
      nodes: group.kinds.flatMap((k) =>
        (data?.[k]?.edges ?? []).map(({ node }) => ({
          id: node.id,
          label: node.display_label,
          kind: node.__typename,
        }))
      ),
    }))
    .filter((group) => group.nodes.length > 0);
}

function KindIcon({ kind }: { kind: string }) {
  const icon = getSchema(kind).schema?.icon;
  if (!icon) return null;
  return <Icon icon={icon} className="shrink-0 text-foreground-muted" />;
}

/** One list for the state and the peers: picking a peer switches to own owners, picking a state clears them. */
function LineagePicker({
  kind,
  value,
  onChange,
  children,
}: {
  kind: LineageKind;
  value: LineageValue;
  onChange: (value: LineageValue) => void;
  children: React.ReactNode;
}) {
  const groups = useLineageNodes(kind);
  const nodesById = Object.fromEntries(
    groups.flatMap((group) => group.nodes).map((node) => [node.id, node])
  );
  const selectedKeys = value.state === "own" ? value.nodes.map((node) => node.id) : [value.state];

  const handleChange = (keys: Selection) => {
    if (keys === "all") return;
    const next = [...keys].map(String);
    const added = next.find((key) => !selectedKeys.includes(key));
    if (added === "inherit" || added === "none") {
      onChange({ state: added, nodes: [] });
      return;
    }
    const nodes = next
      .map((key) => nodesById[key] ?? value.nodes.find((node) => node.id === key))
      .filter((node): node is LineageNode => !!node);
    onChange(nodes.length ? { state: "own", nodes } : INHERIT);
  };

  return (
    <PopoverTrigger>
      {children}
      <Popover placement="bottom start" className="w-72">
        <Autocomplete>
          <ListBox
            aria-label={`Pick ${kind}`}
            selectionMode="multiple"
            escapeKeyBehavior="none"
            selectedKeys={selectedKeys}
            onSelectionChange={handleChange}
            emptyMessage={`No ${kind} match`}
            className="max-h-80"
          >
            <ListBoxSection className="mb-1 border-border border-b pb-1">
              {STATES[kind].map((option) => (
                <ListBoxItem key={option.id} id={option.id} textValue={option.label}>
                  {option.label}
                </ListBoxItem>
              ))}
            </ListBoxSection>
            {groups.map((group) => (
              <ListBoxSection key={group.title}>
                <Header className="px-2 pt-2 pb-1 font-medium text-foreground-muted text-xs">
                  {group.title}
                </Header>
                {group.nodes.map((node) => (
                  <ListBoxItem key={node.id} id={node.id} textValue={node.label}>
                    <KindIcon kind={node.kind} />
                    <span className="min-w-0 flex-1 break-words">{node.label}</span>
                  </ListBoxItem>
                ))}
              </ListBoxSection>
            ))}
          </ListBox>
        </Autocomplete>
      </Popover>
    </PopoverTrigger>
  );
}

/** What a row shows: the state's words, or every peer; names wrap and are never cut. */
function LineageValueText({ kind, value }: { kind: LineageKind; value: LineageValue }) {
  if (value.state !== "own") {
    const option = STATES[kind].find((o) => o.id === value.state);
    return (
      <span className={value.state === "none" ? "text-foreground" : "text-foreground-muted"}>
        {option?.label}
      </span>
    );
  }

  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-foreground">
      {value.nodes.map((node) => (
        <span key={node.id} className="inline-flex items-center gap-1">
          <KindIcon kind={node.kind} />
          {node.label}
        </span>
      ))}
    </span>
  );
}

/** A small row of the form: a short label, then every name; it opens the picker. */
export function LineageRow({
  name,
  kind,
  label,
  ariaLabel,
  labelClassName,
  spacing,
}: {
  name: string;
  kind: LineageKind;
  label: string;
  ariaLabel: string;
  labelClassName: string;
  /** Margin and padding, so the label lines up with the text above. */
  spacing: string;
}) {
  return (
    <FormField
      name={name}
      defaultValue={INHERIT}
      shouldUnregister={false}
      render={({ field }) => (
        <LineagePicker kind={kind} value={field.value ?? INHERIT} onChange={field.onChange}>
          <AriaButton
            aria-label={ariaLabel}
            className={classNames(
              "flex cursor-pointer items-start gap-2 rounded-md py-1 text-left text-xs outline-hidden transition-colors duration-150 ease-out data-hovered:bg-border data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
              spacing
            )}
          >
            <span className={classNames("shrink-0 text-foreground-muted", labelClassName)}>
              {label}
            </span>
            <span className="min-w-0 flex-1">
              <LineageValueText kind={kind} value={field.value ?? INHERIT} />
            </span>
            <ChevronDownIcon
              aria-hidden="true"
              className="mt-px size-3.5 shrink-0 text-foreground-muted"
            />
          </AriaButton>
        </LineagePicker>
      )}
    />
  );
}
