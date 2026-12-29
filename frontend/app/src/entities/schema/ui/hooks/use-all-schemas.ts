import { useAtomValue } from "jotai";

import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

export function useAllSchemas(): ModelSchema[] {
  const nodes = useAtomValue(nodeSchemasAtom);
  const generics = useAtomValue(genericSchemasAtom);
  const profiles = useAtomValue(profileSchemasAtom);
  const templates = useAtomValue(templateSchemasAtom);

  return [...nodes, ...generics, ...profiles, ...templates];
}
