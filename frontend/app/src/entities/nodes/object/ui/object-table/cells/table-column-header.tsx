import { Menu, MenuItem, MenuSeparator, MenuTrigger, Popover, SubmenuTrigger } from "@infrahub/ui";
import {
  ArrowDownIcon,
  ArrowUpDownIcon,
  ArrowUpIcon,
  EyeOffIcon,
  ListFilterIcon,
} from "lucide-react";
import React from "react";
import { Button } from "react-aria-components";

import { Row } from "@/shared/components/container";
import {
  cellHeaderInteractiveStyle,
  cellHeaderStyle,
  cellsStyle,
} from "@/shared/components/table/style";
import { classNames, sortByOrderWeight } from "@/shared/utils/common";

import { useColumnVisibility } from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import { isFieldFiltered } from "@/entities/nodes/filters/domain/rules/is-field-filtered";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { isFilterableField } from "@/entities/nodes/object/domain/rules/is-filterable-field";
import { AttributeFilterForm } from "@/entities/nodes/object/ui/filters/attribute-filter-form";
import { FieldFilterForm } from "@/entities/nodes/object/ui/filters/field-filter-form";
import type { FilterConditionSelectProps } from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { RelationshipFilterForm } from "@/entities/nodes/object/ui/filters/relationship-filter-form";
import { TableColumnHeaderSimple } from "@/entities/nodes/object/ui/object-table/cells/table-column-header-simple";
import {
  useColumnSurface,
  useSupportsColumnVisibility,
} from "@/entities/nodes/object/ui/object-table/object-table-context";
import {
  SORT_DIRECTION,
  type Sort,
  type SortDirection,
} from "@/entities/nodes/sort/domain/model/sort";
import { findSortForField } from "@/entities/nodes/sort/domain/rules/find-sort-for-field";
import { isSortableAttribute } from "@/entities/nodes/sort/domain/rules/is-sortable-attribute";
import { isSortableRelationship } from "@/entities/nodes/sort/domain/rules/is-sortable-relationship";
import {
  buildAttributeSortField,
  buildRelationshipSortField,
} from "@/entities/nodes/sort/domain/rules/sort-field";
import { useSort } from "@/entities/nodes/sort/ui/hooks/use-sort";
import { SortDirectionMenuItem } from "@/entities/nodes/sort/ui/sort-direction-menu-item";
import { SortableAttributeMenuItem } from "@/entities/nodes/sort/ui/sortable-attribute-menu-item";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";
import { FieldSchemaIcon } from "@/entities/schema/ui/field-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export interface TableColumnHeaderProps {
  columnSchema: AttributeSchema | RelationshipSchema;
  schema?: ModelSchema;
  isDisabled?: boolean;
  className?: string;
  role?: React.AriaRole;
  filterConditions?: FilterConditionSelectProps["filterConditions"];
  /** The request matches the whole value of an attribute, so its filter condition reads "is". */
  isExactMatch?: boolean;
  /** Replaces the filter deduced from the column, for an attribute with its own filter form. */
  filterDefinition?: FilterDefinition;
  /** For a table whose columns do not come from `schema`, which then cannot hide them itself. */
  onHideColumn?: () => void;
}

export function TableColumnHeader({
  columnSchema,
  schema,
  isDisabled,
  className,
  role,
  filterConditions,
  isExactMatch,
  filterDefinition,
  onHideColumn,
}: TableColumnHeaderProps) {
  const supportsColumnVisibility = useSupportsColumnVisibility();

  if (isDisabled) {
    return (
      <TableColumnHeaderSimple columnSchema={columnSchema} className={className} role={role} />
    );
  }

  if (schema && !isRelationshipSchema(columnSchema) && isSortableAttribute(columnSchema)) {
    return (
      <SortableAttributeColumnHeader
        schema={schema}
        attributeSchema={columnSchema}
        className={className}
        role={role}
        filterConditions={filterConditions}
        isExactMatch={isExactMatch}
        filterDefinition={filterDefinition}
      />
    );
  }

  if (schema && isRelationshipSchema(columnSchema) && isSortableRelationship(columnSchema)) {
    return (
      <SortableRelationshipColumnHeader
        schema={schema}
        relationshipSchema={columnSchema}
        className={className}
        role={role}
        filterConditions={filterConditions}
      />
    );
  }

  if (!isFilterableField(columnSchema) && !(schema && supportsColumnVisibility) && !onHideColumn) {
    return (
      <TableColumnHeaderSimple columnSchema={columnSchema} className={className} role={role} />
    );
  }

  return (
    <ColumnHeaderMenu
      columnSchema={columnSchema}
      schema={schema}
      className={className}
      role={role}
      filterConditions={filterConditions}
      isExactMatch={isExactMatch}
      filterDefinition={filterDefinition}
      onHideColumn={onHideColumn}
    />
  );
}

interface SortableAttributeColumnHeaderProps {
  schema: ModelSchema;
  attributeSchema: AttributeSchema;
  className?: string;
  role?: React.AriaRole;
  filterConditions?: FilterConditionSelectProps["filterConditions"];
  isExactMatch?: boolean;
  filterDefinition?: FilterDefinition;
}

