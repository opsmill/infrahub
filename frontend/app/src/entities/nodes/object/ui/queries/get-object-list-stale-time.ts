import {
  DEFAULT_QUERY_STALE_TIME_MS,
  displayQueryStaleTime,
  type SharedStaleTime,
} from "@/shared/api/query-stale-time";

import { ARTIFACT_OBJECT } from "@/entities/artifacts/domain/model/artifact";
import { GENERATOR_INSTANCE_KIND } from "@/entities/generators/domain/model/generator";
import { GENERIC_REPOSITORY_KIND } from "@/entities/repository/domain/model/repository";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";

const KINDS_WITH_A_STATUS_WRITTEN_BY_TASKS = [
  GENERIC_REPOSITORY_KIND,
  ARTIFACT_OBJECT,
  GENERATOR_INSTANCE_KIND,
];

/** The stale time of a list that only displays its nodes. */
export function getObjectListStaleTime(schema: ModelSchema): SharedStaleTime {
  return KINDS_WITH_A_STATUS_WRITTEN_BY_TASKS.some((kind) => isOfKind(kind, schema))
    ? DEFAULT_QUERY_STALE_TIME_MS
    : displayQueryStaleTime;
}
