import { EnumType } from "json-to-graphql-query";

import { dataLineageFragment, nodeCoreFragment } from "@/shared/api/graphql/fragments";

import { AVAILABLE_IP_FILTER_NAME } from "@/entities/ipam/ip-availability/domain/model/ip-availability-filter";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

export type AddAttributesToRequestOptions = {
  withMetadata?: boolean;
  withPermissions?: boolean;
  relationshipFragment?: Record<string, string>;
};

type QueryAsJSON = { [key: string]: boolean | QueryAsJSON };

export const addAttributesToRequest = (
  attributes: Array<AttributeSchema>,
  { withMetadata, withPermissions }: AddAttributesToRequestOptions = {}
) => {
  let baseFragment: QueryAsJSON = {
    id: true,
    value: true,
  };

  return attributes.reduce((acc, attribute) => {
    let fragment = baseFragment;

    if (attribute.kind === ATTRIBUTE_KIND.DROPDOWN) {
      fragment = { ...fragment, color: true, description: true, label: true };
    }

    if (withMetadata) {
      fragment = {
        ...fragment,
        is_default: true,
        is_from_profile: true,
        is_protected: true,
        source: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
        owner: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
        updated_at: true,
        updated_by: nodeCoreFragment,
        ...dataLineageFragment,
      };
    }

    if (withPermissions) {
      fragment = {
        ...fragment,
        permissions: {
          update_value: true,
        },
      };
    }

    return {
      ...acc,
      [attribute.name]: fragment,
    };
  }, {});
};

export const addRelationshipsToRequest = (
  relationships: Array<RelationshipSchema>,
  { relationshipFragment, withMetadata }: AddAttributesToRequestOptions = {}
) => {
  const baseFragment = {
    node: {
      id: true,
      hfid: true,
      display_label: true,
      ...(relationshipFragment ?? {}),
    },
    ...(withMetadata && {
      properties: {
        is_protected: true,
        updated_at: true,
        source: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
        owner: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
      },
    }),
  };

  return relationships.reduce((acc, relationship) => {
    if (!["one", "many"].includes(relationship.cardinality)) {
      return acc;
    }

    let fragment: object = baseFragment;

    if (relationship.kind === "Group") {
      fragment = {
        ...baseFragment,
        node: {
          ...baseFragment.node,
          group_type: { value: true },
        },
      };
    }

    const relationshipFragment =
      relationship.cardinality === "one" ? fragment : { edges: fragment };

    return {
      ...acc,
      [relationship.name]: withMetadata
        ? { ...relationshipFragment, ...dataLineageFragment }
        : relationshipFragment,
    };
  }, {});
};

export const addFiltersToRequest = (filters: Array<Filter>) => {
  return filters.reduce(
    (acc, filter) => {
      if (filter.name === AVAILABLE_IP_FILTER_NAME) {
        acc[AVAILABLE_IP_FILTER_NAME] = filter.value;
        return acc;
      }

      const parts = filter.name.split("__");
      if (parts.length < 2) {
        return acc;
      }

      const fieldKey = parts.at(-1);

      switch (fieldKey) {
        case "value":
        case "values": {
          acc.partial_match = true; // Add partial_match for text-based filters
          acc[filter.name] = filter.value;
          break;
        }
        case "isnull": {
          acc[filter.name] = filter.value;
          break;
        }
        case "ids": {
          acc[filter.name] = filter.value.map(({ id }: { id: string }) => id);
          break;
        }
        case "before":
        case "after": {
          acc[filter.name] = filter.value;
          break;
        }
      }

      return acc;
    },
    {} as Record<string, string | number | boolean | string[]>
  );
};

export const addOrderByToRequest = (sort: Sort[]) => {
  return {
    order: {
      by: sort.map(({ field, direction }) => ({ field, direction: new EnumType(direction) })),
    },
  };
};

export const dropIncludeAvailableWhenFalse = (filters?: Filter[]) =>
  filters?.filter((f) => !(f.name === AVAILABLE_IP_FILTER_NAME && f.value === false));
