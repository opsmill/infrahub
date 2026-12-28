import { useAtomValue } from "jotai";
import { Outlet } from "react-router";

import {
  LinkToggleButton,
  LinkToggleButtonGroup,
} from "@/shared/components/buttons/link-toggle-button";
import { Icon } from "@/shared/components/display/icon";
import Content from "@/shared/components/layout/content";
import { useTitle } from "@/shared/hooks/useTitle";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

function SchemaLayout() {
  const appHref = useAppHref();

  useTitle("Schema");
  const nodes = useAtomValue(nodeSchemasAtom);
  const generics = useAtomValue(genericSchemasAtom);
  const profiles = useAtomValue(profileSchemasAtom);
  const templates = useAtomValue(templateSchemasAtom);

  return (
    // biome-ignore lint/nursery/noTailwindArbitraryValue: calc: derived from the parent's height, so the value is not a constant
    <Content.Card className="h-[calc(100%-1rem)]">
      <Content.CardTitle
        title="Schema"
        badgeContent={nodes.length + generics.length + profiles.length + templates.length}
        className="w-full"
        end={
          <LinkToggleButtonGroup>
            <LinkToggleButton to={appHref("/schema")}>
              <Icon icon="mdi:format-list-bulleted" />
              List
            </LinkToggleButton>
            <LinkToggleButton to={appHref("/schema/graph")}>
              <Icon icon="mdi:graph" />
              Graph
            </LinkToggleButton>
          </LinkToggleButtonGroup>
        }
      />

      <Outlet />
    </Content.Card>
  );
}

export function Component() {
  return <SchemaLayout />;
}