function SortableAttributeColumnHeader({
  schema,
  attributeSchema,
  className,
  role,
  filterConditions,
  isExactMatch,
  filterDefinition,
}: SortableAttributeColumnHeaderProps) {
  const { customSort, setCustomSort } = useSort(schema);
  const activeSort = findSortForField(customSort, attributeSchema);

  const selectSortDirection = (direction: SortDirection) => {
    if (activeSort?.direction === direction) {
      setCustomSort(null);
      return;
    }
    setCustomSort([{ field: buildAttributeSortField(attributeSchema.name), direction }]);
  };

  return (
    <ColumnHeaderMenu
      columnSchema={attributeSchema}
      schema={schema}
      className={className}
      role={role}
      filterConditions={filterConditions}
      isExactMatch={isExactMatch}
      filterDefinition={filterDefinition}
      activeSort={activeSort}
      sortItems={
        <>
          <SortDirectionMenuItem
            direction={SORT_DIRECTION.ASC}
            isActive={activeSort?.direction === SORT_DIRECTION.ASC}
            onSelect={selectSortDirection}
          >
            Sort ascending
          </SortDirectionMenuItem>
          <SortDirectionMenuItem
            direction={SORT_DIRECTION.DESC}
            isActive={activeSort?.direction === SORT_DIRECTION.DESC}
            onSelect={selectSortDirection}
          >
            Sort descending
          </SortDirectionMenuItem>
        </>
      }
    />
  );
}

interface SortableRelationshipColumnHeaderProps {
  schema: ModelSchema;
  relationshipSchema: RelationshipSchema;
  className?: string;
  role?: React.AriaRole;
  filterConditions?: FilterConditionSelectProps["filterConditions"];
}

function SortableRelationshipColumnHeader({
  schema,
  relationshipSchema,
  className,
  role,
  filterConditions,
}: SortableRelationshipColumnHeaderProps) {
  const { customSort, setCustomSort } = useSort(schema);
  const { schema: peerSchema } = useSchema(relationshipSchema.peer);
  const activeSort = findSortForField(customSort, relationshipSchema);
  const sortableAttributes = sortByOrderWeight(
    (peerSchema?.attributes ?? []).filter(isSortableAttribute)
  );

  if (sortableAttributes.length === 0) {
    return (
      <ColumnHeaderMenu
        columnSchema={relationshipSchema}
        schema={schema}
        className={className}
        role={role}
        filterConditions={filterConditions}
      />
    );
  }

  const selectSort = (sort: Sort) => {
    if (activeSort?.field === sort.field && activeSort.direction === sort.direction) {
      setCustomSort(null);
      return;
    }
    setCustomSort([sort]);
  };

  const label = getRelationshipLabel(relationshipSchema, peerSchema);

  return (
    <ColumnHeaderMenu
      columnSchema={relationshipSchema}
      schema={schema}
      className={className}
      role={role}
      filterConditions={filterConditions}
      activeSort={activeSort}
      sortItems={
        <SubmenuTrigger>
          <MenuItem textValue="Sort by">
            <ArrowUpDownIcon />
            <span>Sort by</span>
          </MenuItem>

          <Popover>
            <Menu aria-label={`Sort by ${label}`}>
              {sortableAttributes.map((attribute) => {
                const field = buildRelationshipSortField(
                  relationshipSchema.name,
                  buildAttributeSortField(attribute.name)
                );

                return (
                  <SortableAttributeMenuItem
                    key={attribute.name}
                    attribute={attribute}
                    activeDirection={activeSort?.field === field ? activeSort.direction : undefined}
                    onSelect={(sort) => selectSort({ ...sort, field })}
                  />
                );
              })}
            </Menu>
          </Popover>
        </SubmenuTrigger>
      }
    />
  );
}

interface ColumnHeaderMenuProps {
  columnSchema: AttributeSchema | RelationshipSchema;
  /**
   * The table's own schema: both the sort and the hide entry act against it, so a header given none
   * offers neither.
   */
  schema?: ModelSchema;
  className?: string;
  role?: React.AriaRole;
  /** Narrows the conditions the filter entry offers, for a caller whose request cannot honour them all. */
  filterConditions?: FilterConditionSelectProps["filterConditions"];
  isExactMatch?: boolean;
  filterDefinition?: FilterDefinition;
  onHideColumn?: () => void;
  activeSort?: Sort | null;
  sortItems?: React.ReactNode;
}

