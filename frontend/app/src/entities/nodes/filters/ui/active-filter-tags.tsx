import { Popover, ScrollArea } from "@infrahub/ui";
import { useRef, useState } from "react";
import { type Selection, TagGroup, type TagGroupProps, TagList } from "react-aria-components";

import { Row } from "@/shared/components/container";
import { type UseFormatDateResult, useFormatDate } from "@/shared/context/date-preferences-context";
import { classNames } from "@/shared/utils/common";

import {
  AVAILABLE_IP_FILTER_NAME,
  HIDE_AVAILABLE_IP,
  HIDE_AVAILABLE_IP_FILTER,
  SHOW_AVAILABLE_IP,
} from "@/entities/ipam/ip-availability/domain/model/ip-availability-filter";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { parseFilterName } from "@/entities/nodes/filters/domain/rules/filter-name";
import { parseFilterNode } from "@/entities/nodes/filters/domain/rules/parse-filter-node";
import { getCurrentFilterCondition } from "@/entities/nodes/filters/ui/get-current-filter-condition";
import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { getFilterDefinitionLabel } from "@/entities/nodes/object/domain/rules/filter-definition";
import { FieldFilterForm } from "@/entities/nodes/object/ui/filters/field-filter-form";
import {
  type FilterCondition,
  LINEAGE_FILTER_CONDITIONS,
  type SupportedFilterConditions,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { FilterResetButton } from "@/entities/nodes/object/ui/filters/filter-reset-button";
import { FilterTag } from "@/entities/nodes/object/ui/filters/filter-tag";
import {
  HIDE_INTERNAL_GROUPS_FILTER,
  HIDE_INTERNAL_GROUPS_ID,
  SHOW_INTERNAL_GROUPS_ID,
} from "@/entities/nodes/object/ui/filters/internal-groups-filter-tag";
import { objectPermissionAppliesTo } from "@/entities/role-manager/domain/model/applies-to";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";

export function formatAttributeFilterValue({
  schema,
  value,
  formatDate,
}: {
  schema: AttributeSchema;
  value: unknown;
  formatDate: UseFormatDateResult["formatDate"];
}) {
  switch (schema.kind) {
    case ATTRIBUTE_KIND.BOOLEAN:
      return String(value);
    case ATTRIBUTE_KIND.DATETIME:
      return formatDate(value as string | number | Date, "datetime");
    case ATTRIBUTE_KIND.DROPDOWN: {
      const choice = schema.choices?.find(({ name }) => name === value);
      return choice?.label || (value as React.ReactNode);
    }
    default:
      return value as React.ReactNode;
  }
}

export interface ActiveFilterTagsProps extends Omit<TagGroupProps, "children"> {
  filters: Filter[];
  setFilters: (filters: Filter[]) => void;
  filterDefinitions: Record<string, FilterDefinition>;
  /** Narrows the conditions the edit form offers, for a caller whose request cannot honour them all. */
  filterConditions?: SupportedFilterConditions;
  additionalTags?: React.ReactNode;
}

interface EditingFilter {
  name: string;
  definition: FilterDefinition;
  condition: FilterCondition | undefined;
}

export function ActiveFilterTags({
  filters,
  setFilters,
  filterDefinitions,
  filterConditions,
  additionalTags,
  className,
  ...props
}: ActiveFilterTagsProps) {
  const [editingFilter, setEditingFilter] = useState<EditingFilter | null>(null);
  const tagElements = useRef(new Map<string, Element>());
  const editTriggerRef = useRef<Element | null>(null);

  const handleRemoveFilter = (filterName: string) => {
    switch (filterName) {
      case HIDE_INTERNAL_GROUPS_ID: {
        setFilters([HIDE_INTERNAL_GROUPS_FILTER, ...filters]);
        return;
      }
      case SHOW_INTERNAL_GROUPS_ID: {
        setFilters(filters.filter((filter) => filter.name !== HIDE_INTERNAL_GROUPS_FILTER.name));
        return;
      }
      case SHOW_AVAILABLE_IP: {
        setFilters(filters.filter((filter) => filter.name !== AVAILABLE_IP_FILTER_NAME));
        return;
      }
      case HIDE_AVAILABLE_IP: {
        setFilters([HIDE_AVAILABLE_IP_FILTER, ...filters]);
        return;
      }
      default: {
        setFilters(filters.filter((f) => f.name !== filterName));
        return;
      }
    }
  };

  const handleSelectionChange = (keys: Selection) => {
    if (keys === "all") return;
    const key = [...keys][0];
    const filterName = key ? String(key) : null;

    if (!filterName) {
      setEditingFilter(null);
      return;
    }

    switch (filterName) {
      case HIDE_INTERNAL_GROUPS_ID: {
        setFilters([HIDE_INTERNAL_GROUPS_FILTER, ...filters]);
        return;
      }
      case SHOW_INTERNAL_GROUPS_ID: {
        setFilters(filters.filter((filter) => filter.name !== HIDE_INTERNAL_GROUPS_FILTER.name));
        return;
      }
      case SHOW_AVAILABLE_IP: {
        setFilters(filters.filter((filter) => filter.name !== AVAILABLE_IP_FILTER_NAME));
        return;
      }
      case HIDE_AVAILABLE_IP: {
        setFilters([HIDE_AVAILABLE_IP_FILTER, ...filters]);
        return;
      }
    }

    const fieldName = parseFilterName(filterName)?.fieldName;
    const definition = fieldName ? filterDefinitions[fieldName] : undefined;

    if (definition) {
      editTriggerRef.current = tagElements.current.get(filterName) ?? null;
      setEditingFilter({
        name: filterName,
        definition,
        condition: getCurrentFilterCondition(filters.find((f) => f.name === filterName)),
      });
      return;
    }
    return;
  };

  if (filters.length === 0 && !additionalTags) {
    return null;
  }

  return (
    <ScrollArea scrollX scrollBarClassName="hidden">
      <Row className={classNames("p-2 pt-0", className)}>
        <TagGroup
          aria-label="Active filters"
          selectionMode="single"
          selectedKeys={editingFilter ? [] : []}
          onSelectionChange={handleSelectionChange}
          onRemove={(keys) => {
            const filterName = Array.from(keys)[0]?.toString();
            if (filterName) {
              handleRemoveFilter(filterName);
            }
          }}
          {...props}
        >
          <TagList className="flex items-center gap-2">
            {additionalTags}

            {filters.map((filter) => {
              const fieldName = parseFilterName(filter.name)?.fieldName;
              const definition = fieldName ? filterDefinitions[fieldName] : undefined;

              if (!definition) {
                return null;
              }

              return (
                <EditableFilterTag
                  key={filter.name}
                  filter={filter}
                  filterDefinition={definition}
                  ref={(el: HTMLDivElement | null) => {
                    if (el) tagElements.current.set(filter.name, el);
                  }}
                />
              );
            })}
          </TagList>
        </TagGroup>

        {filters.length > 0 && <FilterResetButton />}
      </Row>

      {editingFilter && (
        <Popover
          triggerRef={editTriggerRef}
          isOpen
          onOpenChange={(isOpen) => {
            if (!isOpen) setEditingFilter(null);
          }}
          placement="bottom start"
        >
          <FieldFilterForm
            key={editingFilter.name}
            definition={editingFilter.definition}
            filterConditions={filterConditions}
            initialCondition={editingFilter.condition}
            onSuccess={() => setEditingFilter(null)}
          />
        </Popover>
      )}
    </ScrollArea>
  );
}

interface EditableFilterTagProps {
  ref?: React.Ref<HTMLDivElement>;
  filter: Filter;
  filterDefinition: FilterDefinition;
}

function EditableFilterTag({ ref, filter, filterDefinition }: EditableFilterTagProps) {
  const { formatDate } = useFormatDate();
  const display = getFilterTagDisplay({ filter, filterDefinition, formatDate });

  if (!display) return null;

  const { label, condition, value } = display;

  return <FilterTag ref={ref} id={filter.name} label={label} condition={condition} value={value} />;
}

type FilterTagDisplay = { label: React.ReactNode; condition: string; value: React.ReactNode };

export function getFilterTagDisplay({
  filter,
  filterDefinition,
  formatDate,
}: {
  filter: Filter;
  filterDefinition: FilterDefinition;
  formatDate: UseFormatDateResult["formatDate"];
}): FilterTagDisplay | null {
  const parsedName = parseFilterName(filter.name);
  if (!parsedName) return null;

  const { operator: fieldKey, lineageMetadataKey } = parsedName;
  const name = getFilterDefinitionLabel(filterDefinition);
  const isRelationship =
    filterDefinition.type === "relationship" || filterDefinition.type === "metadata-user";

  if (lineageMetadataKey) {
    if (filterDefinition.type !== "attribute" || !filterDefinition.hasLineageMetadataFilters)
      return null;

    const node = parseFilterNode(filter.value);
    if (!node) return null;

    return {
      label: name,
      condition: LINEAGE_FILTER_CONDITIONS[lineageMetadataKey],
      value: node.display_label,
    };
  }

  if (fieldKey === "value" || fieldKey === "values") {
    if (filterDefinition.type === "permission-decision") {
      const match = filterDefinition.options.find((option) => option.value === filter.value);
      return {
        label: name,
        condition: "is",
        value: match ? match.label : filter.value,
      };
    }

    if (filterDefinition.type === "permission-applies-to") {
      const match = objectPermissionAppliesTo.find((option) => option.value === filter.value);
      return {
        label: name,
        condition: "is",
        value: match ? match.label : filter.value,
      };
    }

    if (filterDefinition.type !== "attribute") return null;

    return {
      label: name,
      condition: filterDefinition.isExactMatch ? "is" : "contains",
      value: formatAttributeFilterValue({
        schema: filterDefinition.schema,
        value: filter.value,
        formatDate,
      }),
    };
  }

  if (fieldKey === "ids") {
    const isLineageMetadataFilter = filterDefinition.type === "lineage-metadata";
    if (!isRelationship && !isLineageMetadataFilter) return null;
    if (!Array.isArray(filter.value)) return null;

    const value = filter.value
      .map((item: unknown) => {
        if (
          typeof item === "object" &&
          item !== null &&
          "display_label" in item &&
          typeof item.display_label === "string"
        ) {
          return item.display_label;
        }
        return String(item);
      })
      .join(", ");

    return { label: name, condition: isLineageMetadataFilter ? "is" : "is any of", value };
  }

  if (fieldKey === "isnull") {
    return {
      label: name,
      condition: filter.value ? "is empty" : "is not empty",
      value: "",
    };
  }

  if (fieldKey === "before" || fieldKey === "after") {
    if (isRelationship) return null;

    return {
      label: name,
      condition: fieldKey,
      value: formatDate(filter.value as string | number | Date, "datetime"),
    };
  }

  return null;
}
