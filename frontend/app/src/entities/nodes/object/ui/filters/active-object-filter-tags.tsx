import type { TagGroupProps } from "react-aria-components";

import { GROUP_GENERIC } from "@/entities/groups/domain/model/group";
import { IP_ADDRESS_GENERIC } from "@/entities/ipam/ip-addresses/domain/model/ip-address";
import { AVAILABLE_IP_FILTER_NAME } from "@/entities/ipam/ip-availability/domain/model/ip-availability-filter";
import { IpAvailabilityFilterTag } from "@/entities/ipam/ip-availability/ui/ip-availability-filter-tag";
import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { ActiveFilterTags } from "@/entities/nodes/filters/ui/active-filter-tags";
import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { ALL_METADATA_FILTERS } from "@/entities/nodes/object/domain/model/metadata-filter-definitions";
import { getFilterDefinitionName } from "@/entities/nodes/object/domain/rules/filter-definition";
import {
  HIDE_INTERNAL_GROUPS_FILTER,
  InternalGroupsFilterTag,
} from "@/entities/nodes/object/ui/filters/internal-groups-filter-tag";
import { useObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { OBJECT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import { APPLIES_TO_ATTRIBUTE } from "@/entities/role-manager/domain/model/applies-to";
import { getDecisionOptions } from "@/entities/role-manager/domain/use-cases/get-decision-options";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";

export interface ActiveObjectsFilterTagsProps extends TagGroupProps {
  schema: ModelSchema;
}

function buildFilterDefinitions(schema: ModelSchema): Record<string, FilterDefinition> {
  const definitions: Record<string, FilterDefinition> = {};

  for (const attr of schema?.attributes ?? []) {
    const decisionOptions = getDecisionOptions(schema.kind, attr.name);
    definitions[attr.name] = decisionOptions
      ? { type: "permission-decision", schema: attr, options: decisionOptions }
      : { type: "attribute", schema: attr };
  }
  const appliesTo = schema?.attributes?.find(({ name }) => name === APPLIES_TO_ATTRIBUTE);
  if (appliesTo && schema.kind === OBJECT_PERMISSION_OBJECT) {
    definitions[appliesTo.name] = { type: "permission-applies-to", schema: appliesTo };
  }
  for (const rel of schema?.relationships ?? []) {
    definitions[rel.name] = { type: "relationship", schema: rel };
  }
  for (const meta of ALL_METADATA_FILTERS) {
    definitions[getFilterDefinitionName(meta)] = meta;
  }

  return definitions;
}

const HIDDEN_FILTER_NAMES = new Set([HIDE_INTERNAL_GROUPS_FILTER.name, AVAILABLE_IP_FILTER_NAME]);

function excludeHiddenFilters(filters: Filter[]): Filter[] {
  return filters.filter((f) => !HIDDEN_FILTER_NAMES.has(f.name));
}

export function ActiveObjectFilterTags({ schema, ...props }: ActiveObjectsFilterTagsProps) {
  const { filters, setFilters } = useObjectTableContext();

  const hasAdditionalTags =
    isOfKind(GROUP_GENERIC, schema) ||
    isOfKind(IP_PREFIX_GENERIC, schema) ||
    isOfKind(IP_ADDRESS_GENERIC, schema);

  const additionalTags = hasAdditionalTags ? (
    <>
      {isOfKind(GROUP_GENERIC, schema) && <InternalGroupsFilterTag />}
      {isOfKind(IP_PREFIX_GENERIC, schema) && (
        <IpAvailabilityFilterTag label="Available IP prefixes" />
      )}
      {isOfKind(IP_ADDRESS_GENERIC, schema) && (
        <IpAvailabilityFilterTag label="Available IP addresses" />
      )}
    </>
  ) : undefined;

  return (
    <ActiveFilterTags
      filters={excludeHiddenFilters(filters)}
      setFilters={setFilters}
      filterDefinitions={buildFilterDefinitions(schema)}
      additionalTags={additionalTags}
      {...props}
    />
  );
}