function ColumnHeaderMenu({
  columnSchema,
  schema,
  className,
  role,
  filterConditions,
  isExactMatch,
  filterDefinition,
  onHideColumn,
  activeSort = null,
  sortItems,
}: ColumnHeaderMenuProps) {
  const [filters] = useFilters();
  const [showFilterForm, setShowFilterForm] = React.useState(false);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const currentColumnFilters = filters.find((f) => isFieldFiltered(f, columnSchema.name));
  const isRelationship = isRelationshipSchema(columnSchema);
  const { schema: peerSchema } = useSchema(isRelationship ? columnSchema.peer : undefined);
  const label = isRelationship
    ? getRelationshipLabel(columnSchema, peerSchema)
    : (columnSchema.label ?? columnSchema.name);

  const canFilter = isFilterableField(columnSchema);

  const closeFilterForm = () => {
    setShowFilterForm(false);
  };

  // A semantic table needs a grid item carrying `columnheader`, and the trigger has to keep its own
  // button role, so the role goes on a transparent wrapper rather than on the trigger.
  const wrap = (content: React.ReactNode) =>
    role ? (
      <div role={role} className="contents">
        {content}
      </div>
    ) : (
      content
    );

  return wrap(
    <>
      <MenuTrigger>
        <Button
          ref={triggerRef}
          className={classNames(cellsStyle, cellHeaderStyle, cellHeaderInteractiveStyle, className)}
        >
          <FieldSchemaIcon fieldSchema={columnSchema} />

          <span className="mr-2 truncate">{label}</span>
          <Row className="ml-auto min-w-4 justify-end">
            {activeSort &&
              (activeSort.direction === SORT_DIRECTION.DESC ? (
                <>
                  <ArrowDownIcon className="size-4 text-active" />
                  <span className="sr-only">sorted descending</span>
                </>
              ) : (
                <>
                  <ArrowUpIcon className="size-4 text-active" />
                  <span className="sr-only">sorted ascending</span>
                </>
              ))}
            {currentColumnFilters && (
              <>
                <ListFilterIcon className="size-4 text-active" />
                <span className="sr-only">filtered</span>
              </>
            )}
          </Row>
        </Button>

        <Popover placement="bottom start">
          <Menu aria-label={`${label} column options`} variant="picker">
            {sortItems}
            {sortItems && canFilter && <MenuSeparator />}
            {canFilter && (
              <MenuItem textValue="Filter" onAction={() => setShowFilterForm(true)}>
                <ListFilterIcon />
                <span>Filter</span>
              </MenuItem>
            )}
            {schema ? (
              <HideColumnMenuItem
                schema={schema}
                field={columnSchema.name}
                hasItemsAbove={!!sortItems || canFilter}
              />
            ) : null}
            {!schema && onHideColumn ? (
              <HideColumnMenuEntry onHide={onHideColumn} hasItemsAbove={!!sortItems || canFilter} />
            ) : null}
          </Menu>
        </Popover>
      </MenuTrigger>

      <Popover
        triggerRef={triggerRef}
        isOpen={showFilterForm}
        onOpenChange={setShowFilterForm}
        placement="bottom start"
      >
        {filterDefinition ? (
          <FieldFilterForm definition={filterDefinition} onSuccess={closeFilterForm} />
        ) : isRelationshipSchema(columnSchema) ? (
          <RelationshipFilterForm
            relationshipSchema={columnSchema}
            filterConditions={filterConditions}
            onSuccess={closeFilterForm}
          />
        ) : (
          <AttributeFilterForm
            attributeSchema={columnSchema}
            filterConditions={filterConditions}
            isExactMatch={isExactMatch}
            onSuccess={closeFilterForm}
          />
        )}
      </Popover>
    </>
  );
}

/**
 * A separate component because `schema` is optional on the menu: the hook cannot be called
 * conditionally in `ColumnHeaderMenu`. It owns its leading separator too, so that gating the entry
 * off cannot leave a dangling separator behind in the menu, and draws it only below other items.
 *
 * Renders nothing unless the table honours the column-visibility params: this header is shared with
 * tables that render their own columns (proposed changes, role management), where a hide would
 * write `hide_columns` and change nothing — with no `ColumnsPicker` in their toolbar to undo it.
 *
 * The surface must come from the table's own context, not the default. `hideColumn` itself is
 * surface-independent, but the hook's write path re-serialises the *validated* lists, so a name
 * only another surface has a candidate for — `ip_prefix` on an IP address table — would be erased
 * from `hide_columns` by a write made under the object surface.
 */
function HideColumnMenuItem({
  schema,
  field,
  hasItemsAbove,
}: {
  schema: ModelSchema;
  field: string;
  hasItemsAbove: boolean;
}) {
  const supportsColumnVisibility = useSupportsColumnVisibility();
  const columnSurface = useColumnSurface();
  const { hideColumn } = useColumnVisibility(schema, columnSurface);

  if (!supportsColumnVisibility) return null;

  return <HideColumnMenuEntry onHide={() => hideColumn(field)} hasItemsAbove={hasItemsAbove} />;
}

function HideColumnMenuEntry({
  onHide,
  hasItemsAbove,
}: {
  onHide: () => void;
  hasItemsAbove: boolean;
}) {
  return (
    <>
      {hasItemsAbove && <MenuSeparator />}
      <MenuItem textValue="Hide column" onAction={onHide}>
        <EyeOffIcon />
        <span>Hide column</span>
      </MenuItem>
    </>
  );
}
