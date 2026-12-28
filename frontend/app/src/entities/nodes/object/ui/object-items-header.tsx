import { LinkButton } from "@infrahub/ui";
import { BookTextIcon } from "lucide-react";

import { RefreshButton } from "@/shared/components/buttons/refresh-button";
import { Icon } from "@/shared/components/display/icon";
import { HeaderContainer } from "@/shared/components/layout/header-container";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { getDocumentationUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

interface ObjectItemsHeaderProps {
  schema: ModelSchema;
}

export function ObjectItemsHeader({ schema }: ObjectItemsHeaderProps) {
  const href = useAppHref();

  return (
    <HeaderContainer className="items-start">
      <div>
        <h1 className="truncate text-xl font-bold">{schema.label}</h1>
        <div className="text-sm">{schema.description}</div>
      </div>

      <RefreshButton className="ml-auto" queryKeys={[objectQueryKeys.all]} />
      <LinkButton
        variant="outline"
        size="sm"
        href={href("/schema", { query: { kind: schema.kind } })}
      >
        <Icon icon="mdi:code-json" />
        Schema
      </LinkButton>
      {schema.documentation && (
        <LinkButton
          variant="outline"
          size="sm"
          href={getDocumentationUrl(schema.documentation)}
          className="gap-1"
          target="_blank"
          rel="noreferrer"
        >
          <BookTextIcon className="size-3.5" />
          Docs
        </LinkButton>
      )}
    </HeaderContainer>
  );
}
