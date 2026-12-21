import { useState } from "react";

import NoDataFound from "@/shared/components/errors/no-data-found";
import { GenericSelector } from "@/shared/components/form/generic-selector";
import ObjectForm, { type ObjectFormProps } from "@/shared/components/form/object-form";

import type { GenericSchema } from "@/entities/schema/domain/model/schema";
import { PROFILE_SECTION_NAME } from "@/entities/schema/domain/model/section";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface GenericObjectFormProps extends Omit<ObjectFormProps, "kind"> {
  genericSchema: GenericSchema;
}

export const GenericObjectForm = ({ genericSchema, ...props }: GenericObjectFormProps) => {
  const [kindToCreate, setKindToCreate] = useState<string | null>(
    genericSchema.used_by?.length === 1 ? genericSchema.used_by[0] : null
  );
  const { schema: schemaToCreate } = useSchema(kindToCreate);

  if (!genericSchema.used_by || genericSchema.used_by?.length === 0) {
    return (
      <NoDataFound message="This generic schema is not currently associated with any nodes. To create an instance, you need to first link this generic to at least one node type. Please check your schema configuration." />
    );
  }

  const selector = (
    <GenericSelector
      currentKind={genericSchema.kind as string}
      kindInheritingFromGeneric={genericSchema.used_by}
      value={kindToCreate}
      onChange={setKindToCreate}
    />
  );

  if (
    kindToCreate &&
    schemaToCreate?.sections?.some((section) => section.name === PROFILE_SECTION_NAME)
  ) {
    return (
      <ObjectForm
        key={kindToCreate}
        kind={kindToCreate}
        leadingContentBySection={{ [PROFILE_SECTION_NAME]: selector }}
        {...props}
      />
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="bg-surface p-4">{selector}</div>

      {kindToCreate && <ObjectForm key={kindToCreate} kind={kindToCreate} {...props} />}
    </div>
  );
};
