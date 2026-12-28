import { useCommandState } from "cmdk";
import { useAtomValue } from "jotai";
import { useId, useMemo } from "react";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { QSP } from "@/shared/config/qsp";

import type { MenuItem } from "@/entities/navigation/domain/model/menu";
import { useMenu } from "@/entities/navigation/ui/queries/get-menu.query";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";
import { SearchAnywhereGroup } from "@/entities/search/ui/search-anywhere/search-anywhere-group";
import { SearchAnywhereItem } from "@/entities/search/ui/search-anywhere/search-anywhere-item";

export const SearchActions = () => {
  const query = useCommandState((state) => state.search);
  const nodes = useAtomValue(nodeSchemasAtom);
  const generics = useAtomValue(genericSchemasAtom);
  const models: ModelSchema[] = [...nodes, ...generics];

  const { data: menuData, isPending, isError } = useMenu({ enabled: false }); // prevent fetching menu, data should be already cached

  const menuItems = useMemo(() => {
    if (!menuData) return [];

    const menuItems: MenuItem[] = [];

    const flattenMenuItems = (menuItem: MenuItem) => {
      if (menuItem.path !== "") menuItems.push(menuItem);

      if (menuItem.children && menuItem.children.length > 0) {
        menuItem.children.forEach(flattenMenuItems);
      }
    };

    menuData.sections.object.forEach(flattenMenuItems);
    menuData.sections.internal.forEach(flattenMenuItems);

    return menuItems;
  }, [menuData]);

  if (query === "") return null;

  if (isPending) {
    return (
      <SearchAnywhereGroup heading="Go to">
        <SearchAnywhereItem to="" disabled>
          Loading...
        </SearchAnywhereItem>
      </SearchAnywhereGroup>
    );
  }

  if (isError || menuItems.length === 0) return null;

  const queryLowerCased = query.toLowerCase();
  const resultsMenu = menuItems.filter(({ label }) =>
    label.toLowerCase().includes(queryLowerCased)
  );
  const resultsSchema = models.filter(({ kind, label, description }) => {
    return (
      kind?.toLowerCase().includes(queryLowerCased) ||
      label?.toLowerCase().includes(queryLowerCased) ||
      description?.toLowerCase().includes(queryLowerCased)
    );
  });

  const results = [...resultsMenu, ...resultsSchema];

  if (results.length === 0) return null;

  const firstThreeMatches = results.slice(0, 3);

  return (
    <SearchAnywhereGroup heading="Go to">
      {firstThreeMatches.map((result) => {
        return "section" in result ? (
          <ActionOnMenu key={result.identifier} menuItem={result} />
        ) : (
          <ActionOnSchema key={result.id} model={result} />
        );
      })}
    </SearchAnywhereGroup>
  );
};

type ActionOnMenuProps = {
  menuItem: MenuItem;
};

const ActionOnMenu = ({ menuItem }: ActionOnMenuProps) => {
  const appHref = useAppHref();

  const url = appHref(menuItem.path);
  const uniqueId = useId();

  return (
    <SearchAnywhereItem to={url} value={uniqueId}>
      <span className="shrink-0 font-medium">Menu</span>
      <Icon icon="mdi:chevron-right" className="shrink-0" />
      <span title={menuItem.label} className="min-w-0 truncate font-semibold">
        {menuItem.label}
      </span>
    </SearchAnywhereItem>
  );
};

const ActionOnSchema = ({ model }: { model: ModelSchema }) => {
  const appHref = useAppHref();

  const { kind, label, name } = model;
  const modelName = label || name || kind;
  const url = appHref("/schema", { query: { [QSP.KIND]: kind } });
  const uniqueId = useId();

  return (
    <SearchAnywhereItem to={url} value={uniqueId}>
      <span className="shrink-0 font-medium">Schema</span>
      <Icon icon="mdi:chevron-right" className="shrink-0" />
      <Row className="min-w-0 gap-1">
        <Badge variant="blue" className="shrink-0 py-0 text-xxs">
          {model.namespace}
        </Badge>
        <span title={modelName} className="truncate font-semibold">
          {modelName}
        </span>
      </Row>
    </SearchAnywhereItem>
  );
};
